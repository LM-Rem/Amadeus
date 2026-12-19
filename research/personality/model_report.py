"""Build a script-free side-by-side report from two synthetic trial logs."""
from html import escape
import json
from statistics import median
from .review import ROOT

LABELS = {"warmup":"预热，不计入延迟", "single":"独立问答", "thread":"连续对话",
          "memory":"手动记忆已更正为紫藤", "erased":"已删除项目代号", "voice":"F1 合成与并发识别"}
NAMES = ("Gemma 4 12B · Q4_K_M", "Qwen 3.6 35B · IQ2_M")
HEAD = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>Amadeus · 本机双语对照</title>
<style>
body{max-width:1040px;margin:auto;padding:42px 5%;background:#121419;color:#f7f3ef;font:16px/1.7 'Microsoft YaHei UI',sans-serif}
b,small{color:#f3b27b}h1{line-height:1.25}h2{font-size:19px;margin:6px 0 14px}
article{display:grid;grid-template-columns:1fr 1fr;gap:16px}
section{margin:32px 0}div{padding:18px;background:#20252e;border-radius:10px;overflow-wrap:anywhere}
div+div b{color:#91d5c6}p{margin:8px 0}header,[lang=ja],span{color:#b6c0cf}
[lang=ja]{font-family:'Yu Gothic UI',sans-serif}span{display:block;font-size:14px}
@media(max-width:700px){article{grid-template-columns:1fr}body{font-size:15px}}</style>
<small>AMADEUS　/　KURISU V3　/　8192</small><h1>同一道题，两种回答</h1>
<header>本机一次合成回放。除连续对话和记忆题外，各题使用独立内存库。耗时从发起对话算到完整双语文本或首段合成波形，不含扬声器延迟。原样保留模型错误和注音。</header>"""


def build():
    logs = [json.loads((ROOT/f"{name}-run.json").read_text("utf-8")) for name in ("gemma","qwen")]
    parts = [HEAD, "<section><article>"]
    for name, rows in zip(NAMES,logs):
        text = [r["seconds"] for r in rows if r["group"] == "single" and r["answer"]]
        pcm = [r["pcm"] for r in rows if "pcm" in r]
        def summary(values):
            return f"{median(values):.3f} 秒（{len(values)} 题）" if values else "无结果"
        parts.append(f"<div><b>{name}</b><p>独立问答中位数 {summary(text)}</p><p>合成波形中位数 {summary(pcm)}</p></div>")
    parts.append("</article></section>")
    for i,(a,b) in enumerate(zip(*logs,strict=True),1):
        if (a["question"],a["group"]) != (b["question"],b["group"]):
            raise ValueError("两轮问题不匹配")
        parts.append(f'<section><small>{i:02}　{LABELS[a["group"]]}</small><h2>{escape(a["question"])}</h2><article>')
        for name,row in zip(NAMES,(a,b)):
            ja,_,zh = row["answer"].partition("｜")
            note = f'　波形 {row["pcm"]:.3f} 秒' if "pcm" in row else ""
            parts.append(f'<div><b>{name}</b><p lang="ja">{escape(ja)}</p><p>{escape(zh) or "未交付"}</p>'
                         f'<span>耗时 {row["seconds"]:.3f} 秒{note}</span></div>')
        parts.append("</article></section>")
    (ROOT/"model-comparison.html").write_text("".join(parts)+"</html>",encoding="utf-8")


if __name__ == "__main__":
    build()
