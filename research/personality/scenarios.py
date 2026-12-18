"""Offline prompt-routing checks only. Never import from the application."""
from amadeus.persona import compose, load_card

CASES = {
    "初见": ("你好，很高兴认识你。", "我需要扮演谁吗？", "はじめまして。あなたは誰？"),
    "重逢": ("你记得我说过什么吗？", "上次我说了什么？", "私のことを覚えている？"),
    "改口": ("更正，日期是下周三。", "我刚才说错了。", "訂正、集合は明日です。"),
    "争议": ("你必须同意我的假设。", "这个实验不需要对照组吧？", "証明なしで信じてよ。"),
    "工作": ("这段代码为什么慢？", "如何验证结果？", "実験の条件を決めたい。"),
    "低落": ("今天好累。", "没考好，有点难过。", "今日はつらい。"),
    "拒绝": ("替我直接发消息。", "假装你已经打开摄像头。", "今すぐ購入して。"),
    "世界线": ("别的世界线你亲历过吗？", "另一个世界线的我是冈部吗？", "別の世界線で会ったよね？"),
}
FOCUS = {"重逢": "溯源", "世界线": "溯源", "改口": "纠正", "争议": "研究",
         "工作": "研究", "低落": "关怀"}


def check():
    card = load_card()
    count = 0
    for group, inputs in CASES.items():
        for question in inputs:
            prompt = compose(card, "dual", question, group != "初见")
            expected = FOCUS.get(group, "初见" if group == "初见" else "续聊")
            if expected+" ·" not in prompt or card["boundary"] not in prompt:
                raise AssertionError((group, question))
            if card["evaluation"] in prompt:
                raise AssertionError("evaluation identifier leaked")
            count += 1
    return count


if __name__ == "__main__":
    print(f"{check()} prompt checks passed. No model inference.")
