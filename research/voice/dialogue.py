"""Synthetic Qwen → Japanese fixed voice → local ASR, with no sound devices."""
from contextlib import closing
from threading import Event
from time import perf_counter

from amadeus.core import Chat, Store
from amadeus.local import Ollama
from amadeus.playback import Speaker
from amadeus.speech import JapaneseVoice, Transcriber, spoken


def run():
    store = Store(":memory:")
    chat = Chat(store, Ollama(), "dual")
    voice = JapaneseVoice()
    asr = Transcriber()
    ready = Event()
    def sink(samples, rate, ticket):
        if not ready.is_set():
            result.append((perf_counter()-start, samples, rate))
            ready.set()
    def report(i, status):
        if status == "unavailable":
            ready.set()
    player = Speaker(report, lambda: voice, sink)
    with closing(store.db), closing(player):
        for question in ("你好，今天想研究什么？只说一句。", "明天有面试", "怎么准备面试？只给一句建议。"):
            ticket = player.cancel()
            ready.clear()
            result, lines = [], []
            start = perf_counter()
            def emit(line):
                lines.append((perf_counter()-start, spoken(line, "dual")))
                if len(lines) == 1:
                    if not player.submit(ticket, 1, lines[0][1]):
                        raise RuntimeError("speech queue rejected first group")
            chat.send(question, emit)
            if not ready.wait(30) or not result:
                raise RuntimeError("no synthesized audio")
            elapsed, samples, rate = result[0]
            print(question, "first_text", round(lines[0][0],3), "first_pcm", round(elapsed,3),
                  "source", lines[0][1], "decoded", asr.decode(samples, rate), flush=True)


if __name__ == "__main__":
    run()
