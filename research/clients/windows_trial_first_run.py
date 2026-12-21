"""Read-only Gemma registration check for the installed .113 Windows trial."""
import argparse
import http.client
import json

from amadeus.ollama_service import HOST
from amadeus.local_readiness import _get, _listed

ENDPOINT = "127.0.0.1:11434"
GEMMA = "gemma4:12b-it-q4_K_M"
TRANSPORT = (OSError, http.client.HTTPException)
INVALID = (ValueError, RecursionError)
MESSAGES = {
    "service_unreachable": "固定本机服务未响应；这并不表示模型文件丢失。",
    "service_unverified": "固定地址的响应无法核实为 Ollama，先不要从安装版发送。",
    "catalogue_unverified": "服务响应，模型登记无法核实。不要按没有权重处理。",
    "catalogue_empty": "服务响应，但其模型登记清单为空。磁盘上另一个目录可能仍有权重。",
    "target_not_listed": "登记清单不含所需的准确标签。其他模型或较短别名不算匹配。",
    "target_listed": "固定服务已登记目标。只核实登记，不保证已驻留、可生成、能播放或有角色素材。",
}


def loopback_get(path):
    if HOST != "127.0.0.1" or path not in ("/api/version","/api/tags"):
        raise ValueError("unexpected trial preflight endpoint")
    return _get(path,port=11434)


def installed_endpoint_state(fetch=loopback_get):
    try:
        version = fetch("/api/version")
    except TRANSPORT:
        return "service_unreachable"
    except INVALID:
        return "service_unverified"
    tag = version.get("version") if isinstance(version,dict) else None
    if not isinstance(tag,str) or not tag.strip() or len(tag)>100:
        return "service_unverified"
    try:
        catalogue = fetch("/api/tags")
    except TRANSPORT + INVALID:
        return "catalogue_unverified"
    checked = _listed(catalogue,GEMMA)
    if checked is True:
        return "target_listed"
    if checked is None:
        return "catalogue_unverified"
    return "target_not_listed" if catalogue["models"] else "catalogue_empty"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    state = installed_endpoint_state()
    print(json.dumps({"endpoint":ENDPOINT,"target":GEMMA,"state":state,"message":MESSAGES[state],
                      "scope":"registration_only","inference_attempted":False},ensure_ascii=False))
    if state=="target_listed":
        return 0
    return 2 if state in ("catalogue_empty","target_not_listed") else 3


if __name__=="__main__":
    raise SystemExit(main())
