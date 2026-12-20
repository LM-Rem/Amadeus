"""Separate loopback-only TLS pilot. It accepts only the existing synthetic fixtures."""
import argparse
from hashlib import sha256
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import signal
import ssl
from sqlite3 import Error as SQLiteError
import stat
from uuid import uuid4

from .p9_lab import ExclusiveFixtureHTTP, Handler, RequestError, _unique
from .p9_ledger import DEVICES, MAX_EVENTS, PHASES, SUBJECTS, _event_id
from .p9_pilot_state import backup_state, init_state, open_state, rebuild_state, verify_backup
from .p9_workspace import _root

PREFIX = "/pilot/p9/v0"
MODE = "p9-synthetic-tls-loopback"
LOCAL = "127.0.0.1"
FILES = {"cert":"server.pem","key":"server.key","ca":"client-ca.pem"}
CLIENT = {"cert":"client.pem","key":"client.key","ca":"server-ca.pem"}
HEX = re.compile(r"[0-9a-f]{64}")
BODY = 65536
CONFIG = 4096


class PilotError(ValueError):
    pass


def preferred_directory(path):
    folder=_root(path)
    info=folder.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise PilotError("证书和配置需要单独的本机目录。")
    if os.name=="posix" and (info.st_uid!=os.geteuid() or info.st_mode&0o022):
        raise PilotError("证书和配置目录必须由运行账号拥有，且不得由组或其他账号改写。")
    return folder


def regular(path, maximum, *, private=False):
    path = Path(path)
    folder = preferred_directory(path.parent)
    if not path.name or ":" in path.name or path.name.rstrip(" .")!=path.name:
        raise PilotError("路径不规范；只接受明确的本机普通文件。")
    path = folder / path.name
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400
            or info.st_nlink != 1 or not 0 < info.st_size <= maximum):
        raise PilotError("配置或 TLS 材料不是普通本机单链接文件，或尺寸无效。")
    if os.name=="posix" and (info.st_uid!=os.geteuid() or info.st_mode&0o022):
        raise PilotError("配置和材料必须由运行账号拥有，且不得由组或其他账号改写。")
    if os.name=="posix" and private and info.st_mode&0o077:
        raise PilotError("私钥必须属于运行账号，且仅该账号可读写（如 chmod 600）。")
    return path


def bounded(path, limit):
    with path.open("rb") as stream:
        value=stream.read(limit+1)
    if not 0<len(value)<=limit:
        raise PilotError("文件尺寸超出试点限制。")
    return value


def valid_port(value, *, zero=False):
    return type(value) is int and ((zero and value == 0) or 1024 <= value <= 65535)


def config(path):
    path=regular(path,CONFIG)
    try:
        raw=json.loads(bounded(path,CONFIG).decode("utf-8"),object_pairs_hook=_unique)
    except (UnicodeError,ValueError,RecursionError):
        raise PilotError("试点配置不是严格 JSON。") from None
    if (type(raw) is not dict or set(raw)!={"schema","mode","listen","port","clients"}
            or type(raw["schema"]) is not int or raw["schema"]!=1
            or raw["mode"]!=MODE or raw["listen"]!=LOCAL or not valid_port(raw["port"],zero=True)):
        raise PilotError("仅允许明确的合成 TLS、127.0.0.1 和试点端口。")
    pins=raw["clients"]
    if (type(pins) is not dict or set(pins)!=set(DEVICES)
            or any(not isinstance(v,str) or not HEX.fullmatch(v) for v in pins.values())
            or len(set(pins.values()))!=len(DEVICES)):
        raise PilotError("必须配置两张不同证书的固定合成身份。")
    return path.parent, raw["port"], pins


def certificate_id(path):
    path=regular(path,32768)
    try:
        pem=bounded(path,32768).decode("ascii")
        if pem.count("-----BEGIN CERTIFICATE-----")!=1 or pem.count("-----END CERTIFICATE-----")!=1:
            raise ValueError("one cert")
        der=ssl.PEM_cert_to_DER_cert(pem.strip())
    except (ValueError,UnicodeError):
        raise PilotError("必须提供单张 PEM 公共证书。") from None
    return sha256(der).hexdigest()


def write_config(target, pc_cert, phone_cert, port):
    if not valid_port(port,zero=True):
        raise PilotError("试点端口不合规。")
    target=Path(target)
    if target.name!="pilot.json":
        raise PilotError("配置名固定为 pilot.json；不会改写其它文件。")
    target=preferred_directory(target.parent)/target.name
    pins={DEVICES[0]:certificate_id(pc_cert),DEVICES[1]:certificate_id(phone_cert)}
    if len(set(pins.values()))!=2:
        raise PilotError("两个合成设备必须使用不同的证书。")
    value={"schema":1,"mode":MODE,"listen":LOCAL,"port":port,"clients":pins}
    with target.open("x",encoding="utf-8") as stream:
        json.dump(value,stream,ensure_ascii=True,indent=2)
        stream.write("\n")


def tls_context(folder, *, server):
    material=FILES if server else CLIENT
    files={role:regular(folder/name,256*1024,private=role=="key") for role,name in material.items()}
    # Direct contexts deliberately do not import system trust or SSLKEYLOGFILE.
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.verify_mode=ssl.CERT_REQUIRED
    ctx.options |= ssl.OP_NO_COMPRESSION
    if not server:
        ctx.check_hostname=True
    ctx.load_verify_locations(cafile=str(files["ca"]))
    ctx.load_cert_chain(str(files["cert"]),str(files["key"]),password=lambda:"")
    return ctx


def check_config(path, *, state=None):
    folder, port, pins=config(path)
    ctx=tls_context(folder,server=True)
    # Inspect an existing service-owned store only when explicitly requested.
    if state is not None:
        with open_state(state):
            pass
    return ctx,port,pins


class TLSFixtureHTTP(ExclusiveFixtureHTTP):
    def get_request(self):
        raw, peer=super().get_request()
        try:
            return self.context.wrap_socket(raw,server_side=True),peer
        except BaseException:
            raw.close()
            raise


class PilotHandler(Handler):
    server_version="Amadeus-P9-Pilot"
    protocol_prefix=PREFIX
    service_mode=MODE

    def _boundary(self):
        super()._boundary()
        if "Authorization" in self.headers:
            raise RequestError(400,"bearer_credentials_not_accepted")
        if self._one_header("X-Amadeus-Record-Class")!="synthetic-fixture":
            raise RequestError(403,"fixture_data_only")
        cert=self.connection.getpeercert(binary_form=True)
        digest=sha256(cert).hexdigest() if cert else ""
        for device,pin in self.server.client_pins.items():
            if secrets.compare_digest(digest,pin):
                self.fixture_device=device
                return
        raise RequestError(403,"fixture_certificate_not_allowed")

    def _device(self):
        device=self.fixture_device
        route=self.path.partition("?")[0][len(PREFIX):]
        if route=="/events" and device!=DEVICES[0]:
            raise RequestError(403,"capability_required")
        if route!="/checkpoint" and device not in self.server.checked_devices:
            raise RequestError(409,"checkpoint_required")
        return device

    def _ledger_result(self,ledger,route,path,raw,device):
        result=super()._ledger_result(ledger,route,path,raw,device)
        if route=="/checkpoint":
            self.server.checked_devices.add(device)
        return result


def serve(path,state):
    ctx,port,pins=check_config(path)
    with open_state(state) as ledger:
        with TLSFixtureHTTP((LOCAL,port),PilotHandler) as service:
            service.context=ctx
            service.client_pins=pins
            service.checked_devices=set()
            service.pairing=None
            service.recoverable=True
            service.ledger=ledger
            service.lineage=ledger.epoch
            print(json.dumps({"ready":"loopback-tls-pilot","host":LOCAL,"port":service.server_port,
                              "mode":MODE,"production_ready":False}),flush=True)
            service.serve_forever(poll_interval=.14)


def client(material,port,operation,*,epoch=None,after=0,through=None,
           sequence=None,revision=None,day=None,phase=None,subject=None,event_id=None):
    if not valid_port(port):
        raise PilotError("客户端只接受明确的本机试点端口。")
    if operation not in ("health","checkpoint","sync","ack","put","revoke"):
        raise PilotError("未知合成试点操作。")
    if operation!="health" and (not isinstance(epoch,str) or not re.fullmatch("[0-9a-f]{32}",epoch)):
        raise PilotError("请先用已验证身份取得合成服务代次。")
    if operation=="sync" and (type(after) is not int or not 0<=after<=MAX_EVENTS):
        raise PilotError("无效的合成拉取游标。")
    if operation=="ack" and (type(through) is not int or not 0<=through<=MAX_EVENTS):
        raise PilotError("无效的合成撤销确认水位。")
    if operation in ("put","revoke"):
        if (type(sequence) is not int or not 1<=sequence<=MAX_EVENTS or type(revision) is not int
                or not 0<=revision<=MAX_EVENTS or subject not in SUBJECTS
                or (event_id is not None and not _event_id(event_id))):
            raise PilotError("只接受规定的合成事件、修订和合法重试 ID。")
        if operation=="put" and (type(day) is not int or not 0<=day<=31 or phase not in PHASES):
            raise PilotError("只接受白名单的合成日程值。")
    ctx=tls_context(_root(material),server=False)
    method="GET"
    body=None
    if operation=="health":
        path="/health"
    elif operation=="checkpoint":
        method,path,body="POST","/checkpoint",{"epoch":epoch}
    elif operation=="sync":

        path=f"/sync?epoch={epoch}&after={after}&limit=16"
    elif operation=="ack":
        method,path,body="POST","/sync/ack",{"epoch":epoch,"through":through}
    else:
        method,path="POST","/events"
        body={"epoch":epoch,"event_id":event_id or str(uuid4()),
              "client_seq":sequence,"subject":subject,"expected_revision":revision,"op":operation}
        if operation=="put":
            body["payload"]={"day_offset":day,"phase":phase}
    conn=http.client.HTTPSConnection(LOCAL,port,timeout=4,context=ctx)
    try:
        # A numeric loopback endpoint, no HTTP_PROXY or redirect handling.
        headers={"X-Amadeus-Record-Class":"synthetic-fixture"}
        if body is not None:
            headers["Content-Type"]="application/json"
            body=json.dumps(body,ensure_ascii=True,separators=(",",":")).encode("ascii")
        conn.request(method,PREFIX+path,body,headers)
        response=conn.getresponse()
        raw=response.read(BODY+1)
        if not 0<len(raw)<=BODY:
            raise PilotError("试点响应大小异常。")
        return response.status,json.loads(raw.decode("ascii"),object_pairs_hook=_unique)
    finally:
        conn.close()


def parser():
    root=argparse.ArgumentParser(description="独立 P9 合成 TLS 回环试点；不能部署公网或接真实资料。")
    sub=root.add_subparsers(dest="action",required=True)
    prepare=sub.add_parser("make-config",help="用两张合成公共证书生成新配置，不读私钥")
    prepare.add_argument("--output",required=True,type=Path)
    prepare.add_argument("--pc-cert",required=True,type=Path)
    prepare.add_argument("--phone-cert",required=True,type=Path)
    prepare.add_argument("--port",type=int,default=48191)
    ready=sub.add_parser("preflight",help="核对配置和证书材料，不开监听")
    ready.add_argument("--config",type=Path,required=True)
    ready.add_argument("--state",type=Path)
    init=sub.add_parser("init",help="新建明确的试点档案，不读现有资料")
    init.add_argument("--state",type=Path,required=True)
    run=sub.add_parser("serve",help="仅当前台回环 TLS 服务")
    run.add_argument("--config",type=Path,required=True)
    run.add_argument("--state",type=Path,required=True)
    invoke=sub.add_parser("client",help="独立的合成双端合同，绝不连接非回环")
    invoke.add_argument("--material",type=Path,required=True)
    invoke.add_argument("--port",type=int,required=True)
    invoke.add_argument("operation",choices=("health","checkpoint","sync","ack","put","revoke"))
    invoke.add_argument("--epoch")
    invoke.add_argument("--after",type=int,default=0)
    invoke.add_argument("--through",type=int)
    invoke.add_argument("--sequence",type=int)
    invoke.add_argument("--revision",type=int)
    invoke.add_argument("--subject",choices=("sample-appointment","sample-project"),default="sample-appointment")
    invoke.add_argument("--event-id")
    invoke.add_argument("--day",type=int,choices=range(32))
    invoke.add_argument("--phase",choices=("planned","rescheduled","done"))
    backup=sub.add_parser("backup",help="离线创建合成快照，服务运行时拒绝")
    backup.add_argument("--state",type=Path,required=True)
    backup.add_argument("--output",type=Path,required=True)
    verify=sub.add_parser("verify-backup",help="核对快照与离线权威库，不改文件")
    verify.add_argument("--state",type=Path,required=True)
    verify.add_argument("--backup",type=Path,required=True)
    rebuild=sub.add_parser("rebuild",help="在全新目录复建仅可核验的快照副本")
    rebuild.add_argument("--state",type=Path,required=True)
    rebuild.add_argument("--backup",type=Path,required=True)
    rebuild.add_argument("--output",type=Path,required=True)
    return root


def on_term(_signum,_frame):
    raise KeyboardInterrupt


def main(argv=None):
    args=parser().parse_args(argv)
    try:
        result={"mode":MODE,"production_ready":False}
        if args.action=="preflight":
            check_config(args.config,state=args.state)
            result.update(preflight="passed",state_checked=args.state is not None,network_checked=False)
        elif args.action=="make-config":
            write_config(args.output,args.pc_cert,args.phone_cert,args.port)
            result["created_config"]=True
        elif args.action=="init":
            init_state(args.state)
            result["initialized"]=True
        elif args.action=="serve":
            old=signal.signal(signal.SIGTERM,on_term)
            try:
                serve(args.config,args.state)
            except KeyboardInterrupt:
                print(json.dumps({"stopped":True,"production_ready":False}),flush=True)
            finally:
                signal.signal(signal.SIGTERM,old)
            return 0
        elif args.action=="client":
            status,body=client(args.material,args.port,args.operation,epoch=args.epoch,after=args.after,
                               through=args.through,sequence=args.sequence,revision=args.revision,day=args.day,
                               phase=args.phase,subject=args.subject,event_id=args.event_id)
            print(json.dumps({"status":status,"response":body,"production_ready":False}),flush=True)
            return 0 if status<400 else 3
        elif args.action=="backup":
            result["backup"]=backup_state(args.state,args.output)
        elif args.action=="verify-backup":
            result["backup"]=verify_backup(args.state,args.backup)
        else:
            result["rebuild"]=rebuild_state(args.state,args.backup,args.output)
        print(json.dumps(result,ensure_ascii=True),flush=True)
        return 0
    except PilotError as exc:
        print(json.dumps({"error":str(exc),"production_ready":False},ensure_ascii=True),flush=True)
    except (ssl.SSLError, http.client.HTTPException):
        print(json.dumps({"error":"tls_or_protocol_rejected","production_ready":False}),flush=True)
    except (ValueError,RuntimeError,OSError,SQLiteError):
        # No raw exception (absolute path, tokens or password-free key names).
        print(json.dumps({"error":"pilot_state_or_local_io_rejected","production_ready":False}),flush=True)
    return 3


if __name__=="__main__":
    raise SystemExit(main())
