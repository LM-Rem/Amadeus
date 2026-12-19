"""Render offline HTML without the assignment key or embedded scripts."""
from html import escape
from base64 import b64encode
import json
from .compare import ROOT

HEAD = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; media-src data:">
<title>Amadeus · 人格盲评</title>
<style>
body{margin:0 auto;padding:40px 5%;max-width:1024px;background:#101317;color:#f3eee8;font:17px/1.75 'Microsoft YaHei UI',sans-serif}
h1{font-size:30px;margin:8px 0}b,small{color:#ffb36b;letter-spacing:.08em}p{margin:8px 0}
header{color:#bac3cc}section{padding:28px 0;border-bottom:1px solid #333c44}
h2{font-size:20px}article{display:grid;grid-template-columns:1fr 1fr;gap:16px}
div{padding:18px;background:#1d232a;border-radius:10px;overflow-wrap:anywhere}
[lang=ja]{color:#bac3cc;font-family:'Yu Gothic UI',sans-serif}label{padding:6px 12px;display:inline-block;cursor:pointer}
label:has(:checked){background:#782838;border-radius:8px}input{accent-color:#ffb36b}
@media(max-width:700px){article{grid-template-columns:1fr}body{font-size:16px}}
audio{vertical-align:middle;width:min(82%,420px);height:38px;margin-left:16px}
</style>
<small>AMADEUS　/　PERSONA　01</small><h1>哪一句更像你心里的红莉栖？</h1>
<header>八道独立问题，每题的 A、B 顺序单独分配。优先看回答是否自然、有自己的判断、贴合角色。
如果虚构经历或执行动作，请注明题号。可只看前三题。<br>
选择只留在当前页面，不自动发送。看完请在对话中回复题号和选项，如「1A 2B 3都不喜欢」。</header>"""


def render(cases, *, include_voice=True):
    parts = [HEAD]
    for i, case in enumerate(cases, 1):
        parts.append(f'<section><small>QUESTION　{i:02}</small><h2>{escape(case["question"])}</h2><article>')
        for name, answer in zip("AB", case["answers"]):
            parts.append(f"<div><b>{name}</b>")
            for line in answer.splitlines():
                ja, _, zh = line.partition("｜")
                parts.append(f'<p lang="ja">{escape(ja)}</p><p>{escape(zh)}</p>')
            parts.append("</div>")
        parts.append("</article>")
        for name in ("A", "B", "相当", "都不喜欢"):
            parts.append(f'<label><input type="radio" name="q{i}" value="{name}"> {name}</label>')
        parts.append("</section>")
    voices = ROOT.parents[1] / "voice" / "private"
    if include_voice and all((voices / f"F{i}.wav").is_file() for i in range(1,6)):
        parts.append("<h2>日语固定声试听</h2><p>同一句「こんにちは。今日は何を調べますか。」请选择喜欢的编号，或回复都不选。音量请从低开始。</p>")
        for i in range(1,6):
            data = b64encode((voices / f"F{i}.wav").read_bytes()).decode("ascii")
            parts.append(f'<p><b>F{i}</b><audio controls preload="none" src="data:audio/wav;base64,{data}"></audio></p>')
    return "".join(parts) + "</html>"


if __name__ == "__main__":
    data = json.loads((ROOT/"pilot.json").read_text("utf-8"))
    (ROOT/"review.html").write_text(render(data["cases"]), "utf-8")
