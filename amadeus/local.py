"""Opt-in loopback generation. This adapter never pulls models or uses remote tags."""
import http.client
import json
import io
import re
import select
import socket
from time import monotonic

from .core import Refused
from .persona import LANG, pair
from .voice_fast import MAX_PREFIX, OPEN, closed_first_japanese

GEMMA = "gemma4:12b-it-q4_K_M"
MODELS = ("qwen3.5:4b", "Qwen3.6-35B:latest", "Qwen3.6-35B-M:latest", GEMMA)
PAIR_SCHEMA = {"type":"object", "properties":{"ja":{"type":"string"}, "zh":{"type":"string"}},
               "required":["ja", "zh"], "additionalProperties":False}
SHORT_PAIR = {**PAIR_SCHEMA, "properties": {
    key: {"type": "string", "pattern": r"^[^。！？!?\n｜]{1,72}[。！]$"} for key in ("ja", "zh")
}}


class LocalAttachmentUnreachable(Refused):
    """A refused loopback connection before any document request was sent."""


_BILINGUAL_CHECK = "双语内容未通过基础语言检查。"
_LINE_ENDS = frozenset("。！？")
_LINE_WRAPPERS = frozenset((*OPEN, *OPEN.values(), "'", '"', "`", "<", ">", "《", "》", "〈", "〉",
                            "〔", "〕", "［", "］", "｛", "｝"))


class BilingualReplyRejected(ValueError):
    """Ordinary local text had both fields but no safe bilingual reply."""

    def __init__(self):
        super().__init__(_BILINGUAL_CHECK)


def _printable_pair(ja, zh):
    return all(isinstance(text,str) and text.isprintable() and "｜" not in text for text in (ja,zh))


def _bilingual_scripts(ja, zh):
    return re.search("[ぁ-んァ-ヶ]",ja) and re.search("[一-龯]",zh)


def _fold_parallel_sentences(ja, zh):
    """Keep one pair: accept only clearly parallel, complete single lines."""
    if not isinstance(ja,str) or not isinstance(zh,str):
        raise BilingualReplyRejected()
    japanese, chinese = (text.replace("\r\n","\n").split("\n",3) for text in (ja,zh))
    if not 2 <= len(japanese) == len(chinese) <= 3:
        raise BilingualReplyRejected()
    for left,right in zip(japanese,chinese):
        if not _printable_pair(left,right) or not _bilingual_scripts(left,right):
            raise BilingualReplyRejected()
        if any(line != line.strip() or line[-1] not in _LINE_ENDS
               or set(line[:-1]).intersection("。！？!?") or set(line) & _LINE_WRAPPERS
               for line in (left,right)):
            raise BilingualReplyRejected()
        try:
            pair(left+"｜"+right)
        except ValueError:
            raise BilingualReplyRejected() from None
    ja,zh = "".join(japanese),"".join(chinese)
    try:
        pair(ja+"｜"+zh)  # Retain the ordinary numeric-pair gate on the full reply.
    except ValueError:
        raise BilingualReplyRejected() from None
    return ja,zh


def decode_pair(raw, *, picture=False, ordinary_text=False):
    def no_duplicates(items):
        result = dict(items)
        if len(result) != len(items):
            raise Refused("双语字段重复。")
        return result
    data = json.loads(raw, object_pairs_hook=no_duplicates)
    if not isinstance(data, dict) or set(data) != {"ja", "zh"}:
        raise Refused("双语字段不完整。")
    ja, zh = data["ja"], data["zh"]
    ordinary_text = ordinary_text and not picture
    if ordinary_text and any(isinstance(text,str) and "\n" in text for text in (ja,zh)):
        ja,zh = _fold_parallel_sentences(ja,zh)
    failure = BilingualReplyRejected if ordinary_text else lambda:Refused(_BILINGUAL_CHECK)
    if not _printable_pair(ja,zh):
        raise failure()
    # A chart label such as 赤色、左 can be valid Japanese without kana.
    labels = r"[一-龯0-9]{1,8}(?:[、,，] *[一-龯0-9]{1,8}){1,5}[。.]?"
    if picture and ((ja == zh and re.fullmatch(r"[0-9]{1,32}", ja))
                    or all(re.fullmatch(labels, item) and re.search("[一-龯]", item) for item in (ja, zh))):
        return ja + "｜" + zh
    if not _bilingual_scripts(ja,zh):
        raise failure()
    return ja + "｜" + zh


class _StopReadable(io.RawIOBase):
    """Socket reader that observes the stop event even before HTTP headers arrive."""
    def __init__(self, source, stop):
        super().__init__()
        self.source = source.dup()
        self.stop = stop

    def readable(self):
        return True

    def readinto(self, target):
        if not target:
            return 0
        timeout = self.source.gettimeout()
        deadline = monotonic() + (timeout if timeout is not None else 120)
        while not self.stop.is_set():
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError("本机响应读取超时")
            readable, _, _ = select.select((self.source,),(),(),min(.05,remaining))
            if readable and not self.stop.is_set():
                return self.source.recv_into(target)
        raise KeyboardInterrupt()

    def close(self):
        if not self.closed and getattr(self,"source",None) is not None:
            self.source.close()
        super().close()


class _StopSocket:
    """Keep a bounded duplicate reader through HTTP/1.0 close-delimited replies."""
    def __init__(self, source, stop):
        self.source, self.stop, self.readers = source, stop, []

    def __getattr__(self, name):
        return getattr(self.source,name)

    def makefile(self, mode):
        if mode != "rb":
            raise ValueError("本机响应必须以二进制读取")
        reader = io.BufferedReader(_StopReadable(self.source,self.stop))
        self.readers.append(reader)
        return reader

    def close_readers(self):
        for reader in self.readers:
            reader.close()


class Ollama:
    name = "ollama"

    def __init__(self, model=MODELS[0], *, port=11434):
        if model not in MODELS:
            raise Refused("只允许已核对的本机模型。")
        if type(port) is not int or not 1 <= port <= 65535:
            raise Refused("仅允许本机 Ollama 端口。")
        self.port = port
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
        return self.stream_with_preview(body, emit, None, None)

    def stream_document(self, body, cancelled):
        if self.model != GEMMA or not isinstance(body,bytes) or len(body) > 12288:
            raise Refused("本机文档请求范围无效。")
        return self._stream_reply(body, None, None, cancelled, document=True)

    def stream_with_preview(self, body, emit, preview, cancelled):
        return self._stream_reply(body, emit, preview, cancelled)

    def _stream_reply(self, body, emit, preview, cancelled, *, document=False):
        if cancelled is not None and cancelled.is_set():
            raise KeyboardInterrupt()
        request = json.loads(body)
        dual = "format" in request
        picture = self.model == GEMMA and bool(request["messages"][-1].get("images"))
        if document and (not dual or picture or request.get("model") != GEMMA or request.get("tools")):
            raise Refused("本机文档请求格式无效。")
        ordinary_text = (not document and not picture and preview is None
                         and request.get("format") == PAIR_SCHEMA and not request.get("tools")
                         and all(isinstance(message,dict) and message.keys() <= {"role","content"}
                                 for message in request["messages"]))
        preview = preview if dual and self.model == GEMMA and not picture and not document else None
        prefix = ""
        pieces = []
        conn = http.client.HTTPConnection("127.0.0.1",self.port,timeout=120)
        reader = response = None
        try:
            if document:
                # Only a refusal before request() is known not to have sent the preview.
                try:
                    conn.connect()
                except ConnectionRefusedError as exc:
                    if cancelled is not None and cancelled.is_set():
                        raise KeyboardInterrupt() from None
                    raise LocalAttachmentUnreachable("本机 Gemma 未接受连接，本次没有发送附件。") from exc
                if cancelled is not None and cancelled.is_set():
                    raise KeyboardInterrupt()
            conn.request("POST","/api/chat",body,{"Content-Type":"application/json"})
            if cancelled is not None and isinstance(conn.sock,socket.socket):
                reader = _StopSocket(conn.sock,cancelled)
                conn.sock = reader
            response = conn.getresponse()
            if response.status != 200:
                raise Refused(f"Ollama HTTP {response.status}，请核对模型和本机服务。")
            size = 0
            cap = 32768 if document else 2097152
            packets = iter(lambda:response.readline(cap+1),b"") if document else response
            for line in packets:
                if cancelled is not None and cancelled.is_set():
                    raise KeyboardInterrupt()
                size += len(line)
                if len(line) > 65536 or size > cap:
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
                        if preview is not None and packet.get("done") is not True:
                            prefix += content
                            if len(prefix) > MAX_PREFIX:
                                preview = None
                            else:
                                hint = closed_first_japanese(prefix)
                                if hint is not None:
                                    try:
                                        preview(hint)
                                    except Exception:
                                        pass  # Optional preparation cannot veto validated delivery.
                                    preview = None
                    else:
                        emit(content)
                if packet.get("done") is True:
                    if packet.get("done_reason") not in (None,"stop"):
                        raise Refused("本机回复不完整。")
                    if document:
                        return "".join(pieces)
                    if dual:
                        emit(decode_pair("".join(pieces),picture=picture,ordinary_text=ordinary_text))
                    return
            raise Refused("本机生成提前断开。")
        except TimeoutError as exc:
            if cancelled is not None and cancelled.is_set():
                raise KeyboardInterrupt() from None
            raise Refused("等待本机 Ollama 答复超时，请检查本机服务后手动重试；未切换至云端。") from exc
        except BilingualReplyRejected:
            if cancelled is not None and cancelled.is_set():
                raise KeyboardInterrupt() from None
            raise
        except (OSError,http.client.HTTPException,ValueError,AttributeError) as exc:
            if cancelled is not None and cancelled.is_set():
                raise KeyboardInterrupt() from None
            raise Refused("无法读取本机 Ollama 响应，未切换至云端。") from exc
        finally:
            try:
                if response is not None:
                    response.close()
            finally:
                conn.close()
                if reader is not None:
                    reader.close_readers()
