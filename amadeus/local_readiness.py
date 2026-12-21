"""Read-only availability checks for the selected desktop model on loopback."""
from dataclasses import dataclass
import http.client
import json
from queue import Empty, Queue
from threading import Thread
from time import monotonic

from .ollama_service import HOST, PORT

PATHS = ("/api/version", "/api/tags", "/api/ps")
MAX_RESPONSE = 256 * 1024
TIMEOUT = .65


@dataclass(frozen=True)
class LocalReadiness:
    service: str
    installed: bool | None = None
    resident: bool | None = None


def _get(path, *, port=PORT):
    if path not in PATHS:
        raise ValueError("endpoint not permitted")
    deadline = monotonic() + TIMEOUT
    conn = http.client.HTTPConnection(HOST, port, timeout=TIMEOUT)
    try:
        conn.request("GET",path, headers={"Accept":"application/json"})
        reply = conn.getresponse()
        if reply.status != 200:
            raise ValueError("invalid local status")
        declared = reply.getheader("Content-Length")
        if declared is not None and (not declared.isascii() or not declared.isdecimal()
                                     or len(declared) > 8 or int(declared) > MAX_RESPONSE):
            raise ValueError("invalid local response size")
        payload = bytearray()
        while len(payload) <= MAX_RESPONSE:
            if monotonic() >= deadline:
                raise TimeoutError("local check expired")
            chunk = reply.read1(min(16384, MAX_RESPONSE + 1 - len(payload)))
            if not chunk:
                break
            payload.extend(chunk)
        if len(payload) > MAX_RESPONSE:
            raise ValueError("local response too large")
        return json.loads(payload)
    finally:
        conn.close()


def _listed(document, model):
    if not isinstance(document, dict) or not isinstance(document.get("models"),list):
        return None
    found = False
    for row in document["models"]:
        if not isinstance(row,dict):
            return None
        tag = row.get("model",row.get("name"))
        if not isinstance(tag,str) or not tag:
            return None
        found = found or tag.casefold() == model.casefold()
    return found


def inspect(model, fetch=_get):
    """Return only bounded states for the configured target, never model names."""
    try:
        answer = fetch("/api/version")
    except (OSError, http.client.HTTPException):
        return LocalReadiness("unreachable")
    except (ValueError, RecursionError):
        return LocalReadiness("unverified")
    if (not isinstance(answer,dict) or not isinstance(answer.get("version"),str)
            or not answer["version"].strip() or len(answer["version"]) > 100):
        return LocalReadiness("unverified")

    def query(path):
        try:
            return _listed(fetch(path),model)
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            return None

    return LocalReadiness("responsive",query("/api/tags"),query("/api/ps"))


def model_lines(state):
    if state.service == "unreachable":
        return ("本机 Ollama 未响应。确认它已打开，再点「重新检查」。",
                "未检查模型是否安装或加载。")
    if state.service != "responsive":
        return ("本机地址未返回可核对的 Ollama 响应。",
                "未核实模型状态；没有启动服务或切换模型。")
    installed = {True:"已登记目标模型",False:"未在登记清单中找到目标模型",None:"目标模型是否登记未知"}
    resident = {True:"检查时已驻留，不保证首答速度",False:"检查时未驻留，首次请求可能需要加载",
                None:"是否驻留未知"}
    if state.installed is False and state.resident is True:
        return ("本机 Ollama 已响应。", "登记与驻留结果不一致；重新检查再判断。")
    if state.installed is False:
        return ("本机 Ollama 已响应。", "未在登记清单中找到目标模型；按安装说明核对目标模型，再手动重新检查。")
    return ("本机 Ollama 已响应。", installed[state.installed]+"；"+resident[state.resident]+"。")


def startup_model_notice(outcome=None):
    """Summarize only what this launch already learned, without touching the service."""
    return {
        None:"尚未核对本机模型 · 点「本机就绪」",
        "listed":"启动时已登记目标模型 · 未检查是否驻留",
        "invalid_path":"所选模型仓不可用 · 核对所选目录后重新打开",
        "missing_tag":"启动时未登记目标模型 · 核对 Ollama 模型后点「本机就绪」",
        "not_ready":"启动时本机服务未就绪 · 打开 Ollama 后点「本机就绪」",
    }.get(outcome, "启动时未能确认本机模型 · 点「本机就绪」")


def checked_model_notice(state):
    """Show the last read-only snapshot, not a permanent availability guarantee."""
    if state.service == "unreachable":
        return "上次检查：本机服务未响应 · 打开 Ollama 后重新检查"
    if state.service != "responsive":
        return "上次检查：未能核实本机服务 · 可重新检查"
    if state.installed is False and state.resident is True:
        return "上次检查：登记与驻留不一致 · 请重新检查"
    if state.installed is False:
        return "上次检查：未登记目标模型 · 核对 Ollama 模型后重新检查"
    if state.installed is not True:
        return "上次检查：目标模型是否登记未知 · 可重新检查"
    residency = {True:"当时已驻留",False:"当时未驻留，首问可能等待加载",None:"是否驻留未知"}
    return "上次检查：已登记目标模型 · " + residency[state.resident]


class ReadinessJobs:
    """One worker at most; closing/private invalidates its eventual enum result."""
    def __init__(self, inspect_model=inspect):
        self.inspect_model = inspect_model
        self.generation = 0
        self.worker = None
        self.results = Queue(maxsize=1)

    def invalidate(self):
        self.generation += 1
        self.take()

    def start(self, model, dependencies=None):
        if self.worker and self.worker.is_alive():
            return False
        self.invalidate()
        generation = self.generation

        def run():
            try:
                value = self.inspect_model(model)
            except Exception:
                value = LocalReadiness("unverified")
            if dependencies is not None:
                try:
                    report = dependencies()
                except Exception:
                    report = None
                value = value, report
            self.results.put_nowait((generation,value))

        self.worker = Thread(target=run,name="local-readiness",daemon=True)
        try:
            self.worker.start()
        except RuntimeError:
            self.worker = None
            return False
        return True

    def take(self):
        try:
            generation,value = self.results.get_nowait()
        except Empty:
            return None
        return value if generation == self.generation else None

