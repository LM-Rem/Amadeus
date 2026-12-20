"""Offline desktop operator for new P9 synthetic device trials; never starts a server."""
from dataclasses import dataclass
from hashlib import sha256
from ipaddress import IPv4Address, IPv4Network
import csv
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import ssl
import stat
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory

PREPARATION = "Amadeus-P9-Private-Replacement-Setup.pyz"
SERVICE = "Amadeus-P9-Private-Replacement.pyz"
MENU = {PREPARATION: frozenset(("prepare", "review", "approve", "replace-review", "replace-approve")),
        SERVICE: frozenset(("device-status", "preflight", "revoke-phone", "export-profile"))}
HEX = re.compile(r"[0-9a-f]{64}")
TRIAL = re.compile(r"trial-[0-9a-f]{16}")
RESPONSE = re.compile(r"approval-(\d{2})-([0-9a-f]{64})[.]json")
MARKER = "offline-device-manager.json"
NETS = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
CERT = re.compile(r"-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----")


class Refused(RuntimeError):
    """A short user-facing refusal without private command output."""


def _canonical(path):
    p = Path(path)
    if not p.is_absolute() or ".." in p.parts or not p.drive or p.drive.startswith("\\\\"):
        raise Refused("请使用本机绝对路径，不使用网络位置或相对路径。")
    return p


def _plain(path, directory=False):
    path = _canonical(path)
    for part in (*reversed(path.parents), path):
        it = part.lstat()
        check = stat.S_ISDIR if part != path or directory else stat.S_ISREG
        if not check(it.st_mode) or getattr(it, "st_file_attributes", 0) & 0x400:
            raise Refused("请使用本机普通目录或文件，不使用链接。")
    return path


def _read(path, bound):
    p = _plain(path)
    with p.open("rb") as stream:
        data = stream.read(bound + 1)
    if not 0 < len(data) <= bound:
        raise Refused("所选文件过大、为空，或不是此试点文件。")
    return data


def _json(path, bound):
    return json.loads(_read(path, bound).decode("utf-8"))


def _finger(text):
    s = text.strip().lower() if isinstance(text, str) else ""
    if not HEX.fullmatch(s):
        raise Refused("请手动填写完整的 SHA‑256 指纹。")
    return s


def _ip(text):
    s = text.strip()
    try:
        ip = IPv4Address(s)
    except ValueError:
        raise Refused("请填写准确的私网 IPv4，不用域名或自动发现。") from None
    if str(ip) != s or not any(ip in n and ip not in (n.network_address, n.broadcast_address) for n in NETS):
        raise Refused("只允许明确的私网 IPv4。")
    return s


def _port(raw):
    try:
        n = int(raw)
    except (ValueError, TypeError):
        n = 0
    if not 1024 <= n <= 65535:
        raise Refused("端口必须是 1024–65535。")
    return n


def _certificate_id(certificate):
    return sha256(ssl.PEM_cert_to_DER_cert(certificate)).hexdigest()


def _public_file(raw):
    doc = json.loads(raw)
    if (set(doc) != {"schema", "mode", "request_sha256", "endpoint_profile", "client_chain_pem", "server_ca_pem"}
            or type(doc["schema"]) is not int or doc["schema"] != 1
            or doc["mode"] != "p9-approved-private-device-v1" or b"PRIVATE KEY" in raw):
        raise Refused("回包不符合独立合成试点格式。")
    leaves = CERT.findall(doc["client_chain_pem"])
    if len(leaves) != 2 or not CERT.fullmatch(doc["server_ca_pem"].strip()):
        raise Refused("回包证书资料不符。")
    profile = json.loads(doc["endpoint_profile"])
    if (set(profile) != {"schema","mode","server_name","address","port","lineage","ca_sha256"}
            or profile["schema"] != 1 or profile["mode"] != "private-editor-synthetic-v1"
            or profile["server_name"] != "amadeus-editor.test"
            or _certificate_id(doc["server_ca_pem"]) != _finger(profile["ca_sha256"])
            or not re.fullmatch(r"[0-9a-f]{32}", profile["lineage"])):
        raise Refused("回包端点或账本格式不符。")
    _ip(profile["address"])
    _port(profile["port"])
    return (profile, _finger(doc["request_sha256"]), leaves[0],
            _certificate_id(leaves[0]), _certificate_id(leaves[1]))


@dataclass(frozen=True)
class Trial:
    directory: Path
    address: str
    port: int
    desktop: str
    initial_phone: str
    server_ca: str

    @property
    def field(self):
        return self.directory / "field"


@dataclass(frozen=True)
class Review:
    trial: Trial
    request: Path
    request_pin: str
    issuer: str
    source: str
    generation: int
    lineage: str


class Manager:
    def __init__(self, delivery, pins, home, openssl=None):
        self.delivery = _canonical(delivery)
        self.pins = dict(pins)
        if set(pins) != set(MENU) or any(not HEX.fullmatch(x) for x in pins.values()):
            raise Refused("设备管理工件清单不匹配。")
        self.home = _canonical(home)
        self.openssl = openssl

    @staticmethod
    def _system(*args, timeout=16, data=b""):
        env = {k:v for k,v in os.environ.items() if k not in (
            "SSLKEYLOGFILE", "OPENSSL_CONF", "OPENSSL_MODULES", "SSL_CERT_FILE", "SSL_CERT_DIR")}
        return subprocess.run([str(p) for p in args], cwd=os.environ.get("SystemRoot"),
                              input=data, capture_output=True, timeout=timeout, env=env,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def _ssl(self):
        if self.openssl is not None:
            exe = self.openssl
        else:
            known = Path("D:/Code/Git/mingw64/bin/openssl.exe")
            git = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git/mingw64/bin/openssl.exe"
            exe = next((x for x in (known, git) if x.is_file()), shutil.which("openssl"))
        if not exe:
            raise Refused("未找到本机已有的可信 OpenSSL；窗口不会下载组件。")
        return _plain(Path(exe))

    @staticmethod
    def _owner_only(directory):
        system = Path(os.environ["SystemRoot"]) / "System32"
        who = Manager._system(system / "whoami.exe", "/user", "/fo", "csv", "/nh")
        try:
            user = next(csv.reader([who.stdout.decode("mbcs").strip()]))[1]
        except (UnicodeError, IndexError, StopIteration):
            raise Refused("未能核对当前 Windows 账户。") from None
        if who.returncode or not re.fullmatch(r"S-\d+(?:-\d+)+", user):
            raise Refused("未能核对当前 Windows 账户。")
        grants = Manager._system(system / "icacls.exe", directory, "/inheritance:r", "/grant:r",
                                 "*" + user + ":(OI)(CI)F")
        if grants.returncode:
            raise Refused("不能限制新目录访问权限，未继续生成试点。")
        defaults = ("*S-1-5-18", "*S-1-5-32-544", "*S-1-3-0")
        reduced = Manager._system(system / "icacls.exe", directory, "/remove",
                                  *(sid for sid in defaults if sid != "*" + user))
        if reduced.returncode:
            raise Refused("不能核对新目录访问权限，未继续生成试点。")

    def _invoke(self, program, action, *args):
        if action not in MENU.get(program, ()):
            raise Refused("这不是窗口可执行的离线操作。")
        app = self.delivery / program
        if sha256(_read(app, 512 * 1024)).hexdigest() != self.pins[program]:
            raise Refused("候选包缺少已核验的同版组件。")
        prefix = ("--openssl", self._ssl()) if program == PREPARATION else ()
        result = self._system(sys.executable, "-I", "-B", app, *prefix, action, *args, timeout=40)
        if result.returncode:
            raise Refused("离线操作未获准。请确认试点已停止，且路径、身份、代次及证书均正确。")
        value = json.loads(result.stdout)
        if (not isinstance(value, dict) or value.get("listen_started", False) is not False or
                value.get("network_checked", False) is not False or value.get("production_ready", False) is not False):
            raise Refused("工件返回了非离线状态。")
        return value

    def create(self, host, port, desktop, phone):
        if os.name != "nt":
            raise Refused("此窗口仅在 Windows 上准备新工作区。")
        host, port, desktop, phone = _ip(host), _port(port), _ip(desktop), _ip(phone)
        if phone in (host, desktop):
            raise Refused("手机地址必须不同于主机和桌面地址。")
        _plain(self.home.parent, True)
        self.home.mkdir(mode=0o700, exist_ok=True)
        _plain(self.home, True)
        parent = self.home / ("trial-" + secrets.token_hex(8))
        parent.mkdir(mode=0o700)
        self._owner_only(parent)
        (parent / "public-replies").mkdir(mode=0o700)
        pending = self._invoke(PREPARATION, "prepare", "--workspace", parent / "field",
                               "--address", host, "--port", port, "--desktop-ip", desktop, "--mobile-ip", phone)
        if pending["state"] != "awaiting-device-approval" or pending["endpoint"] != f"{host}:{port}":
            raise Refused("准备工具未返回预期试点。")
        success = {"schema":1, "mode":"p9-manager-synthetic-v3", "service_ca":_finger(pending["server_ca_sha256"]),
                   "plan_sha256":sha256(_read(parent / "field/private-device-plan.json", 4096)).hexdigest()}
        with (parent / MARKER).open("x", encoding="ascii") as f:
            json.dump(success, f, sort_keys=True)
        return self.open(parent)

    def open(self, path):
        chosen = _canonical(path)
        if chosen.parent != self.home or not TRIAL.fullmatch(chosen.name):
            raise Refused("不是本窗口创建的独立合成试点，未读取所选目录。")
        _plain(chosen, True)
        marker = _json(chosen / MARKER, 4096)
        if (set(marker) != {"schema", "mode", "service_ca", "plan_sha256"} or marker["schema"] != 1 or
                marker["mode"] != "p9-manager-synthetic-v3"):
            raise Refused("找不到独立合成工作区标记，已拒绝。")
        raw = _read(chosen / "field/private-device-plan.json", 4096)
        if sha256(raw).hexdigest() != marker["plan_sha256"]:
            raise Refused("工作区计划与原先审阅的本机记录不同。")
        plan = json.loads(raw)
        if set(plan) != {"mode", "address", "port", "desktop", "mobile"} or plan["mode"] != "p9-private-device-setup-v1":
            raise Refused("只能操作新版合成试点，不能导入真实资料。")
        _plain(chosen / "public-replies", True)
        return Trial(chosen, _ip(plan["address"]), _port(plan["port"]), _ip(plan["desktop"]),
                     _ip(plan["mobile"]), _finger(marker["service_ca"]))

    def status(self, trial):
        if self.open(trial.directory) != trial:
            raise Refused("所选工作区已经变更。")
        cfg = trial.field / "service/server/private.json"
        if not os.path.lexists(cfg):
            if any((trial.directory / "public-replies").iterdir()):
                raise Refused("设备策略文件缺失；不能将原已批准试点当作新试点。")
            return {"phone":"pending", "authority_generation":0, "desktop":"prepared"}
        s = self._invoke(SERVICE, "device-status", "--workspace", trial.field / "service")
        if (s["phone"] not in ("active","revoked") or not 1 <= s["authority_generation"] <= 32
                or s["desktop"] != "retained"):
            raise Refused("设备角色不属于已准备的试点。")
        _finger(s["phone_certificate_sha256"])
        return s

    def review(self, trial, request, replacement_source=""):
        status = self.status(trial)
        generation = status["authority_generation"]
        if status["phone"] == "active":
            raise Refused("已有一台在用手机。换机前须明确挂失该试点的旧手机。")
        request = _plain(Path(request))
        if request.suffix.lower() != ".pem":
            raise Refused("只选手机导出的公开申请 PEM，不能选私钥或旧回包。")
        args = ("--workspace", trial.field, "--request", request)
        source = trial.initial_phone
        action = "review"
        if generation:
            if generation % 2 or generation > 30:
                raise Refused("没有可接替的撤销代次。")
            source = _ip(replacement_source)
            if source in (trial.desktop, trial.address):
                raise Refused("新手机地址不能与桌面或服务地址相同。")
            action = "replace-review"
            args += ("--mobile-ip", source)
        v = self._invoke(PREPARATION, action, *args)
        if (v["issued"] is not False or v["server_ca_sha256"] != trial.server_ca
                or v["endpoint"] != f"{trial.address}:{trial.port}" or
                v["expected_name"] != "amadeus-editor.test" or
                not re.fullmatch(r"[0-9a-f]{32}", v["expected_lineage"]) or
                (generation and (v["authority_generation"] != generation or v["phone"] != "revoked"))):
            raise Refused("申请与此前选中的服务、角色或代次不符。")
        return Review(trial, request, _finger(v["request_sha256"]), _finger(v["issuer_sha256"]),
                      source, generation, v["expected_lineage"])

    def approve(self, review, typed_request, typed_ca):
        trial = review.trial
        if _finger(typed_request) != review.request_pin or _finger(typed_ca) != trial.server_ca:
            raise Refused("至少一项完整指纹不一致，未签发。")
        if self.review(trial,review.request,review.source) != review:
            raise Refused("申请或工作区在两次核对之间已改变，未签发。")
        target = trial.directory / "public-replies" / f"approval-{review.generation+1:02d}-{review.request_pin}.json"
        if os.path.lexists(target):
            raise Refused("回包已经生成；请用导出/重取，不会覆盖。")
        args = ("--workspace", trial.field, "--request", review.request,
                "--confirm-request-sha256", review.request_pin, "--confirm-server-ca-sha256", trial.server_ca,
                "--out", target)
        action = "approve"
        if review.generation:
            action = "replace-approve"
            args += ("--mobile-ip", review.source, "--confirm-revoked-generation", review.generation)
        v = self._invoke(PREPARATION, action, *args)
        if v["preflight"] != "passed" or v["issued"] is not True:
            raise Refused("未确认离线签发结果，不会导出。")
        recorded = _finger(v["bundle_sha256"])
        if sha256(_read(target,16384)).hexdigest() != recorded:
            raise Refused("本机生成的公开回包摘要不匹配。")
        with target.with_suffix(".sha256").open("x",encoding="ascii") as note:
            note.write(recorded)
            note.flush()
            os.fsync(note.fileno())
        cached, raw, now = self._active_reply(trial)
        details, req, _, _, issuer = _public_file(raw)
        if (cached != target or req != review.request_pin or issuer != review.issuer
                or details["lineage"] != review.lineage or sha256(raw).hexdigest() != v["bundle_sha256"]
                or now["authority_generation"] != review.generation + 1):
            raise Refused("结果已变化，窗口拒绝导出。")
        return now, sha256(raw).hexdigest()

    def revoke(self, trial, reviewed_generation, reviewed_cert, typed_cert):
        if _finger(typed_cert) != _finger(reviewed_cert):
            raise Refused("现役手机的证书指纹不一致，未挂失。")
        status = self.status(trial)
        if (status["phone"] != "active" or status["authority_generation"] != reviewed_generation
                or status["phone_certificate_sha256"] != reviewed_cert):
            raise Refused("现役手机或代次已改变，先刷新，不再执行原确认。")
        out = self._invoke(SERVICE, "revoke-phone", "--workspace", trial.field / "service",
                           "--confirm-certificate-sha256", reviewed_cert)
        if (out["phone"] != "revoked" or out["authority_generation"] != reviewed_generation + 1
                or out["desktop"] != "retained"):
            raise Refused("挂失结果未能核实。")
        return out

    def _active_reply(self, trial):
        status = self.status(trial)
        if status["phone"] != "active":
            raise Refused("只有现在仍获准的手机可以重取回包。旧设备不可重取。")
        matches = []
        for i,p in enumerate((trial.directory / "public-replies").iterdir(),1):
            if i > 32:
                raise Refused("回包缓存超出试点范围。")
            m = RESPONSE.fullmatch(p.name)
            if m and int(m[1]) == status["authority_generation"]:
                raw = _read(p, 16384)
                if sha256(raw).hexdigest() != _finger(_read(p.with_suffix(".sha256"),64).decode("ascii")):
                    raise Refused("公开回包缓存已变化，未导出。")
                profile, req, leaf, pin, _ = _public_file(raw)
                if (req == m[2] and pin == status["phone_certificate_sha256"]
                        and profile["ca_sha256"] == trial.server_ca
                        and (profile["address"],profile["port"]) == (trial.address,trial.port)):
                    expiry = self._system(self._ssl(),"x509","-noout","-checkend","0",data=(leaf+"\n").encode("ascii"))
                    if expiry.returncode:
                        raise Refused("回包里的设备证书已过期，未导出。")
                    matches.append((p,raw,profile))
        if len(matches)!=1:
            raise Refused("没有一份与现役手机精确匹配的公开回包。")
        file, raw, exported = matches[0]
        with TemporaryDirectory(dir=trial.directory,prefix="check-public-profile-") as tmp:
            profile_file=Path(tmp)/"public-profile.json"
            self._invoke(SERVICE,"export-profile","--workspace",trial.field/"service",
                         "--server-ca",trial.field/"server-ca.pem","--output",profile_file)
            if exported != _json(profile_file,4096):
                raise Refused("公开回包和当前离线服务账本不符，未导出。")
        if self.status(trial) != status:
            raise Refused("授权在核对时发生变化，未导出。")
        return file, raw, status

    def export(self, trial, target):
        out = _canonical(target)
        if (out.suffix.lower() != ".json" or out.is_relative_to(self.home) or
                out.is_relative_to(self.delivery) or os.path.lexists(out)):
            raise Refused("请选试点目录外尚不存在的公开 .json 文件，不覆盖旧文件。")
        _plain(out.parent, True)
        _, raw, _ = self._active_reply(trial)
        with NamedTemporaryFile(dir=out.parent, prefix=".amadeus-public-", delete=False) as f:
            staging = Path(f.name)
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(staging, out)
        finally:
            staging.unlink()
        profile, request, _, _, issuer = _public_file(raw)
        return {"digest":sha256(raw).hexdigest(), "request":request, "issuer":issuer,
                "service":f"{profile['server_name']} / {profile['address']}:{profile['port']}",
                "server_ca":profile["ca_sha256"], "lineage":profile["lineage"]}

