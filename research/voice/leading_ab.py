"""Non-product F1 leading-silence A/B: fixed original text, RAM only, no playback."""
import json
from statistics import median
import unicodedata

import numpy as np

from amadeus.speech import JapaneseVoice, Transcriber

TEXTS = ("ふう、ひと休みしよう。","しっ、静かに。","ひそかに記録を確認する。","すぐに戻るよ。",
         "さっと片付けよう。","ぱっと光った。","たしかに。","はっ！")


def normalize(text):
    return "".join(ch for ch in unicodedata.normalize("NFKC",text)
                   if not ch.isspace() and not unicodedata.category(ch).startswith("P"))


def first(flags, rate):
    matches=np.flatnonzero(flags)
    return round(int(matches[0])*(rate//100)*1000/rate,1) if matches.size else None


def run():
    np.random.seed(19)
    voice, asr=JapaneseVoice("F1"), Transcriber("ja")
    rate=voice.rate
    rows=[]
    for i,text in enumerate(TEXTS,1):
        pcm=voice.generate(text)
        size=rate//100
        block=pcm[:len(pcm)//size*size].reshape(-1,size)
        rms=np.sqrt(np.mean(block*block,axis=1))
        quiet=first((rms>=1e-5)|(np.max(np.abs(block),axis=1)>=1e-4),rate)
        solid=first(rms>=.008,rate)
        assert quiet is not None and solid is not None
        trims=(0,min(240,max(0,quiet-150)),max(0,solid-30))
        transcriptions=[asr.decode(pcm[round(ms*rate/1000):],rate) for ms in trims]
        normalized=list(map(normalize,transcriptions))
        rows.append((quiet,trims,normalized,normalize(text)))
        print(json.dumps({"fixture":i,"first_detected_ms":quiet,"first_loud_ms":solid,
                          "trim_ms":trims,"early_activity_removed":[ms>quiet for ms in trims],
                          "same_as_original":[item==normalized[0] for item in normalized],
                          "strict_reference_match":[item==normalize(text) for item in normalized],
                          "punctuation_changed":[item != transcriptions[0] and normalize(item)==normalized[0]
                                                 for item in transcriptions]}),flush=True)
    for j,label in enumerate(("original","guarded","loud_threshold")):
        ms=[trims[j] for _,trims,_,_ in rows]
        print(json.dumps({"variant":label,"min_median_max_ms":[min(ms),median(ms),max(ms)],
                          "detectable_activity_lost":sum(t[j]>q for q,t,_,_ in rows),
                          "same_as_original":sum(rec[j]==rec[0] for _,_,rec,_ in rows),
                          "strict_reference_match":sum(rec[j]==ref for _,_,rec,ref in rows)}),flush=True)


if __name__ == "__main__":
    run()

