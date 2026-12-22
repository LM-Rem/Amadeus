"""Explicit mainland Beijing chat profile. CLI preflight never uses a credential/network."""
import argparse
import json
import os
import re

from .web_cloud_text import CloudTextBackend

_READY = ("qwen-flash", "qwen-plus")
_CHARACTER = "qwen-plus-character"
_ROUTE = "/compatible-mode/v1/chat/completions"
_SUFFIX = ".cn-beijing.maas.aliyuncs.com"
_WORKSPACE = re.compile(r"(?:llm|ws)-[a-z0-9]+(?:-[a-z0-9]+)*")
# Original, static persona only. Do not append user memories, live state or past turns.
_ROLE = ("你是 Amadeus，一个以牧濑红莉栖为原型的数字人格。说话简洁，有自己的判断；"
         "区分证据与猜测，可以轻轻开个玩笑，不必刻意重复口头禅。"
         "没有依据的共同经历不要虚构，不要声称已操作现实设备。")


def _profile(model, endpoint):
    if type(model) is not str or model not in (*_READY, _CHARACTER) or type(endpoint) is not str:
        raise ValueError("invalid_dashscope_text_config")
    if not endpoint.startswith("https://") or not endpoint.endswith(_ROUTE):
        raise ValueError("invalid_dashscope_text_config")
    host = endpoint[8:-len(_ROUTE)]
    if host != "dashscope.aliyuncs.com":
        if not host.endswith(_SUFFIX):
            raise ValueError("invalid_dashscope_text_config")
        label = host[:-len(_SUFFIX)]
        if len(label) > 63 or not _WORKSPACE.fullmatch(label):
            raise ValueError("invalid_dashscope_text_config")
    return {"region": "cn-beijing", "model": model, "protocol": "chat/completions",
            "mode": "offline-research-only" if model == _CHARACTER else "json-object-non-thinking",
            "eligibleForExplicitAdapter": model in _READY, "liveVerified": False}


class DashScopeTextBackend(CloudTextBackend):
    def __init__(self, *, endpoint, model, api_key, enabled=False, max_requests=0,
                 timeout=20., max_tokens=256, transport=None):
        if not _profile(model, endpoint)["eligibleForExplicitAdapter"]:
            raise ValueError("character_protocol_not_verified")
        super().__init__(endpoint=endpoint, model=model, api_key=api_key, enabled=enabled,
                         max_requests=max_requests, timeout=timeout, max_tokens=max_tokens,
                         transport=transport, voice=True)

    def _request(self, model, prompt):
        frame = super()._request(model, prompt)
        frame["enable_thinking"] = False
        frame["enable_search"] = False
        frame["messages"][0]["content"] = _ROLE + frame["messages"][0]["content"]
        return frame

    def _answer(self, raw):
        from .web_voice import prepare
        answer = super()._answer(raw)
        prepare(answer)  # Enforce the same numeric and segment alignment as audible replies.
        return answer

    @classmethod
    def from_env(cls, environ=None):
        env = os.environ if environ is None else environ
        count = env.get("AMADEUS_LLM_MAX_REQUESTS")
        if (env.get("AMADEUS_LLM_ENABLED") != "1" or type(count) is not str
                or not re.fullmatch("[1-9][0-9]{0,3}", count)):
            raise ValueError("invalid_dashscope_text_config")
        return cls(endpoint=env.get("AMADEUS_LLM_ENDPOINT"), model=env.get("AMADEUS_LLM_MODEL"),
                   api_key=env.get("AMADEUS_LLM_API_KEY"), enabled=True, max_requests=int(count))


def main(argv=None):
    p = argparse.ArgumentParser(description="北京百炼文字配置离线预检。不读凭据、不探活、不发生模型请求。")
    p.add_argument("--model", required=True, choices=(*_READY, _CHARACTER))
    p.add_argument("--endpoint", default="https://dashscope.aliyuncs.com" + _ROUTE,
                   help="完整的北京 Chat Completions 地址；默认仅用于本次离线预检")
    a = p.parse_args(argv)
    try:
        result = _profile(a.model, a.endpoint)
    except ValueError:
        p.exit(2, "配置不符合此候选的北京端点约束。\n")
    print(json.dumps({**result, "requestsSent":0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
