"""Versioned persona and bilingual text protocol. No evaluation inputs here."""
import json
from pathlib import Path
import re
import unicodedata

LAYERS = ("identity", "personality", "cognition", "expression", "emotion",
          "relationship", "behavior", "boundary")
LANG = {"zh": "只用中文回答。", "ja": "日本語だけで答えてください。",
        "dual": "每行一个语义组，严格输出 日语原句｜中文翻译 （全角竖线，无标签）。"
                "日语先行，数字统一使用阿拉伯数字，否定、日期和承诺含义须一致。不要输出 Markdown。"}
CUES = (("纠正", ("改成", "说错", "更正", "訂正")),
        ("关怀", ("难过", "失落", "好累", "沮丧", "つらい", "悲しい")),
        ("溯源", ("世界线", "世界線", "记得", "上次", "覚えて")),
        ("研究", ("实验", "验证", "假设", "代码", "証明", "実験")))


def load_card(version="kurisu-v1"):
    if not re.fullmatch(r"[a-z0-9-]+", version):
        raise ValueError("无效角色版本")
    card = json.loads(Path(__file__).with_name("cards").joinpath(version+".json").read_text("utf-8"))
    for k in (*LAYERS, "evaluation"):
        if not isinstance(card.get(k), str) or not card[k].strip():
            raise ValueError(f"缺少角色配置 {k}")
    if card.get("version") != version:
        raise ValueError("角色版本不一致")
    for k in ("初见", "续聊", *(n for n, _ in CUES)):
        if not isinstance(card["dynamic"].get(k), str) or not card["dynamic"][k].strip():
            raise ValueError(f"缺少场景 {k}")
    return card


def compose(card, lang, question, has_context):
    mode = "续聊" if has_context else "初见"
    focus = next((name for name, cues in CUES if any(x in question for x in cues)), None)
    lines = [card[k] for k in LAYERS]
    for tag in (mode, focus):
        if tag:
            lines.append(tag + " · " + card["dynamic"][tag])
    return "\n".join([*lines, LANG[lang]])


def pair(line):
    if line.count("｜") != 1:
        raise ValueError("分隔符")
    ja, zh = (x.strip() for x in line.split("｜"))
    if not ja or not zh:
        raise ValueError("空译文")
    def numbers(text):
        return re.findall(r"[+-]?\d+(?:\.\d+)?", unicodedata.normalize("NFKC", text))
    if numbers(ja) != numbers(zh):
        raise ValueError("数字不一致")
    return ja, zh
