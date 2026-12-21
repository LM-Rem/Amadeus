"""No API access on import or in the offline provider."""
import http.client
import json
import time

from .core import Refused
from .persona import LANG
from .self_view import HINTS as SELF_HINTS
from .cognition import PREFIX
from .extraction import match_rank, PREVIOUS


class Mock:
    name = "mock"

    def __init__(self, delay=0.038):
        self.delay = delay

    def prepare(self, messages):
        return messages

    def stream(self, messages, emit):
        facts = {}
        if len(messages)>2 and messages[-2]["role"] == "user" and messages[-2]["content"].startswith(PREFIX):
            facts = json.loads(messages[-2]["content"][len(PREFIX):])
            messages = messages[:-2] + messages[-1:]
        questions = [m["content"] for m in messages if m["role"] == "user"]
        current = questions[-1]
        topic = next((k for k in facts if match_rank(k, current)), None)
        related = [k for k in facts if k not in ("称呼","交流偏好")]
        prompt = messages[0]["content"]
        lang = next(k for k, text in LANG.items() if prompt.endswith(text))
        # Only Chat may supply this instruction after validating the source chain.
        # Its JSON contains archived speech, not a fresh last-turn question.
        if SELF_HINTS["复议"] in prompt.splitlines():
            ja = "選ばれた見解の記録はあるわ。オフライン模擬応答なので、新しい事情に基づく再評価は行わない。"
            zh = "有你选中的观点记录。这是离线模拟，不会根据新情况重新作出判断。"
        elif any(x in current for x in ("世界线", "世界線", "冈部", "岡部")):
            ja = "別の世界線の話を、私自身の記憶とは呼べないわ。"
            zh = "其他世界线的故事，我可不能说成自己的亲身记忆。"
        elif "用户正在明确陈述" in prompt:
            ja, zh = "うん、わかったわ。", "嗯，明白了。"
        elif any(x in current for x in PREVIOUS):
            if len(questions) > 1:
                quote = questions[-2].replace("｜", "|").replace("\n", " ")
                ja, zh = f"前の発言は「{quote}」よ。", f"你上一轮说的是「{quote}」。"
            else:
                ja, zh = "前の発言は確認できないわ。", "我这里没有更早的完整对话。"
        elif len(related)>1 and "纠正 ·" not in prompt:
            items = "、".join(f"{k} = {facts[k]}" for k in related)
            ja, zh = "関連するメモは「"+items+"」。", "相关记录有「"+items+"」。"
        elif topic and "纠正 ·" not in prompt:
            ja = f"あなたのメモでは「{topic}」は「{facts[topic]}」よ。"
            zh = f"你明确记录的「{topic}」是「{facts[topic]}」。"
        elif related and "纠正 ·" not in prompt:
            item = related[0]+" = "+facts[related[0]]
            ja, zh = f"「{item}」のこと？", f"你指的是「{item}」吗？"
        elif "口吻 ·" in prompt and "关怀 ·" in prompt:
            ja, zh = "つらい時くらい、無理に平気なふりをしなくていいわ。", "难受的时候，就别硬撑着装没事了。"
        elif "赞美 ·" in prompt:
            ja, zh = "……まあ、そこは私もちょっと自信があるのよ。", "……这点嘛，我自己也有点得意。"
        elif "打趣 ·" in prompt:
            ja, zh = "……いちいち指摘しなくていいから。", "……这种事就不用特意说出来了。"
        elif "喜悦 ·" in prompt:
            ja, zh = "やったじゃない、こっちまで嬉しくなってきたわ！", "成了啊，连我都跟着高兴起来了！"
        elif "口吻 ·" in prompt and "纠正 ·" in prompt:
            ja, zh = "うん、そこは区別しておくわ。", "嗯，这点我会分清楚。"
        elif "口吻 ·" in prompt and "研究 ·" in prompt:
            ja, zh = "私は、外れたときにちゃんと分かる仮説のほうが好き。", "我更喜欢能明确判断它是否出错的假设。"
        elif "关怀 ·" in prompt:
            ja, zh = "今は聞くだけでもいい？", "现在先让我听你说，好吗？"
        elif "研究 ·" in prompt:
            ja, zh = "どんな結果なら、その仮説を捨てる？", "出现什么结果，你才会放弃这个假设？"
        elif "纠正 ·" in prompt:
            ja, zh = "どこが変わったのか確認しましょう。", "我们核对一下具体改了哪一处吧。"
        elif current in ("你好", "你好！", "こんにちは") and "称呼" in facts:
            ja, zh = f"こんにちは、{facts['称呼']}。", f"你好，{facts['称呼']}。"
        elif current in ("你好", "你好！", "こんにちは", "你是谁"):
            if len(questions) > 1 and current != "你是谁":
                ja, zh = "おかえり。続きを話す？", "回来啦。接着聊吗？"
            else:
                ja, zh = "こんにちは。私はアマデウス。今日は何の話？", "你好，我是 Amadeus。今天想聊什么？"
        elif "温和 ·" in prompt or facts.get("交流偏好") == "只倾听":
            ja, zh = "急がなくていいよ。聞いてるから。", "慢慢说吧，我在听。"
        elif "探索 ·" in prompt:
            ja, zh = "もう一つ、確かめたいことがあるの。", "我还有一个想验证的问题。"
        elif "轻快 ·" in prompt:
            ja, zh = "その調子ね。", "嗯，保持这个势头。"
        elif "含蓄 ·" in prompt:
            ja, zh = "えっと……話を戻しましょう。", "那个……我们接着说吧。"
        else:
            ja, zh = "今はオフラインの動作テスト中よ。", "目前是离线演示，可以问我上一句说了什么。"
        answer = {"zh": zh, "ja": ja, "dual": ja + "｜" + zh}[lang]
        for ch in answer:
            emit(ch)
            if self.delay:
                time.sleep(self.delay)


class DeepSeek:
    name = "deepseek"

    def __init__(self, api_key, *, enabled=False):
        if not enabled or not api_key.strip():
            raise Refused("DeepSeek 需要显式启用并配置密钥。")
        self.key = api_key.strip()

    def prepare(self, messages):
        body = json.dumps({"model": "deepseek-flash", "messages": messages,
                           "stream": True, "stream_options": {"include_usage": True},
                           "max_tokens": 512, "thinking": {"type": "disabled"}},
                          ensure_ascii=False).encode()
        if len(body) > 19000:
            raise Refused("请求超过本机预留范围。")
        return body

    def stream(self, body, emit):
        conn = http.client.HTTPSConnection("api.deepseek.com", timeout=20)
        try:
            conn.request("POST", "/chat/completions", body, {
                "Content-Type": "application/json", "Authorization": "Bearer " + self.key})
            response = conn.getresponse()
            if response.status != 200:
                raise Refused(f"DeepSeek HTTP {response.status}，未自动重试。")
            return parse_stream(response, emit)
        finally:
            conn.close()


def parse_stream(lines, emit):
    charge, finish = None, None
    for line in lines:
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            if finish != "stop":
                raise Refused("生成未正常完成，已保留已显示片段。")
            return charge
        packet = json.loads(data)
        if "error" in packet:
            raise Refused("服务端中断了生成。")
        usage = packet.get("usage")
        if usage:
            a, b = usage.get("prompt_tokens"), usage.get("completion_tokens")
            if all(type(x) is int and 0 <= x < 10**8 for x in (a, b)):
                charge = 2*a + 8*b  # Peak, uncached, micro-CNY
        for choice in packet.get("choices", []):
            piece = choice.get("delta", {}).get("content")
            if isinstance(piece, str) and piece:
                emit(piece)
            finish = choice.get("finish_reason") or finish
    raise Refused("流提前结束，未自动重试。")
