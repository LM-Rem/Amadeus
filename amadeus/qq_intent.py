"""Single-reply QQ private-chat media hints. No transport, memory or model calls."""
import json
import re

# Same public ID grammar as qq_media.StickerCatalog; no paths, text or URLs.
_ID = re.compile(r"[a-z][a-z0-9_-]{0,31}\Z", re.ASCII)


def normalize_options(options):
    """Return a detached JSON-safe allowlist, or None (fail closed)."""
    if type(options) is not dict or options.keys() != {"allow_voice", "sticker_ids"}:
        return None
    ids = options["sticker_ids"]
    if (type(options["allow_voice"]) is not bool or type(ids) not in (list, tuple)
            or len(ids) > 32 or any(type(i) is not str or not _ID.fullmatch(i) for i in ids)):
        return None
    return {"allow_voice": options["allow_voice"], "sticker_ids": list(dict.fromkeys(ids))}


def parse_action(raw, options):
    """Interpret an optional model hint, never as a grant or a target selector."""
    none = {"voice": False, "sticker_id": None}
    opts = normalize_options(options)
    if (opts is None or type(raw) is not dict or raw.keys() != {"voice", "sticker_id"}
            or type(raw["voice"]) is not bool):
        return none
    sid = raw["sticker_id"]
    if sid is not None and (type(sid) is not str or not _ID.fullmatch(sid)):
        return none
    return {"voice": opts["allow_voice"] and raw["voice"],
            "sticker_id": sid if sid in opts["sticker_ids"] else None}


def extend_prompt(messages, options):
    """Extend only the detached first system message for an eligible QQ job."""
    opts = normalize_options(options)
    if not opts or not (opts["allow_voice"] or opts["sticker_ids"]):
        return
    ids = json.dumps(opts["sticker_ids"], ensure_ascii=True, separators=(",", ":"))
    voice = "true 或 false" if opts["allow_voice"] else "false"
    hint = (f'本轮是 QQ 私聊。原回答 JSON 可额外附 "qq":{{"voice":false,"sticker_id":null}}。'
            f'默认仅文字；语音可选 {voice}；表情仅选 {ids} 内一个 ID 或 null。无需媒体可省略 qq。')
    if messages and messages[0].get("role") == "system" and type(messages[0].get("content")) is str:
        messages[0]["content"] += "\n" + hint
    else:
        messages.insert(0, {"role": "system", "content": hint})
