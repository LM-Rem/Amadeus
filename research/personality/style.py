"""Manual style check against the installed loopback model, synthetic prompts only."""
from .compare import reply, QUESTIONS

EXTRA = (
    "你是不是害羞了？", "我写的代码终于跑通了！", "雨天和晴天你更喜欢哪个？",
    "你推理得还挺像样嘛。", "忙了这么久，最后还是落选了。", "上线成功了！",
)


def run():
    failed = questions = 0
    for i, prompt in enumerate((*QUESTIONS, *EXTRA), 1):
        answer = reply(prompt, "kurisu-v3")
        print(i, prompt, answer, flush=True)
        failed += answer.startswith("〔本轮未交付〕")
        questions += any(mark in answer for mark in ("？", "?"))
        if i == 2 and failed:
            raise SystemExit("请检查本机模型，停止回放。")
    print("未交付", failed, "含问号", questions, "质量须人工核对")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    run()
