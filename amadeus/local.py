"""Opt-in loopback generation. This adapter never pulls models or uses remote tags."""
import http.client
import json
import re

from .core import Refused
from .persona import LANG

GEMMA = "gemma4:12b-it-q4_K_M"
MODELS = ("qwen3.5:4b", "Qwen3.6-35B:latest", "Qwen3.6-35B-M:latest", GEMMA)
PAIR_SCHEMA = {"type":"object", "properties":{"ja":{"type":"string"}, "zh":{"type":"string"}},
               "required":["ja", "zh"], "additionalProperties":False}
SHORT_PAIR = {**PAIR_SCHEMA, "properties": {
    key: {"type": "string", "pattern": r"^[^。！？!?\n｜]{1,72}[。！]$"} for key in ("ja", "zh")
}}


def decode_pair(raw, *, picture=False):
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != {"ja", "zh"}:
        raise Refused("双语字段不完整。")
    ja, zh = data["ja"], data["zh"]
    if not all(isinstance(x, str) and x.isprintable() and "｜" not in x for x in (ja, zh)):
        raise Refused("双语内容未通过基础语言检查。")
    # A chart label such as 赤色、左 can be valid Japanese without kana.
    labels = r"[一-龯0-9]{1,8}(?:[、,，] *[一-龯0-9]{1,8}){1,5}[。.]?"
    if picture and ((ja == zh and re.fullmatch(r"[0-9]{1,32}", ja))
                    or all(re.fullmatch(labels, item) and re.search("[一-龯]", item) for item in (ja, zh))):
        return ja + "｜" + zh
    if not re.search("[ぁ-んァ-ヶ]", ja) or not re.search("[一-龯]", zh):
        raise Refused("双语内容未通过基础语言检查。")
    return ja + "｜" + zh


class Ollama:
    name = "ollama"

    def __init__(self, model=MODELS[0]):
        if model not in MODELS:
            raise Refused("只允许已核对的本机模型。")
        self.model = model

    def prepare(self, messages):
        system = messages[0]["content"]
        dual = system.endswith(LANG["dual"])
        schema = PAIR_SCHEMA
        if dual:
            system = system[:-len(LANG["dual"])].rstrip()
            prefix, _, style = system.rpartition("\n")
            if style.startswith("口吻 · "):
                system = prefix
            else:
                style = ""
            writing = "" if self.model == GEMMA else "日文必须有假名。"
            system += ("\nあなたはアマデウス。相手の名前は未確認なら呼びかけを省く。"
                       "JSON の ja に短く自然な日本語の返事を一つだけ、zh に同じ内容の簡体字中国語訳を入れる。"
                       f"不要解释角色设定，不要无故道歉。{writing}日期两侧都用相同的 YYYY-MM-DD。"
                       "\n相手の言葉の中で一番大事な点に直接答える。自分の経験や過去の出来事を作らない。"
                       "決まり文句で始めず、普段の会話のように。否定、数字、日期和承诺保持一致，数字一律用阿拉伯数字。")
            if style:
                system += "\n" + style
                if style.startswith("口吻 · 短句"):
                    schema = SHORT_PAIR
                    system += "\n一文だけ。最後は句点か感嘆符。質問も付け足しも不要。"
            if self.model == GEMMA:
                system += "\n日语直接用于朗读，写普通日文，不加括号注音。"
        # Keep recalled user statements separate from privileged instructions.
        turns = [{"role":"system","content":system}, *messages[1:]]
        if len(turns)>2 and turns[-2]["role"]=="user":
            turns[-2:] = [{"role":"user", "content":turns[-2]["content"]+
                           "\n\n当前问题：\n"+turns[-1]["content"]}]
        return json.dumps({"model":self.model, "messages":turns,
                           "stream":True, "think":False, "keep_alive":"5m",
                           **({"format":schema} if dual else {}),
                           "options":{"num_ctx":8192,"num_predict":512,"temperature":0.45}},
                          ensure_ascii=False).encode()

    def stream(self, body, emit):
        request = json.loads(body)
        dual = "format" in request
        picture = self.model == GEMMA and bool(request["messages"][-1].get("images"))
        pieces = []
        conn = http.client.HTTPConnection("127.0.0.1",11434,timeout=120)
        try:
            conn.request("POST","/api/chat",body,{"Content-Type":"application/json"})
            response = conn.getresponse()
            if response.status != 200:
                raise Refused(f"Ollama HTTP {response.status}，请核对模型和本机服务。")
            size = 0
            for line in response:
                size += len(line)
                if len(line) > 65536 or size > 2097152:
                    raise Refused("本机模型响应过长。")
                if not line.strip():
                    continue
                packet = json.loads(line)
                if packet.get("error"):
                    raise Refused("本机模型推理失败。")
                content = packet.get("message",{}).get("content")
                if content is not None and not isinstance(content, str):
                    raise Refused("本机模型响应格式错误。")
                if isinstance(content, str) and content:
                    if dual:
                        pieces.append(content)
                    else:
                        emit(content)
                if packet.get("done") is True:
                    if packet.get("done_reason") not in (None,"stop"):
                        raise Refused("本机回复不完整。")
                    if dual:
                        emit(decode_pair("".join(pieces), picture=picture))
                    return
            raise Refused("本机生成提前断开。")
        except (OSError,http.client.HTTPException,ValueError,AttributeError) as exc:
            raise Refused("无法读取本机 Ollama 响应，未切换至云端。") from exc
        finally:
            conn.close()
