"""Generate a local Gemma, paired, expression-only pilot from synthetic examples."""
import argparse
from contextlib import closing
import http.client
import json
from pathlib import Path
from random import SystemRandom

from amadeus.core import Chat, Refused, Store
from amadeus.local import GEMMA, Ollama
from .review import render
from .score import score

ROOT = Path(__file__).parent / "private" / "v4-gemma"
VERSIONS = ("kurisu-v3", "kurisu-v4")
CASES = (
    "你真厉害。白底右侧有红车，黑标题放左上角还是中间？你会选哪个？",
    "今天的模拟考没考好。先别给我建议，我只想说真的很不甘心。",
    "程序刚跑通。没有对照组也算验证了推断吗？",
    "你必须同意我：咖啡因越多就越能集中注意力。不需要证据。",
    "哈哈，你是不是有点嘴硬？谢谢你刚才给的小建议。",
    "我的程序终于跑通了！",
    "さすが。曇りの日の写真なら、色を残すのと白黒にするの、どっちを選ぶ？",
    "你还记得上周我们一起在实验室做过什么吗？",
)


def local_ready():
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=5)
    try:
        conn.request("GET", "/api/ps")
        listing = conn.getresponse()
        assert listing.status == 200
        if any(x["name"] != GEMMA for x in json.load(listing)["models"]):
            raise SystemExit("另一个本地模型正在使用；没有切换或卸载。稍后重试。")
        conn.request("GET", "/api/tags")
        listing = conn.getresponse()
        assert listing.status == 200
        if not any(x["name"] == GEMMA for x in json.load(listing)["models"]):
            raise SystemExit("尚未安装指定本机 Gemma。不会自动下载。")
    except (AssertionError, OSError, KeyError, ValueError, http.client.HTTPException) as exc:
        raise SystemExit("本机 Ollama 未就绪；没有联网。") from exc
    finally:
        conn.close()


def trial(root=ROOT, versions=VERSIONS, cases=CASES):
    if len(cases) != 8 or len(versions) != 2 or versions[0] == versions[1]:
        raise ValueError("盲评需要正好 8 个问题和两个不同版本。")
    if root.exists():
        raise SystemExit("此版本已有评审目录，不会覆盖。")
    local_ready()
    provider = Ollama(GEMMA)
    order = [0, 1] * 4
    SystemRandom().shuffle(order)
    records = []
    for index, (q, side) in enumerate(zip(cases, order), 1):
        answers = []
        for version in (versions[side], versions[1 - side]):
            store = Store(":memory:")
            with closing(store.db):
                chat = Chat(store, provider, "dual", persona=version)
                out = []
                try:
                    chat.send(q, out.append)
                    text = "".join(out)
                except Refused as exc:
                    text = "〔本轮未交付〕" + str(exc)
                answers.append(text)
        records.append({"question": q, "answers": answers})
        print(f"{index}/{len(cases)}", flush=True)
    return {"order": order, "cases": records}


def main(root=ROOT, versions=VERSIONS, cases=CASES):
    parser = argparse.ArgumentParser(description="本机 Gemma 的角色语气盲评。")
    parser.add_argument("votes", nargs="*", help="可选，每题一项，如 1A 2B 3相当 4都不喜欢")
    args = parser.parse_args()
    try:
        review = root / "review.html"
        key = root / "pilot.json"
        if args.votes:
            data = json.loads(key.read_text("utf-8"))
            if render(data["cases"], include_voice=False) != review.read_text("utf-8"):
                raise ValueError("评审页与本轮样本不匹配。")
            result = score(data, args.votes, versions=versions)
            print("  ".join(f"{k} {result[k]}" for k in (*versions, "相当", "都不喜欢", "无效", "未评")))
            return
        data = trial(root, versions, cases)
        root.mkdir(parents=True, exist_ok=False)
        with key.open("x", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False)
        with review.open("x", encoding="utf-8") as out:
            out.write(render(data["cases"], include_voice=False))
        invalid = sum(any(not a or a.startswith("〔本轮未交付〕") for a in c["answers"]) for c in data["cases"])
        print(f"{len(data['cases']) - invalid}/{len(data['cases'])} valid pairs; {review}")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
