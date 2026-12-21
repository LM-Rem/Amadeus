"""Optional local-only dense retrieval and transparent deterministic ranking."""
import http.client
import json
import math
from operator import mul
import unicodedata
from dataclasses import dataclass
from .extraction import match_rank, event_parts

MODEL = "qwen3-embedding:0.6b"
PROFILE = {"称呼", "交流偏好"}


class Unavailable(Exception):
    pass


def embed(texts):
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=45)
    try:
        body = json.dumps({"model": MODEL, "input": texts, "truncate": False,
                           "keep_alive": "2m"}, ensure_ascii=False).encode()
        conn.request("POST", "/api/embed", body, {"Content-Type":"application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise Unavailable("本机模型未就绪")
        vectors = json.loads(response.read())["embeddings"]
        if not isinstance(vectors,list) or len(vectors) != len(texts):
            raise ValueError()
        result = []
        for vector in vectors:
            length = math.hypot(*vector)
            if not length or not math.isfinite(length) or len(vector) != len(vectors[0]):
                raise ValueError()
            result.append([v/length for v in vector])
        return result
    except (OSError, http.client.HTTPException, TypeError, ValueError, KeyError, OverflowError) as exc:
        raise Unavailable("本机向量服务不可用") from exc
    finally:
        conn.close()


class Dense:
    """Ephemeral index. Revision numbers are unique inside the owning DB."""
    def __init__(self, encoder=embed):
        self.encoder = encoder
        self.cache = {}

    def scores(self, facts, query):
        active = {f.revision for f in facts}
        self.cache = {k:v for k,v in self.cache.items() if k in active}
        missing = [f for f in facts if f.revision not in self.cache]
        for i in range(0,len(missing),16):
            batch = missing[i:i+16]
            vectors = self.encoder([f"{f.key}：{f.value}" for f in batch])
            for f, vector in zip(batch,vectors,strict=True):
                self.cache[f.revision] = vector
        q, = self.encoder([query])
        if any(len(v) != len(q) for v in self.cache.values()):
            self.cache.clear()
            raise Unavailable("模型维度变化")
        # Same rounded products, order and Python sum; avoid the generator frame.
        return {key:sum(map(mul,q,v)) for key,v in self.cache.items()}


@dataclass(frozen=True)
class Hit:
    fact: object
    reason: str
    score: float
    similarity: float


def rank(facts, query, now, pins, similarities, profile=False):
    text = unicodedata.normalize("NFKC",query).casefold()
    best = max(similarities.values(), default=0)
    named = set()
    parts = {}
    # Label discovery and the named-event filter use the same key per request.
    for f in facts:
        key = f.key
        if key not in parts:
            parts[key] = event_parts(key)
        kind, label = parts[key]
        if label and label in text:
            named.add(kind)
    hits = []
    for f in facts:
        kind, label = parts[f.key]
        if kind in named and (not label or label not in text):
            continue
        direct = match_rank(f.key, text)
        sim = similarities.get(f.revision,0)
        if profile and f.key in PROFILE:
            base, reason = 5, "交流配置"
        elif direct:
            base, reason = (3,"主题") if direct==2 else (2,"别名或类别")
        elif f.key not in PROFILE and f.value != "已取消" and len(f.value)>=3 and f.value.casefold() in text:
            base, reason = 1.5, "内容"
        elif sim >= max(.52, best-.05) and f.key not in PROFILE and f.value != "已取消":
            base, reason = 0, "语义"
        else:
            continue
        pinned = f.revision in pins
        age = max(0,(now-f.at)/86400) if now is not None else 0
        strength = 1 if pinned or f.due else 2 ** (-age / 30)
        if base == 0 and sim + .16*strength < .68:
            continue
        score = base + .35*sim + .18*strength + .18*pinned
        hits.append(Hit(f, reason + ("·重要" if pinned else ""), score, sim))
    return sorted(hits,key=lambda x:(-x.score, -len(x.fact.key), -x.fact.revision))
