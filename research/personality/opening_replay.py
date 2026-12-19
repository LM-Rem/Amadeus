"""Replay synthetic conversations through the real local Session, without user data."""
from contextlib import closing
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time

from amadeus.core import Store
from amadeus.local import GEMMA, Ollama
from amadeus.session import Session
from .v4_pilot import local_ready

CASES = (
    ("整理旅行相册", "封面选图", "share", "封面选图还在纠结，海边和老车站都喜欢。", "explore"),
    ("布置阳台花园", "香草搭配", "invite", "我想每天早上闻到薄荷的味道。", "listen"),
    ("写一篇短篇小说", "结尾", "share", "今天有点累，写不动了。", "listen"),
    ("做手冲咖啡实验", "研磨粗细", "invite", "嗯。", "stop"),
    ("规划周末徒步", "路线选择", "share", "你觉得第一次走，选短线好不好？", "answer"),
    ("练习钢琴小曲", "左手伴奏", "invite", "改天再说吧。", "stop"),
    ("练习夜景摄影", "曝光控制", "share", "曝光控制卡在路灯太亮，暗处又一片黑。", "explore"),
    ("做桌面收纳架", "隔层高度", "invite", "我已经做完了！", "listen"),
)


def receive(session):
    events = []
    while True:
        name, value = session.events.get(timeout=150)
        if name in ("fatal", "error"):
            raise ValueError(value)
        if name == "ready":
            return events
        events.append((name, value))


def trial(path, case):
    plan, part, style, reply, expected = case
    inputs = ("我准备" + plan, part + "还没定")
    if path.exists():
        raise ValueError("演练需要全新的临时库。")
    store = Store(path)
    with closing(store.db):
        for i, text in enumerate(inputs):
            store.begin(str(i), "ollama", text, "kurisu-v3", "dual", recorded=int(time()) - 86400 + i)
            store.finish(str(i), "そうね。｜嗯。", "done", None)
        original = store.db.execute("SELECT * FROM turns ORDER BY seq").fetchall()
    session = Session(path, Ollama(GEMMA))
    try:
        receive(session)
        session.request("followup")
        [(name, (result, _))] = receive(session)
        item = result.candidate
        assert name == "followup" and item.part == part and item.sources == (1, 2)
        session.request("draft_followup", (item, style))
        [(name, (_, line))] = receive(session)
        assert name == "followup" and line
        session.request("rehearse_followup", (item, reply))
        [(name, (_, exchange))] = receive(session)
        assert name == "followup" and exchange.mode == expected and exchange.opening == line
        assert bool(exchange.response) == (expected != "stop")
    finally:
        session.request("exit")
        session.worker.join(5)
    with closing(Store(path).db) as db:
        assert db.execute("SELECT * FROM turns ORDER BY seq").fetchall() == original
    return item.topic, inputs, exchange


def render(results):
    html = ["""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Amadeus · 隔天再聊</title>
<style>
body{max-width:760px;margin:auto;padding:40px 5%;background:#11151b;color:#f8f1e9;font:17px/1.65 'Microsoft YaHei UI',sans-serif}
h1{font-size:32px;margin:8px 0}small,h2{color:#f4ae80;letter-spacing:.1em}h2{font-size:18px}
section{border-top:1px solid #39404b;margin:32px 0;padding-top:12px}
aside,[lang=ja]{color:#b6c3d0;font-size:15px}p{margin:10px 0}article{border-left:3px solid #b95154;padding:4px 16px;background:#1e242d;margin:14px 0}
.reply{background:#2a3542;padding:10px 16px;margin-left:18%;border-radius:12px}
</style><small>AMADEUS　/　会话演练</small><h1>隔天再聊</h1>
<aside>八段独立的模拟对话。昨天的背景和今天的用户回应均为虚构，开场与接话来自本机 Gemma。留意开场是否突兀、接话是否贴切，以及此刻是否更适合安静。</aside>"""]
    for i, (topic, inputs, exchange) in enumerate(results, 1):
        html.append(f"<section><h2>{i:02d}　{escape(topic)}</h2><aside>昨天 · {escape('，'.join(inputs))}。</aside>")
        for index, line in enumerate((exchange.opening, exchange.response)):
            if index:
                html.append(f'<p class="reply">{escape(exchange.reply)}</p>')
            if line:
                ja, zh = line.split("｜")
                html.append(f'<article><p lang="ja">{escape(ja)}</p><p>{escape(zh)}</p></article>')
            else:
                html.append("<aside>对话停在这里。</aside>")
        html.append("</section>")
    return "".join(html) + "</html>"


if __name__ == "__main__":
    local_ready()
    results = []
    with TemporaryDirectory() as tmp:
        for i, case in enumerate(CASES, 1):
            try:
                result = trial(Path(tmp) / f"{i}.sqlite", case)
                results.append(result)
                print(i, result[2].opening, result[2].response, flush=True)
            except ValueError as error:
                print(i, error, flush=True)
    if len(results) != len(CASES):
        raise SystemExit("有场景未通过，不输出不完整的演练页。")
    root = Path(__file__).parent / "private" / "openers"
    root.mkdir(exist_ok=True, parents=True)
    with (root / f"review-{int(time())}.html").open("x", encoding="utf-8") as out:
        out.write(render(results))
