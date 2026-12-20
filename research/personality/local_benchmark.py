"""Explicit local Ollama sampling for #97. Inputs are the built-in synthetic probes only."""
import argparse
from contextlib import closing
import http.client
import json
import re

from amadeus.core import Refused
from amadeus.local import GEMMA, MODELS, Ollama
from amadeus.persona import CARDS, compose, load_card, pair
from . import benchmark as blind
from .benchmark_cases import PROBES, protocol


class LookupFailure(ValueError):
    """A controlled diagnostic: never include the server response or a filesystem path."""


def _diagnostic(exc):
    if isinstance(exc, LookupFailure):
        return str(exc)
    if isinstance(exc, TimeoutError):
        return "请求超时"
    if isinstance(exc, (OSError, http.client.HTTPException)):
        return "本机连接或读取失败"
    return "响应不是有效的预期 JSON 对象"


def _query(model=None):
    """Fixed literal loopback, no proxy, redirects, pull, server start or environment URL."""
    with closing(http.client.HTTPConnection("127.0.0.1", 11434, timeout=8)) as con:
        if model is None:
            con.request("GET", "/api/tags")
        else:
            con.request("POST", "/api/show", json.dumps({"model": model}).encode(),
                        {"Content-Type": "application/json"})
        with closing(con.getresponse()) as response:
            if response.status != 200:
                raise LookupFailure(f"HTTP {response.status}（不跟随重定向）")
            data = response.read(1_048_577)
            if len(data) > 1_048_576:
                raise LookupFailure("响应超过 1 MiB 上限")
            obj = json.loads(data)
            if not isinstance(obj, dict):
                raise ValueError("本机查询格式不符")
            return obj


def _weights(wanted):
    """Return verified weight IDs plus one sanitized diagnostic per requested exact tag."""
    wanted = sorted(set(wanted))
    found = {}
    try:
        rows = _query().get("models")
        if not isinstance(rows, list):
            raise LookupFailure("响应缺少 models 列表")
    except (ValueError, OSError, http.client.HTTPException) as exc:
        return {}, {n: "tags：" + _diagnostic(exc) for n in wanted}
    reasons = {}
    for name in wanted:
        # A server may spell its canonical tag field name or model. Do not normalize
        # the value or silently resolve conflicts, duplicate names, or cloud markers.
        matches = [r for r in rows if isinstance(r, dict) and name in (r.get("name"), r.get("model"))]
        if not matches:
            reasons[name] = "tags：未列出请求的精确标签"
            continue
        row = matches[0]
        if len(matches) != 1 or any(row[k] != name for k in ("name", "model") if k in row):
            reasons[name] = "tags：标签字段不一致或记录重复"
            continue
        try:
            row_details = row.get("details") if isinstance(row.get("details"), dict) else {}
            if any(row.get(k) or row_details.get(k) for k in ("remote_host", "remote_model")):
                raise LookupFailure("标签标记为远端模型")
            info = _query(name)
            details = info.get("details")
            if not isinstance(details, dict) or str(details.get("format")).lower() != "gguf":
                raise LookupFailure("未取得 GGUF 格式证据")
            if any(info.get(k) or details.get(k) for k in ("remote_model", "remote_host")):
                raise LookupFailure("模型标记为远端")
            mf = info.get("modelfile")
            sources = re.findall(r"(?im)^[ \t]*FROM[ \t]+([^\r\n]+)", mf) if isinstance(mf, str) else []
            if len(sources) != 1:
                raise LookupFailure("未取得唯一 FROM 来源")
            path = sources[0].strip()
            if path.startswith('"') and path.endswith('"'):
                path = path[1:-1]
            # Local POSIX/drive paths or the bare content-addressed ID. No URLs/UNC.
            m = re.fullmatch(r'(?:(?:[A-Za-z]:[/\\]|/(?!/))[^:\r\n"]*[/\\])?sha256-([0-9a-fA-F]{64})', path)
            if not m:
                raise LookupFailure("FROM 缺少可核验的本地权重标识")
            found[name] = m.group(1).lower()
            reasons[name] = "已核验本机 GGUF 权重"
        except (ValueError, OSError, http.client.HTTPException) as exc:
            reasons[name] = "show：" + _diagnostic(exc)
    return found, reasons


def _reply(model, card, history, question):
    provider = Ollama(model)
    messages = [{"role": "system", "content": compose(card, "dual", question, bool(history))}]
    for user, assistant in history:
        messages.extend(({"role": "user", "content": user}, {"role": "assistant", "content": assistant}))
    messages.append({"role": "user", "content": question})
    out = []
    provider.stream(provider.prepare(messages), out.append)
    answer = "".join(out)
    pair(answer)
    if not answer.strip() or len(answer) > 16000:
        raise ValueError("无可交付回复")
    return answer


def _sample(case, card, primary, alternate, weights, reasons):
    crossing = case["switch_after"] is not None
    paths = ["未完成：切换前", "未完成：切换后"] if crossing else ["未完成：当前"]
    receipt = {"case": case["id"], "card": card["version"], "steps": []}

    def miss(reason):
        receipt["result"] = reason
        return None, paths, receipt

    if primary not in weights:
        return miss(f"主模型 {primary} 未核验：{reasons[primary]}")
    if crossing and (alternate is None or alternate not in weights):
        return miss(f"第二模型 {alternate} 未核验：{reasons[alternate]}" if alternate else "未指定第二模型")
    if crossing and weights[primary] == weights[alternate]:
        return miss("模型底层权重相同；未换模")
    history = case["history"]
    steps = [(primary, history, case["question"])]
    if crossing:
        # Actually exercise the last pre-switch user turn. Its reply is validated but is NOT
        # fed to the other model: both candidates receive the identical prescribed history.
        assert case["switch_after"] == len(history)
        steps = [(primary, history[:-1], history[-1][0]), (alternate, history, case["question"])]
    answer = None
    for i, (model, context, question) in enumerate(steps):
        status = {"model": model, "weight_blob": weights[model],
                  "prior_pairs_supplied": len(context), "delivered": False}
        receipt["steps"].append(status)
        try:
            answer = _reply(model, card, context, question)
        except (Refused, ValueError, OSError, http.client.HTTPException) as exc:
            # Only show controlled categories; do not export arbitrary upstream text.
            why = "生产适配拒绝推理或双语输出" if isinstance(exc, Refused) else "本机调用或双语验证失败"
            return miss(f"步骤 {i+1} · {model}：{why}")
        paths[i] = model
        status["delivered"] = True
    receipt["result"] = "已供样"
    return answer, paths, receipt


def _save(path, obj):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(blind.js(obj))


def supply(name, primary=GEMMA, alternate=None, cards=("kurisu-v3", "kurisu-v5")):
    if primary not in MODELS or (alternate is not None and alternate not in MODELS):
        raise ValueError("仅可显式选取生产本机模型白名单，不支持 URL 或远程模型。")
    if len(cards) != 2 or len(set(cards)) != 2 or any(v not in CARDS for v in cards):
        raise ValueError("需要两个不同的内置角色卡版本。")
    folder = blind.root_for(name)
    folder.mkdir(parents=True, exist_ok=False)
    models, reasons = _weights([n for n in (primary, alternate) if n])
    profiles = [load_card(v) for v in cards]
    cases, records = [], []
    for probe in PROBES:
        case = protocol(probe)
        case.update(answers=[], model_paths=[])
        for card in profiles:
            answer, path, receipt = _sample(case, card, primary, alternate, models, reasons)
            case["answers"].append(answer)
            case["model_paths"].append(path)
            records.append(receipt)
        cases.append(case)
    src = {"format": 1, "origin": "provided-on-synthetic-context",
           "labels": list(cards), "cases": cases}
    blind.validate(src)
    report = {"format": 1, "primary_requested": primary, "alternate_requested": alternate,
              "preflight": reasons, "records": records, "delivered": sum(r["result"] == "已供样" for r in records),
              "possible": len(records), "history": "预设共同合成历史，不是自由多轮实聊；不证明上下文未被模型截断。"}
    if not report["delivered"]:
        report["next_step"] = ("未生成正式盲评页。请核对 sampling.json 中的 preflight 和 records，"
                               "处理所列缺测原因后，使用新轮次名重新供样；不要分发本轮资料。")
    _save(folder / "sampling.json", report)
    _save(folder / "source.json", src)
    return folder, report


def main(argv=None):
    cli = argparse.ArgumentParser(description="仅向已运行的本机 Ollama 明确请求合成盲评供样。只使用新轮次。")
    cli.add_argument("name")
    cli.add_argument("--model", choices=MODELS, default=GEMMA)
    cli.add_argument("--switch-model", choices=MODELS)
    cli.add_argument("--cards", choices=CARDS, nargs=2, default=("kurisu-v3", "kurisu-v5"))
    cli.add_argument("--prepare", action="store_true", help="另生成 #97 原版盲页和空白票，不评分")
    a = cli.parse_args(argv)
    try:
        folder, report = supply(a.name, a.model, a.switch_model, a.cards)
        print(f"已交付 {report['delivered']}/{report['possible']}；详见 {folder / 'sampling.json'}")
        for model, reason in report["preflight"].items():
            print(f"{model}：{reason}")
        if not report["delivered"]:
            print(report["next_step"])
        elif a.prepare:
            blind.prepare(folder)
            print(folder / "review" / "review.html")
    except (ValueError, OSError) as exc:
        cli.error(str(exc))
    return 0 if report["delivered"] == report["possible"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
