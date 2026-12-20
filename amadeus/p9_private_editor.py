"""Explicit, separately provisioned RFC1918 synthetic editor authority."""
import argparse
from ipaddress import IPv4Address, IPv4Network
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import socket
from socketserver import TCPServer
import sqlite3
import ssl
from tempfile import TemporaryDirectory

from .p9_editor import EditorHandler, SCOPE
from .p9_lab import LabHTTP, RequestError, _unique
from .p9_ledger import DEVICES
from .p9_pilot import (CONFIG, HEX, LOCAL, TLSFixtureHTTP, bounded, certificate_id,
                       on_term, preferred_directory, regular, tls_context, valid_port)
from .p9_pilot_state import (_location, backup_state, init_state, open_state, rebuild_state,
                             verify_backup)

MODE = "p9-synthetic-tls-private"
PROFILE_MODE = "private-editor-synthetic-v1"
NAME = "amadeus-editor.test"
MARK = ".p9-private-editor.json"
MARKER = {"schema": 1, "mode": MODE}
PRIVATE = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def private_ip(value):
    if type(value) is not str:
        raise ValueError("literal RFC1918 IPv4 required")
    ip = IPv4Address(value)
    if str(ip) != value or not any(ip in subnet and ip not in
                                   (subnet.network_address, subnet.broadcast_address) for subnet in PRIVATE):
        raise ValueError("literal RFC1918 IPv4 required")
    return value


def _write(path, data):
    target = Path(path)
    parent = preferred_directory(target.parent)
    if ":" in target.name or target.name.rstrip(" .") != target.name:
        raise ValueError("invalid output name")
    target = parent / target.name
    with TemporaryDirectory(prefix=".p9-private-editor-", dir=parent) as name:
        staged = Path(name)/"result"
        with staged.open("x",encoding="ascii",newline="\n") as stream:
            json.dump(data,stream,ensure_ascii=True,sort_keys=True)
            stream.write("\n")
        os.link(staged,target)


def _read(path):
    data = bounded(regular(path,CONFIG), CONFIG)
    return json.loads(data.decode("ascii"), object_pairs_hook=_unique)


def _workspace(path):
    root = preferred_directory(_location(path))
    if {p.name for p in root.iterdir()} != {MARK,"server","state"}:
        raise ValueError("not a private editor workspace")
    marker = _read(root/MARK)
    if marker != MARKER or type(marker["schema"]) is not int:
        raise ValueError("invalid private workspace marker")
    preferred_directory(root/"server")
    preferred_directory(root/"state")
    return root


def init(path):
    root = _location(path)
    preferred_directory(root.parent)
    root.mkdir(mode=0o700,exist_ok=True)
    preferred_directory(root)
    if any(root.iterdir()):
        raise ValueError("private workspace must be empty")
    (root/"server").mkdir(mode=0o700)
    init_state(root/"state")
    _write(root/MARK, MARKER)
    return root


def _policy(data):
    if (type(data) is not dict or set(data) != {"schema","mode","listen","port","clients","peers"}
            or type(data["schema"]) is not int or data["schema"] != 1 or data["mode"] != MODE
            or not valid_port(data["port"])):
        raise ValueError("invalid private editor config")
    address = private_ip(data["listen"])
    pins, peers = data["clients"], data["peers"]
    if type(pins) is not dict or set(pins) != set(DEVICES) or not all(
            type(value) is str and HEX.fullmatch(value) for value in pins.values()):
        raise ValueError("invalid editor identities")
    if type(peers) is not dict or set(peers) != set(DEVICES):
        raise ValueError("invalid allowed peers")
    peers = {role:private_ip(value) for role,value in peers.items()}
    if len(set(pins.values())) != 2 or len(set(peers.values())) != 2:
        raise ValueError("distinct roles and endpoints required")
    return address, data["port"], pins, peers


def make_config(root, address, port, desktop_ip, editor_ip, desktop_cert, editor_cert):
    data = {"schema":1,"mode":MODE,"listen":address,"port":port,
            "peers":dict(zip(DEVICES,(desktop_ip,editor_ip))),
            "clients":dict(zip(DEVICES,map(certificate_id,(desktop_cert,editor_cert))))}
    _policy(data)
    _write(root/"server"/"private.json",data)


def _provision(root):
    folder = root/"server"
    if {p.name for p in folder.iterdir()} != {"server.pem","server.key","client-ca.pem","private.json"}:
        raise ValueError("unexpected server directory contents")
    config = _policy(_read(folder/"private.json"))
    return (*config,tls_context(folder,server=True))


class PrivateHandler(EditorHandler):
    service_mode = MODE

    def _boundary(self):
        host = f"{self.server.server_address[0]}:{self.server.server_port}"
        if self.headers.get_all("Host",()) != [host]:
            raise RequestError(403,"private_origin_required")
        # Preserve all existing origin/browser/auth checks with the original
        # handler's required loopback-form Host, without changing dispatch.
        self.headers.replace_header("Host",f"{LOCAL}:{self.server.server_port}")
        try:
            super()._boundary()
        finally:
            self.headers.replace_header("Host",host)
        if self.server.peer_by_role[self.fixture_device] != self.client_address[0]:
            raise RequestError(403,"fixture_peer_not_allowed")


class PrivateHTTP(TLSFixtureHTTP):
    address_family = socket.AF_INET

    def server_bind(self):
        # HTTPServer.server_bind() calls getfqdn(); no DNS lookup or wildcard bind.
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        elif os.name == "posix":
            # Allow restarting the same exact address after old connections enter
            # TIME_WAIT. Do not opt into concurrent listeners via SO_REUSEPORT.
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        TCPServer.server_bind(self)
        self.server_name,self.server_port = self.server_address

    def get_request(self):
        raw,peer = LabHTTP.get_request(self)
        try:
            if peer[0] not in self.allowed_peers:
                raise ConnectionAbortedError()
            return self.context.wrap_socket(raw,server_side=True),peer
        except BaseException:
            raw.close()
            raise


def serve(root):
    address,port,pins,peers,ctx = _provision(root)
    with open_state(root/"state") as ledger, PrivateHTTP((address,port),PrivateHandler) as service:
        service.context = ctx
        service.client_pins = pins
        service.peer_by_role = peers
        service.allowed_peers = frozenset(peers.values())
        service.checked_devices = set()
        service.pairing = None
        service.recoverable = True
        service.ledger = ledger
        service.lineage = ledger.epoch
        print(json.dumps({"ready":"private-tls-editor-fixture","host":address,"port":port,
                          "mode":MODE,"scope":SCOPE,"production_ready":False}),flush=True)
        service.serve_forever(poll_interval=.14)


def _ca_fingerprint(path):
    pem = bounded(regular(path,32768),32768).decode("ascii").strip()
    if pem.count("-----BEGIN CERTIFICATE-----") != 1 or pem.count("-----END CERTIFICATE-----") != 1:
        raise ValueError("select exactly one public CA")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cadata=pem)
    der = ssl.PEM_cert_to_DER_cert(pem)
    if ctx.get_ca_certs(binary_form=True) != [der]:
        raise ValueError("select exactly one public CA")
    return sha256(der).hexdigest()


def _destination(root, raw, *, file=False):
    raw = Path(raw)
    path = _location(raw.parent)/raw.name if file else _location(raw)
    if path == root or path.is_relative_to(root):
        raise ValueError("outputs must remain outside the service workspace")
    return path


def export_profile(root, ca, output):
    address,port,*_ = _provision(root)
    fingerprint = _ca_fingerprint(ca)
    output = _destination(root, output, file=True)
    with open_state(root/"state") as ledger:
        _write(output,{"schema":1,"mode":PROFILE_MODE,"server_name":NAME,"address":address,
                       "port":port,"lineage":ledger.epoch,"ca_sha256":fingerprint})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action",required=True)
    for name in ("init","make-config","preflight","serve","export-profile","backup","verify-backup","rebuild"):
        sub = actions.add_parser(name)
        sub.add_argument("--workspace",type=Path,required=True)
        if name == "make-config":
            for arg in ("address","desktop-ip","editor-ip"):
                sub.add_argument("--"+arg,required=True)
            sub.add_argument("--port",type=int,required=True)
            for arg in ("desktop-cert","editor-cert"):
                sub.add_argument("--"+arg,type=Path,required=True)
        if name == "serve":
            sub.add_argument("--enable-private-fixture",action="store_true")
        if name == "export-profile":
            sub.add_argument("--server-ca",type=Path,required=True)
        if name in ("export-profile","backup","rebuild"):
            sub.add_argument("--output",type=Path,required=True)
        if name in ("verify-backup","rebuild"):
            sub.add_argument("--backup",type=Path,required=True)
    args = parser.parse_args(argv)
    result = {"production_ready":False,"mode":MODE}
    try:
        action = args.action
        if action == "serve" and not args.enable_private_fixture:
            raise ValueError("start requires explicit fixture consent")
        if action == "init":
            init(args.workspace)
            result["initialized"] = True
        else:
            root = _workspace(args.workspace)
            state = root/"state"
            if action == "make-config":
                make_config(root,args.address,args.port,args.desktop_ip,args.editor_ip,args.desktop_cert,args.editor_cert)
                result["created_config"] = True
            elif action == "preflight":
                _provision(root)
                with open_state(state):
                    pass
                result.update(preflight="passed",state_checked=True,network_checked=False)
            elif action == "serve":
                old = signal.signal(signal.SIGTERM,on_term)
                try:
                    serve(root)
                except KeyboardInterrupt:
                    result["stopped"] = True
                finally:
                    signal.signal(signal.SIGTERM,old)
            elif action == "export-profile":
                export_profile(root,args.server_ca,args.output)
                result["exported_profile"] = True
            elif action == "backup":
                result["backup"] = backup_state(state,_destination(root,args.output))
            elif action == "verify-backup":
                result["backup"] = verify_backup(state,args.backup)
            else:
                result["rebuild"] = rebuild_state(state,args.backup,_destination(root,args.output))
        print(json.dumps(result,ensure_ascii=True),flush=True)
        return 0
    except (OSError,RuntimeError,ValueError,RecursionError,sqlite3.Error):
        print('{"error":"private_editor_fixture_rejected","production_ready":false}',flush=True)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())