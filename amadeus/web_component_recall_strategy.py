"""Bounded lexical hints from one ordinary Chinese/Japanese utterance.

Pure policy: no storage, model or network; returned literal spans are not facts.
The native index/runtime must still verify role, current revision and sources.
"""
from dataclasses import dataclass
import re
import unicodedata

RAW_ROLES=("user","agenda")
ASSISTANT_ROLES=("assistant",)
_PUNCT=" \t\r\n。．.!！?？、，,；;：:…〜～・"
_GENERIC=frozenset(("你好","您好","嗨","哈喽","hello","hi","hey","早","早安","早上好","上午好","中午好","下午好",
 "晚安","晚上好","谢谢","多谢","谢谢你","嗯","嗯嗯","好","好的","收到","明白","了解","知道了",
 "是","对","没错","再见","拜拜","你好呀","早呀","在吗","你在吗","还在吗","喂","辛苦了","ok","okay","おはよう","おはようございます","こんにちは","こんばんは",
 "やあ","どうも","ありがとう","ありがとうございます","おやすみ","わかった","はい","うん","そう","じゃあね"))
_GENERIC_TOPIC=frozenset(("我","你","我们","他","她","私","僕","君","あなた","什么","什么事","哪里","那件事","那次",
 "事情","情况","上次","之前","以前","刚才","当时","记忆","以前的事","最近的事","之前的事","那个人","这个",
 "那个","东西","之前那个","上一次","那个东西","做什么","我说过什么","你说过什么","我的事","喜欢什么",
 "什么东西","什么时间","什么日期","什么地方","哪里了","我是怎么说的","你是怎么说的","我怎么说的","你怎么说的","何","なに","なん","どこ","いつ","前回","以前",
 "前のこと","あれ","それ","これ","あのこと","そのこと","このこと","こと","もの","何か","思い出","何だった",
 "場所","名前","予定","記録","番号","識別番号","日程","安排","记得","想起来","放哪儿","放哪","放哪儿了"))
_REPORTED=re.compile(r"假设|假如|如果|举例|例如|有人问|他问|她问|转述|复述|模拟|角色扮演|听说|据说|仮に|例えば|もし|誰かが|彼が聞|引用|ロールプレイ")
_PRIVATE=re.compile(r"密码|口令|密钥|私钥|令牌|身份证|银行卡|信用卡|家庭住址|家庭地址|手机号|病历|password|secret|api.?key|token|パスワード|暗証番号|秘密鍵|個人情報",re.I)
_PATH=re.compile(r"://|[\\/]|(?<![\w])[A-Za-z]:|@|\$\{|[{}\[\]<>\x60]")
_LATIN=re.compile(r"^[A-Za-z0-9][A-Za-z0-9_. -]{2,47}$")
_CJK=re.compile(r"[\u3400-\u9fff\u3040-\u30ff]")

_COMMAND=re.compile(r"^(?:回忆|查找|查阅|回顾|查询)(?:一下)?\s*[:：]\s*(.+)$")
_ZH_PREFIX=re.compile(r"^(?:请(?:你)?|麻烦(?:你)?|能(?:不能)?|可以)?\s*(?:(?:你|您|红莉栖|Amadeus)\s*)?"
 r"(?:还(?:能)?记得|记不记得|记得|还能想起|想不想得起来|回忆一下|帮我回忆(?:一下)?|给我回顾一下)"
 r"\s*(?:，|一下|起)?\s*(.*)$",re.I)
_ZH_AFTER=re.compile(r"^(.+?)(?:，|,|\s)*(?:(?:你|您)?(?:还)?记得(?:吗|么|不|吧)|(?:还)?想得起来吗)$")
_TIME_Z=r"之前|以前|上次|上回|那次|那天|当时|刚才|前几天|前段时间|上周|上个月|昨天|前天|去年|一年前|\d{1,3}(?:天|个?月|年)前"
_ZH_TIME=re.compile(r"^(?:你|我|我们|咱们)?(?:"+_TIME_Z+r")\s*(.*)$")
_ZH_END=re.compile(r"(?:在哪里|在哪儿|在哪|放在哪儿|放在哪里|是什么|叫什么|何时|什么时候|几号|哪天|"
 r"哪里|哪儿|什么|多少|怎么说|怎么处理|怎么做|怎么样|到哪儿了|到哪里了|怎么回事|记得吗|还有吗|"
 r"是什么样的|了吗|吗|么|呢|吧)$")
_ZH_HEAD=re.compile(r"^(?:关于|那个|这个|曾经|最早的|最初的|(?:"+_TIME_Z+r")(?:的)?|"
 r"(?:我|你|您|我们|咱们)(?:之前|上次|曾经|以前|当时)?(?:给你|跟你|向你|和你)?"
 r"(?:提到|提过|说过|讲过|告诉过你|讨论过|一起讨论过|决定过|答应过|承诺过|说|承诺)(?:的|过)?|"
 r"说过的|承诺过的|答应过的|提过的|说了的|说的|提到的|咱们的|我们的|我的|你的)\s*")
_ZH_TAIL=re.compile(r"(?:现在|最终|原定|改期后)?(?:的(?:识别码|识别编号|编号|地点|位置|日期|时间|名称|名字|"
 r"标题|设置|参数|原话|内容|细节|结果|进度|现定日期|原定日期|截止时间|安排|日程|情况|事情)|"
 r"(?:日程|会议)?(?:最终|现在)?(?:改到|定在|放在|放到|约在|安排在)|(?:具体)?(?:现定|原定|是|在|放|叫|说|做))$")
_ZH_SPEAKER=re.compile(r"(?:你|您|她|红莉栖|Amadeus)(?:之前|以前|上次|上回|当时|刚才|曾经|那天|先前)?"
 r"(?:说过|提过|答应过|承诺过|表示过|告诉过我|告诉我的|说的|答应的|承诺的|提到的|回复过|说了)",re.I)
_JA_INTENT=re.compile(r"覚えて(?:いますか|いる|る|ますか|ます|いませんか)|覚えてた|思い出せ(?:る|ます)|思い出して|思い出したい")
_TIME_J=r"以前(?:に)?|前(?:に|回)|この前|先日|この間|去年|一年前|\d{1,3}(?:日|か月|ヶ月|年)前"
_JA_TIME=re.compile(r"^(?:"+_TIME_J+r")(.*)$")
_JA_END=re.compile(r"(?:の)?(?:何だった(?:っけ)?|どこだった(?:っけ)?|いつだった(?:っけ)?|何でしたっけ|"
 r"どこでしたっけ|どうだった(?:っけ)?|何ですか|なんだっけ|だったっけ|教えて(?:ください)?|ですか|でしたか|かな)$")
_JA_HEAD=re.compile(r"^(?:(?:"+_TIME_J+r")の?|(?:私|僕|君|あなた|紅莉栖|アマデウス)(?:が|は)?(?:前に|以前|この前)?"
 r"(?:言った|話した|約束した|教えてくれた|共有した)(?:こと|の)?|話した|言った|約束した|共有した|たずねた)\s*")
_JA_TAIL=re.compile(r"(?:の(?:識別番号|識別コード|番号|場所|位置|名前|日付|予定|日程|記録|内容|約束|話)|"
 r"について|に関して|だった|でした|[をはがへ])$")
_JA_SPEAKER=re.compile(r"(?:あなた|君|紅莉栖|アマデウス)(?:が|は)?(?:前に|以前|この前|先日)?(?:言った|話した|約束した|教えてくれた|答えた)")


@dataclass(frozen=True)
class RecallHint:
    queries: tuple[str,...]=()
    roles: tuple[str,...]=RAW_ROLES
    intent: bool=False
    quiet: bool=False
    planner_allowed: bool=True
    reason: str="ordinary"


def _clean(s):
    return unicodedata.normalize("NFKC",s).strip(_PUNCT)


def _specific(s):
    if (not 2<=len(s)<=48 or s.casefold() in _GENERIC|_GENERIC_TOPIC
            or _PATH.search(s) or _PRIVATE.search(s) or _REPORTED.search(s)):
        return False
    if len(_CJK.findall(s))>=2:
        if any(c in s for c in "！？?!。；;，,：:"):return False
        if re.fullmatch(r"(?:你|我|他|她|它|我们|你们|那|这|个|件|的|事|情|上|下|次|前|以|后|什|么|曾|经|过|说|记|得|吗|呢|啊|吧|了|有|没有|都|什么|哪里|如何)+",s):return False
        if re.fullmatch(r"(?:あれ|それ|これ|あの|その|この|こと|もの|どこ|いつ|何|なに|前|回|の|は|が|を|と|に|も|だ|った|です|か|ね)+",s):return False
        return True
    return bool(_LATIN.fullmatch(s) and len(set(s.casefold()))>=3)


def _trim_topic(s,ja=False):
    s=_clean(s)
    head,tail,end=(_JA_HEAD,_JA_TAIL,_JA_END) if ja else (_ZH_HEAD,_ZH_TAIL,_ZH_END)
    # All operations remove a contiguous prefix/suffix, never invent a synonym
    # or stitch unrelated words. Repeated removal is bounded.
    for _ in range(5):
        old=s
        s=_clean(head.sub("",s,count=1))
        s=_clean(end.sub("",s,count=1))
        s=_clean(tail.sub("",s,count=1))
        if s==old:break
    for l,r in (("「","」"),("『","』"),("“","”"),('"','"')):
        if s.startswith(l) and s.endswith(r):
            s=s[1:-1].strip();break
    if any(c in s for c in "“”「」『』\""):return ""
    return s


def _topics(span,ja=False):
    # Do not split every Chinese 和 or Japanese と; either can be in names.
    parts=re.split(r"\s*(?:、|[，,]|以及|並びに)\s*",span)
    found=[]
    for piece in parts[:3]:
        topic=_trim_topic(piece,ja)
        if _specific(topic) and topic.casefold() not in {v.casefold() for v in found}:
            found.append(topic)
        if len(found)==2:break
    return tuple(found)


def natural_memory_hint(prompt):
    if type(prompt) is not str or len(prompt)>2000:
        return RecallHint(planner_allowed=False,reason="invalid")
    s=_clean(prompt)
    if not s or s.casefold() in _GENERIC:
        return RecallHint(quiet=True,planner_allowed=False,reason="generic")
    if _PRIVATE.search(s) or _REPORTED.search(s) or s[0] in ("“","「","『",'"'):
        return RecallHint(planner_allowed=False,reason="reported_or_sensitive")
    if _PATH.search(s):return RecallHint(planner_allowed=False,reason="path_or_command")
    if (re.match(r"^(?:不要|不必|不用|别|无需)(?:你)?(?:再)?(?:回忆|查找|查询|检索|记得|提以前)",s)
            or re.search(r"思い出さなくて|思い出さないで|覚えていなくて|検索しないで",s)):
        return RecallHint(quiet=True,planner_allowed=False,reason="declined")
    roles=ASSISTANT_ROLES if _ZH_SPEAKER.search(s) or _JA_SPEAKER.search(s) else RAW_ROLES
    if m:=_COMMAND.fullmatch(s):
        return RecallHint(_topics(m[1]),roles,True,False,True,"explicit_command")
    question=("？" in prompt or "?" in prompt or bool(_ZH_END.search(s)))
    if re.match(r"^(?:你|您)?(?:还)?记得(?:带|拿|买|做|完成|打开|关闭|去|交|发|保存|提醒)",s):
        return RecallHint(planner_allowed=False,reason="current_reminder_not_recall")
    # Imperative 记得带钥匙 is not a retrieval request.
    if question or re.search(r"^(?:请|麻烦|帮我|回忆一下|查找一下)",s):
        if m:=_ZH_PREFIX.fullmatch(s):
            return RecallHint(_topics(m[1]),roles,True,False,True,"natural_zh")
        if m:=_ZH_AFTER.fullmatch(s):
            return RecallHint(_topics(m[1]),roles,True,False,True,"natural_zh")
        if m:=_ZH_TIME.fullmatch(s):
            return RecallHint(_topics(m[1]),roles,True,False,True,"natural_zh")
        if m:=_ZH_SPEAKER.search(s):
            return RecallHint(_topics(s[m.end():]),ASSISTANT_ROLES,True,False,True,"natural_zh")
    ja_intent=_JA_INTENT.search(s)
    timed_ja=_JA_TIME.fullmatch(s)
    if ja_intent or timed_ja and (_JA_END.search(s) or question):
        span=timed_ja[1].lstrip("の") if timed_ja else s
        if m:=_JA_INTENT.search(span):
            span=span[:m.start()].rstrip("、,， ") or span[m.end():].lstrip("、,， ")
        return RecallHint(_topics(span,True),roles,True,False,True,"natural_ja")
    return RecallHint(reason="ordinary")
