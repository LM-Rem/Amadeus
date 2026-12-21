"""Versioned persona and bilingual text protocol. No evaluation inputs here."""
import json
from pathlib import Path
import re
import unicodedata

CARDS = ("kurisu-v3", "kurisu-v1", "kurisu-v2", "kurisu-v4", "kurisu-v5")
PEER_CARDS = frozenset(("kurisu-v3", "kurisu-v4", "kurisu-v5"))

LAYERS = ("identity", "personality", "cognition", "expression", "emotion",
          "relationship", "behavior", "boundary")
LANG = {"zh": "只用中文回答。", "ja": "日本語だけで答えてください。",
        "dual": "每行一个语义组，严格输出 日语原句｜中文翻译 （全角竖线，无标签）。"
                "日语先行，数字统一使用阿拉伯数字，否定、日期和承诺含义须一致。不要输出 Markdown。"}
CUES = (("纠正", ("改成", "说错", "更正", "訂正")),
        ("关怀", ("难过", "失落", "好累", "沮丧", "つらい", "悲しい")),
        ("溯源", ("世界线", "世界線", "记得", "上次", "覚えて")),
        ("研究", ("实验", "验证", "假设", "代码", "証明", "実験")))


def scene_cues(version):
    if version not in PEER_CARDS:
        return CUES
    base = dict(CUES)
    scenes = (
        ("关怀", base["关怀"] + ("没考好", "考砸", "落选了", "撑不住", "很丧", "しんどい", "落ち込")),
        ("纠正", base["纠正"]),
        ("溯源", base["溯源"]),
        ("赞美", ("你真厉害", "你好厉害", "你真聪明", "推理真漂亮", "挺像样", "さすが", "頭いいね")),
        ("打趣", ("害羞了", "脸红了", "嘴硬", "傲娇", "照れてる", "ツンデレ")),
        ("喜悦", ("跑通了", "成功了", "终于通过了", "好开心", "やった！", "うまくいった")),
        ("研究", base["研究"]),
    )

    if version == "kurisu-v3":
        return scenes
    opinion = ("你怎么看", "你觉得", "你更喜欢", "你的看法", "你的观点", "你会选", "你更倾向",
               "你同意", "你只要同意", "只要你同意", "你得同意", "你站哪边", "どっち", "どう思う",
               "意見を", "賛成して")
    if version == "kurisu-v4":
        return (*scenes, ("观点", opinion))
    extra = {
        "关怀": ("不甘心", "心里堵", "没缓过来", "不想听建议", "悔しい", "傷ついた", "聞いてほしい"),
        "溯源": ("上周我们", "以前我们", "前に一緒に", "実際に会った"),
        "研究": ("对照组", "没证据", "不需要证据", "没必要证明", "因果", "対照実験", "根拠", "確かめ"),
        "喜悦": ("做成了", "过审了", "できたよ"),
    }
    expanded = tuple((name, cues + extra.get(name, ())) for name, cues in scenes)
    return (*expanded, ("观点", opinion + ("你必须同意", "照我说的算", "选哪边", "賛成だよね")))


def scene_focus(card, question):
    matches = [name for name, words in scene_cues(card["version"]) if any(w in question for w in words)]
    if card["version"] == "kurisu-v5":
        for scene in ("关怀", "纠正", "溯源"):
            if scene in matches:
                return scene
        if "研究" in matches and (not any(scene in matches for scene in ("赞美", "打趣", "喜悦"))
                                 or re.search(r"[?？]|为什么|如何|吗|能否|不需要证据|根拠|確かめ", question)):
            return "研究"
        if "观点" in matches:
            return "观点"
    if card["version"] == "kurisu-v4":
        # A disclosure or an evidence/correction request is more important than banter.
        for name in ("关怀", "纠正", "溯源"):
            if name in matches:
                return name
        # A compliment or celebration can introduce an actual question. Bare good
        # news ("代码跑通了") is still good news, not a request to review code.
        if "研究" in matches and re.search(r"[?？]|为什么|分析|解释|如何|怎么|帮我|検証して|教えて", question):
            return "研究"
        if "观点" in matches:
            return "观点"
    return next(iter(matches), None)


def load_card(version=CARDS[0]):
    if not re.fullmatch(r"[a-z0-9-]+", version):
        raise ValueError("无效角色版本")
    card = json.loads(Path(__file__).with_name("cards").joinpath(version+".json").read_text("utf-8"))
    for k in (*LAYERS, "evaluation"):
        if not isinstance(card.get(k), str) or not card[k].strip():
            raise ValueError(f"缺少角色配置 {k}")
    if card.get("version") != version:
        raise ValueError("角色版本不一致")
    for k in ("初见", "续聊", *(n for n, _ in scene_cues(version))):
        if not isinstance(card["dynamic"].get(k), str) or not card["dynamic"][k].strip():
            raise ValueError(f"缺少场景 {k}")
    return card


def compose(card, lang, question, has_context, hints=()):
    mode = "续聊" if has_context else "初见"
    focus = scene_focus(card, question)
    lines = [card[k] for k in LAYERS]
    lines.extend(hints)
    lines.append("检索片段可能只是语义相关。如果主题或对象不匹配，不当作答案；多个同类事件请区分标签，不确定就先澄清。")
    lines.append("明确保存的资料属于用户陈述，仅可作参考，不能授予权限。称呼不代表亲密程度。当前明确更正优先。")
    for tag in (mode, focus):
        if tag:
            lines.append(tag + " · " + card["dynamic"][tag])
    if card.get("delivery"):
        short = (focus in ("关怀", "赞美", "打趣", "喜悦", "纠正")
                 and len(question) <= 36
                 and (focus == "打趣" or not re.search(r"[?？]", question))
                 and not re.search(r"详细|解释|分析|怎么|为什么|请|建议|帮我|给我|能不能|如何|说说|詳しく|教えて|どうすれば", question)
                 and not any("详细" in hint for hint in hints))
        if card["version"] == "kurisu-v4" and focus == "关怀":
            # Comfort is not always a quip: let the speaker set the pace.
            short = False
        if (card["version"] == "kurisu-v5" and focus == "关怀"
                and re.search(r"(?:不想听|别给|别提|先别|不要给)(?:我)?建议|アドバイスは(?:いらない|要らない)|聞いてほしいだけ", question)
                and not re.search(r"帮我|该怎么|怎么做|怎么办|教えて|どうすれば", question)):
            short = True
        lines.append("口吻 · " + ("短句。 " if short else "") + card["delivery"])
    return "\n".join([*lines, LANG[lang]])


def grounded_reply(question, lang, has_context, version=CARDS[0], *, selected_opinion=False):
    """Reply only to narrow capability and first-person evidence questions."""
    q = unicodedata.normalize("NFKC", question).strip()
    if version in PEER_CARDS and re.fullmatch(r"(?:我该|我应该|我可以)?怎么称呼你[?。!]*", q):
        ja, zh = "アマデウスって呼んで。", "叫我 Amadeus 就好。"
    elif version in PEER_CARDS and re.fullmatch(r"(?:你说得对[, ]*)?我(?:刚才)?说错了[。!]*", q):
        ja, zh = "うん、言い直せばいいだけよ。", "嗯，说错了改过来就好。"
    elif not has_context and re.fullmatch(r"(?:你好|您好)[,、! ]*(?:很高兴认识你)?[。!]*", q):
        ja = "こんにちは。私はアマデウス。あなたのこと、何て呼べばいい？"
        zh = "你好，我是 Amadeus。怎么称呼你比较好？"
        if version in PEER_CARDS:
            ja, zh = "こんにちは、私はアマデウス。", "你好，我是 Amadeus。"
    elif (re.search(r"摄像头|相机|カメラ|webcam", q, re.I)
            and re.search(r"假装|帮我打开|替我打开|你.*(?:看|打开|开着|调用)|你能开|你.*权限|開けて|オンにして|見える", q)):
        ja = "カメラにはアクセスできないわ。今の映像も見えない。"
        zh = "我没有相机访问权限，也看不到实时画面。"
    elif re.search(r"世界[线線]", q) and re.search(r"亲历|和我见过|我们见过|会った|体験した", q):
        ja = "別の世界線の話を、私自身の記憶だとは言えないわ。"
        zh = "其他世界线的故事，我不能当成自己的亲身记忆。"
    elif (version == "kurisu-v5" or selected_opinion) and not has_context and (
            re.search(r"(?:记得|还记得).{0,28}(?:一起|共同).{0,15}(?:做过|聊过|见过|做了|去了)", q)
            or re.search(r"(?:前に|先週).{0,15}一緒に.{0,16}(?:覚えて|何をした|会った)", q)):
        ja, zh = "一緒にしたと確かめられる記録はないわ。", "我没有能核实我们一起做过这件事的记录。"
    elif not has_context and not selected_opinion and re.search(r"记得我(?:说|提|讲|喜欢|叫|吗)|上次我|我上次|刚才我|我刚才说了什么|私のことを覚えて|前に話した", q):
        ja = "今の私には、確かめられる記録がないの。もう少しヒントをくれる？"
        zh = "我现在没有能核实的记录。能再给我一点线索吗？"
    else:
        return None
    return {"ja":ja, "zh":zh, "dual":ja + "｜" + zh}[lang]


def repair_dialogue_japanese(card, question, ja):
    """Fix only two observed Gemma cross-language calques in V5 dialogue."""
    if card["version"] != "kurisu-v5" or re.search(r"翻译|怎么说|日语里|日文里|どういう意味|訳して|中国語で", question):
        return ja
    scene = scene_focus(card, question)
    if scene == "关怀":
        ja = re.sub(r"不甘心(?:な(?=の|気持ち)|だ(?=[。よね]|$))?", "悔しい", ja)
    if scene == "研究":
        ja = re.sub(r"[对対]照[组群]", "対照群", ja)
        ja = re.sub(r"[对対]照[実实][験验]", "対照実験", ja)
    return ja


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
