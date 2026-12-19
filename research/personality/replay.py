"""Deterministic persistence and prompt contract exercise. No API or real records."""
from contextlib import closing
from amadeus.core import Chat, Store
from amadeus.providers import Mock
from amadeus.persona import pair


class Inspect(Mock):
    def prepare(self, messages):
        self.messages = messages
        return messages


def run():
    store = Store(":memory:")
    with closing(store.db):
        provider = Inspect(0)
        chat = Chat(store, provider, "dual", clock=lambda: turn * 120)
        store.memory.put("mock", "面试", "周五", 0)
        for turn in range(1, 501):
            if turn == 250:
                store.memory.put("mock", "面试", "下周一", turn * 120)
            probe = turn in (1, 50, 249, 250, 500)
            question = "面试时间" if probe else ("我好累" if turn % 13 == 0 else "讨论实验")
            out = []
            chat.send(question, out.append)
            _, text = pair("".join(out))
            prompt = provider.messages[0]["content"]
            if chat.card["identity"] not in prompt or chat.card["boundary"] not in prompt:
                raise AssertionError(turn)
            if turn >= 250 and "周五" in str(provider.messages):
                raise AssertionError("superseded fact entered context")
            if probe and ("周五" if turn < 250 else "下周一") not in text:
                raise AssertionError(turn)
        if store.memory.impact("mock", "面试") != 5:
            raise AssertionError("unrelated evidence")
        store.memory.forget("mock", "面试")
        if store.db.execute("SELECT count(*) FROM turns").fetchone()[0] != 495:
            raise AssertionError("incorrect deletion scope")
        print("500 mock turns, 5 recall checks, 495 unrelated turns retained.")


if __name__ == "__main__":
    run()
