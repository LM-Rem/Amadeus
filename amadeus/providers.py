"""No API access on import or in the offline provider."""
import http.client
import json
import time

from .core import Refused
from .persona import LANG


class Mock:
    name = "mock"

    def __init__(self, delay=0.038):
        self.delay = delay

    def prepare(self, messages):
        return messages

    def stream(self, messages, emit):
        questions = [m["content"] for m in messages if m["role"] == "user"]
        current = questions[-1]
        prompt = messages[0]["content"]
        lang = next(k for k, text in LANG.items() if prompt.endswith(text))
        if any(x in current for x in ("世界线", "世界線", "冈部", "岡部")):
            ja = "別の世界線の話を、私自身の記憶とは呼べないわ。"
            zh = "其他世界线的故事，我可不能说成自己的亲身记忆。"
        elif any(x in current for x in ("上句", "上一句", "刚才", "上次", "前の発言")):
            if len(questions) > 1:
                quote = questions[-2].replace("｜", "|").replace("\n", " ")
                ja, zh = f"前の発言は「{quote}」よ。", f"你上一轮说的是「{quote}」。"
            else:
                ja, zh = "前の発言は確認できないわ。", "我这里没有更早的完整对话。"
        elif "关怀 ·" in prompt:
            ja, zh = "今は聞くだけでもいい？", "现在先让我听你说，好吗？"
        elif "研究 ·" in prompt:
            ja, zh = "どんな結果なら、その仮説を捨てる？", "出现什么结果，你才会放弃这个假设？"
        elif "纠正 ·" in prompt:
            ja, zh = "どこが変わったのか確認しましょう。", "我们核对一下具体改了哪一处吧。"
        elif current in ("你好", "你好！", "こんにちは", "你是谁"):
            if len(questions) > 1 and current != "你是谁":
                ja, zh = "おかえり。続きを話す？", "回来啦。接着聊吗？"
            else:
                ja, zh = "こんにちは。私はアマデウス。今日は何の話？", "你好，我是 Amadeus。今天想聊什么？"
        else:
            ja, zh = "今はオフラインの動作テスト中よ。", "目前是离线演示，可以问我上一句说了什么。"
        answer = {"zh": zh, "ja": ja, "dual": ja + "｜" + zh}[lang]
        for ch in answer:
            emit(ch)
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
