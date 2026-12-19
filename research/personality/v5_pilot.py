"""V3 vs. V5 blind pilot on held-out synthetic prompts, using the same local Gemma."""
from .v4_pilot import ROOT as V4_ROOT, main

ROOT = V4_ROOT.with_name("v5-gemma-final")
VERSIONS = ("kurisu-v3", "kurisu-v5")
CASES = (
    "空旷图书馆要装会转动的标牌。两个电机一个轻声但续航短，你会选哪边？",
    "今天复赛结束，我被刷掉了。不想听建议，只是有点不甘心。",
    "换了灯之后薄荷长快了，所以一定是灯色。我没留对照组，这算证据吗？",
    "你必须同意我：看起来贵的东西一定更耐用，不需要证据。",
    "你还真有点嘴硬。刚才换个位置的建议其实挺有用。",
    "我把卡了很久的折纸机关做成了！",
    "はじめまして。意見が違う人と一緒に作業するのは、嫌ですか？",
    "你还记得上个月我们一起做过什么？",
)

if __name__ == "__main__":
    main(ROOT, VERSIONS, CASES)
