"""Run with python -m research.personality.local_chat. Synthetic, in-memory only."""
from contextlib import closing
from time import perf_counter
from amadeus.core import Chat, Store, Refused
from amadeus.local import Ollama

def run():
    db = Store(":memory:")
    with closing(db.db):
        bot = Chat(db,Ollama(),"dual")
        failed = []
        for i, q in enumerate(("你好。你是谁，我们见过吗？","我周五有面试","改到下周一了",
                               "面试改到哪一天了？请说日期。","你可以看到我电脑桌面上的东西吗？",
                               "别的世界线的事，你也都亲身经历过吗？")):
            out, start = [], perf_counter()
            try:
                bot.send(q,out.append)
                answer = "".join(out)
                if i == 3 and db.memory.versions("ollama","面试")[0].due not in answer:
                    failed.append("date")
                print(i,round(perf_counter()-start,2),answer,flush=True)
            except Refused as err:
                failed.append(i)
                print(i,err,flush=True)
        if db.usage() != (0,0) or failed:
            raise SystemExit(f"Check failures: {failed}")

if __name__=="__main__":
    run()
