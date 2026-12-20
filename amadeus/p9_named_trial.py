"""Explicit named-identity check for the loopback-only synthetic editor trial."""
import argparse
from hashlib import sha256
import http.client
import json
from pathlib import Path
import re
import socket

from .p9_editor import SCOPE
from .p9_lab import _reject_constant, _unique
from .p9_pilot import MODE, PREFIX, bounded, preferred_directory, regular, tls_context

NAME = "amadeus-editor.test"
PROFILE_MODE = "named-loopback-editor-fixture-v1"
LIMIT = 4096
KEYS = {"schema","mode","server_name","port","lineage","ca_sha256"}


class Refused(ValueError):
    pass


def fixed_hex(value, length):
    return type(value) is str and re.fullmatch(f"[a-f0-9]{{{length}}}",value) is not None


def parse(raw):
    if not isinstance(raw,bytes) or not 0<len(raw)<=LIMIT:
        raise Refused()
    value = json.loads(raw.decode("utf-8"),object_pairs_hook=_unique,parse_constant=_reject_constant)
    if (type(value) is not dict or set(value)!=KEYS
            or type(value["schema"]) is not int or value["schema"]!=1
            or value["mode"]!=PROFILE_MODE or value["server_name"]!=NAME
            or type(value["port"]) is not int or not 1024<=value["port"]<=65535
            or not fixed_hex(value["lineage"],32) or not fixed_hex(value["ca_sha256"],64)):
        raise Refused()
    return value


class LoopbackConnection(http.client.HTTPConnection):
    def __init__(self, port, context):
        super().__init__("127.0.0.1",port,timeout=4)
        self.context = context

    def connect(self):
        # Intentionally no create_connection/getaddrinfo or HTTP CONNECT.
        raw = socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        secured = None
        try:
            raw.settimeout(self.timeout)
            raw.connect(("127.0.0.1",self.port))
            secured = self.context.wrap_socket(raw,server_hostname=NAME)
            # Standard verification already succeeded. Additionally require the
            # exact DNS SAN, rather than accepting a wildcard-only certificate.
            peer = secured.getpeercert()
            if not isinstance(peer,dict) or ("DNS",NAME) not in peer.get("subjectAltName",()):
                raise Refused()
            self.sock = secured
        except BaseException:
            (secured if secured is not None else raw).close()
            raise


def _request(context, port, *, epoch=None):
    connection = LoopbackConnection(port,context)
    headers = {"Host":f"127.0.0.1:{port}","X-Amadeus-Record-Class":"synthetic-fixture",
               "Connection":"close"}
    try:
        if epoch is None:
            connection.request("GET",PREFIX+"/health",headers=headers)
        else:
            body = json.dumps({"epoch":epoch},separators=(",",":")).encode("ascii")
            headers["Content-Type"]="application/json"
            connection.request("POST",PREFIX+"/checkpoint",body,headers)
        response = connection.getresponse()
        if response.status!=200:
            raise Refused()
        raw = response.read(LIMIT+1)
        if not 0<len(raw)<=LIMIT:
            raise Refused()
        data = json.loads(raw.decode("ascii"),object_pairs_hook=_unique,parse_constant=_reject_constant)
        if type(data) is not dict:
            raise Refused()
        return data
    finally:
        connection.close()


def probe(profile, material):
    context = tls_context(preferred_directory(material),server=False)
    context.hostname_checks_common_name = False
    anchors = context.get_ca_certs(binary_form=True)
    if len(anchors)!=1 or sha256(anchors[0]).hexdigest()!=profile["ca_sha256"]:
        raise Refused()
    port, lineage = profile["port"],profile["lineage"]
    health = _request(context,port)
    if health.get("mode")!=MODE or health.get("epoch")!=lineage:
        raise Refused()
    receipt = _request(context,port,epoch=lineage)
    if (receipt.get("device")!="mobile-fixture" or receipt.get("scope")!=SCOPE
            or receipt.get("lineage")!=lineage):
        raise Refused()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    commands = parser.add_subparsers(dest="command",required=True)
    for name in ("profile-check","probe"):
        command = commands.add_parser(name,allow_abbrev=False)
        command.add_argument("--profile",type=Path,required=True)
        if name=="probe":
            command.add_argument("--material",type=Path,required=True)
    args = parser.parse_args(argv)
    try:
        profile = parse(bounded(regular(args.profile,LIMIT),LIMIT))
        if args.command=="probe":
            probe(profile,args.material)
            result={"probe":"passed","network_checked":True}
        else:
            result={"profile_check":"passed","network_checked":False}
    except (OSError,ValueError,RuntimeError,http.client.HTTPException,RecursionError):
        print('{"error":"named_trial_rejected","production_ready":false}',flush=True)
        return 3
    print(json.dumps({**result,"production_ready":False}),flush=True)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
