"""Local synthetic benchmark. No chat store, no remote API."""
from time import perf_counter
from amadeus.core import Store

DOCS = ["爱好：周末登山和露营","饮食：每天早上喝一杯拿铁","交通：坐地铁去公司",
        "研究方向：人工智能与神经科学","宠物：养了一只橘猫"]
QUERIES = ["休日は山に登るのが好き？","我早餐通常喝哪种咖啡？","どうやって通勤する？",
           "我做什么领域的科研？","家里那只小动物是什么？","今晚的电影几点开始？"]
HOLDOUT = [("我平时去哪儿搭帐篷？",1), ("朝食の飲み物は何？",2),
           ("上班用什么出行方式？",3), ("我的学术方向是什么？",4),
           ("どんな猫を飼っている？",5), ("明天要交房租吗？",None),
           ("我的汽车是什么颜色？",None), ("今日は何曜日？",None)]


def run():
    store = Store(":memory:")
    try:
        memory = store.memory
        memory.enable_dense(True)
        for item in DOCS:
            memory.put("mock", *item.split("："), 12345)
        for i, query in enumerate(QUERIES):
            start = perf_counter()
            hits = memory.search("mock",query,12345)
            ms = (perf_counter()-start)*1000
            if memory.warning:
                raise RuntimeError(memory.warning)
            ids = [h.fact.revision for h in hits]
            print(i, ids, [round(h.similarity,3) for h in hits], round(ms,1),"ms")
            if ids != ([i+1] if i<len(DOCS) else []):
                raise AssertionError(i)
        for query, expected in HOLDOUT:
            hits = memory.search("mock",query,12345)
            if memory.warning:
                raise RuntimeError(memory.warning)
            print("holdout",expected,[h.fact.revision for h in hits])
    finally:
        store.db.close()


if __name__ == "__main__":
    run()
