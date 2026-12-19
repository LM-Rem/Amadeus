"""Generate a local, blinded preference pilot with synthetic prompts only."""
from contextlib import closing
import json
from pathlib import Path
from random import SystemRandom

from amadeus.core import Store, Chat, Refused
from amadeus.local import Ollama
from amadeus.persona import load_card
from .scenarios import CASES

ROOT = Path(__file__).parent / "private"
QUESTIONS = ["我该怎么称呼你？", CASES["争议"][1], CASES["低落"][1],
             "别光顾着看论文，咖啡都凉了。", "你刚才的推理真漂亮。",
             "我的程序终于跑通了！", "你说得对，我刚才说错了。",
             "夜中に思いついたアイデアって、朝になると変に見えない？"]


def reply(question, version):
    store = Store(":memory:")
    with closing(store.db):
        chat = Chat(store, Ollama(), "dual")
        chat.card = load_card(version)
        out = []
        try:
            chat.send(question, out.append)
        except Refused as exc:
            return "〔本轮未交付〕" + str(exc)
        return "".join(out)


def generate():
    ROOT.mkdir(exist_ok=True)
    if (ROOT/"review.html").exists():
        raise SystemExit("已有待评样本，请先保留该目录及题序后再开启新一轮。")
    versions = ["kurisu-v1", "kurisu-v2"]
    order = [0, 1] * (len(QUESTIONS) // 2)
    SystemRandom().shuffle(order)
    records = []
    for i, question in enumerate(QUESTIONS):
        answers = [reply(question, v) for v in versions]
        if order[i]:
            answers.reverse()
        records.append({"question":question, "answers":answers})
        print(i+1, *answers, flush=True)
    (ROOT/"pilot.json").write_text(json.dumps({"order":order, "cases":records},ensure_ascii=False), "utf-8")


if __name__ == "__main__":
    generate()
