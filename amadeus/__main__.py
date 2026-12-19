import argparse
import http.client
import os
from pathlib import Path
import sqlite3
from datetime import datetime

from .core import Chat, Refused, cli_store, TEXT_LIMIT
from .extraction import day_at
from .review import review
from .episodes import PAGE as EXPERIENCE_PAGE, connections, entries as experience_entries
from .self_view import PAGE as SELF_PAGE, statements
from .reflection import diary, format_diary
from .threads import format_threads, review_threads
from .followup import describe, preview
from .providers import Mock, DeepSeek
from .local import Ollama, MODELS
from .playback import Speaker
from .speech import JapaneseVoice, Transcriber, VOICES, spoken
from .persona import CARDS

HELP = ("/history 最近记录   /private 私密切换   /budget 额度   /clear 清空   /quit 退出\n"
        "/review [day|week|month|year] [YYYY-MM-DD] 查看记忆变化，默认本周\n"
        "/episode 标签 查看经历来源；记录用 经历「标签」：正文\n"
        "/self 标签 查看当前人格已交付的观点、兴趣、承诺提案\n"
        "复议观点「标签」#原文编号：新情况   用此前的判断作对照\n"
        "/diary [YYYY-MM-DD] 查看本机日记预览，默认今天\n"
        "/threads 查看自然经历和可跟进主题\n"
        "/followup 预览近期跟进依据，不生成或发送消息\n"
        "/lang dual|zh|ja 切换语言   /persona 角色版本   /pending 待核请求   /settle ID 微元\n"
        "/remember 键 值   /memory [键] 查看当前或修订史   /forget 键 删除相关记录\n"
        "/auto on|off 自动提取   /agenda 查看近期安排   /source 编号 查来源\n"
        "/search 查询   /pin 键 标记重要   /unpin 键 取消重要   /semantic on|off 本机向量\n"
        "/mute 键 暂停召回   /unmute 键 恢复召回\n"
        "/find 片段 查历史原文   /erase 编号 删除原文   /reindex 重建历史索引\n"
        "/stop 停止朗读   /transcribe 本机音频路径 仅显示转写草稿")


def memory_command(chat, line):
    chat.project_focus = None
    if chat.private is not None:
        print("私密会话不读取或修改持久记忆。")
        return
    mem, scope = chat.store.memory, chat.provider.name
    parts = line.split(maxsplit=2)
    if parts[0] == "/review":
        result = review(mem, scope, int(chat.clock()), *parts[1:])
        print(result.title)
        if result.projects:
            print("本期项目 · 仅描述当期记录")
            for project in result.projects:
                print(f"{project.key} · {project.summary}")
            print("结构化记忆")
        for topic in result.topics:
            print(f"{topic.key} · {topic.summary}")
        print("用 /memory 键 查看各版，/source 编号 查来源。" if result.topics else "这段时间没有可回顾的修订。")
    elif parts == ["/followup"]:
        print(describe(preview(chat.store, scope, int(chat.clock()))))
    elif parts == ["/threads"]:
        print(format_threads(review_threads(chat.store.db, scope, int(chat.clock()))))
    elif parts[0] == "/diary" and len(parts) <= 2:
        print(format_diary(diary(chat.store.db, scope, chat.card["version"], int(chat.clock()), *parts[1:])))
    elif parts[0] == "/self" and len(parts)==2:
        before = None
        while True:
            rows = statements(chat.store.db, scope, chat.card["version"], parts[1], before)
            for row in rows[:SELF_PAGE]:
                kind = row.inquiry.title()
                print(f"#{row.source.seq} {row.source.when()} · {kind}\n{row.inquiry.question}\n{row.source.answer}")
            if not rows:
                print("此标签暂无当前角色版的可核对发言。")
            if len(rows) <= SELF_PAGE or input("输入 NEXT 查看更早发言 > ") != "NEXT":
                break
            before = rows[SELF_PAGE - 1].source.seq
    elif parts[0] == "/episode" and len(parts)==2:
        label, before = parts[1], None
        for link in connections(chat.store.db, scope, label):
            print(f"#{link.original.seq} 关联「{link.left}」↔「{link.right}」 · {link.body}")
        while True:
            rows = experience_entries(chat.store.db, scope, label, before)
            page = rows[:EXPERIENCE_PAGE]
            for row in page:
                action = "更正记录" if row.note.correction else "经历记录"
                print(f"#{row.original.seq} {row.original.when()} 北京时间 · {action}\n{row.note.body}")
            if not page:
                print("此标签暂无可回顾的来源。")
            if len(rows) <= EXPERIENCE_PAGE or input("输入 NEXT 查看更早来源 > ") != "NEXT":
                break
            before = page[-1].original.seq
    elif parts[0] == "/find" and len(parts)>1:
        text = line.split(maxsplit=1)[1]
        before = None
        while True:
            rows = chat.store.timeline.find(scope, text, before, 11)
            if not rows:
                print("没有匹配的历史记录。")
            for item in rows[:10]:
                print(f"#{item.seq} {item.when()} 北京时间 · {item.status}\n你 · {item.question}\nAmadeus · {item.answer}")
            if len(rows) < 11 or input("输入 NEXT 查看更早结果 > ") != "NEXT":
                break
            before = rows[9].seq
    elif parts[0] == "/erase" and len(parts)==2:
        seq = parts[1].lstrip("#")
        if not seq.isdecimal() or len(seq) > 18:
            raise ValueError("请提供 /find 显示的历史编号。")
        plan = chat.store.timeline.preview(scope,int(seq))
        print(f"#{plan.seq} 你 · {plan.question}")
        if input(f"删除该轮及明确引用链共 {len(plan.ids)} 轮？请输入 DELETE > ") == "DELETE":
            chat.store.timeline.erase(scope,plan)
            chat.last_plan = None
            print("已删除本机原文。历史备份和独立复述可能仍有副本。")
    elif line == "/reindex":
        chat.store.timeline.build()
        print("本机历史索引已重建。")
    elif line in ("/semantic on","/semantic off"):
        mem.enable_dense(line.endswith("on"))
        print("本次启用本机 Ollama，将发送问题与当前可检索资料到 127.0.0.1。" if mem.dense else "已停用并清理向量缓存。")
        if mem.dense and scope == "deepseek":
            print("联网对话会把召回的资料提供给 DeepSeek。仅本地查询请用 /search。")
    elif parts[0] == "/search" and len(parts)>1:
        hits = mem.search(scope,line.split(maxsplit=1)[1],int(chat.clock()))
        if mem.warning:
            print(mem.warning)
        if not hits:
            print("没有足够相关的当前记录。")
        for hit in hits:
            f = hit.fact
            cosine = f" · 余弦 {hit.similarity:.3f}" if mem.dense and hit.similarity else ""
            print(f"#{f.revision} {f.key} = {f.value} · {hit.reason} {hit.score:.3f}{cosine}")
    elif parts[0] in ("/mute","/unmute") and len(parts)==2:
        muted = parts[0] == "/mute"
        mem.mute(scope, parts[1], muted)
        chat.last_plan = None
        print("已暂停召回，仍可手动查看。" if muted else "已恢复召回。")
    elif parts[0] in ("/pin","/unpin") and len(parts)==2:
        rev = mem.mark(scope,parts[1],parts[0]=="/pin")
        print(f"已更新 #{rev} 的重要标记。")
    elif parts[0] == "/auto" and line in ("/auto", "/auto on", "/auto off"):
        if len(parts)==2:
            mem.set_auto(scope,parts[1]=="on")
        print("自动提取", "开启" if mem.automatic(scope) else "关闭")
    elif parts[0] == "/source" and len(parts)==2:
        rev = parts[1].lstrip("#")
        if not rev.isdecimal() or len(rev)>18:
            print("请输入记忆编号。")
            return
        print(mem.source(scope,int(rev)) or "没有对应记录。")
    elif line == "/agenda":
        agenda = mem.agenda(scope, int(chat.clock()), include_muted=True)
        hidden = mem.hidden(scope)
        print("北京时间 · 仅显示日期，不发送提醒" if agenda else "暂无待办日期。")
        for fact in agenda:
            suffix = " · 已暂停召回" if fact.key in hidden else ""
            print(fact.due, fact.key, f"#{fact.revision}{suffix}")
    elif parts[0] == "/remember" and len(parts) == 3:
        rev = mem.put(scope, parts[1], parts[2], int(chat.clock()))
        print(f"已保存用户陈述 #{rev}。同键再次保存即可更正。")
    elif parts[0] == "/memory" and len(parts) <= 2:
        facts = mem.versions(scope, *parts[1:])
        hidden = mem.hidden(scope)
        if not facts:
            print("没有对应记录。")
        for i, fact in enumerate(facts):
            status = "历史" if i and len(parts)==2 else "当前"
            recorded = datetime.fromtimestamp(fact.at).isoformat(timespec="seconds")
            if status == "当前" and fact.due and fact.due < day_at(chat.clock()).isoformat():
                status = "已过期"
            flag = " · 已暂停召回" if fact.key in hidden else ""
            print(f"{status} #{fact.revision} {recorded} {fact.origin} · {fact.key} = {fact.value}{flag}")
    elif parts[0] == "/forget" and len(parts) == 2:
        key = parts[1]
        count = mem.impact(scope,key)
        if input(f"将删除「{key}」全部版本及 {count} 条接收过该资料的对话（含未提及的）。输入 DELETE > ") == "DELETE":
            print("已删除版本数", mem.forget(scope,key))
            if chat.store.archive.active:
                print("恢复时将重放撤销。已有加密备份中的旧内容尚未物理清除。")
    else:
        print(HELP)


def main():
    parser = argparse.ArgumentParser(description="Amadeus · 本机文字实验")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--deepseek", action="store_true", help="启用会产生费用的联网对话")
    modes.add_argument("--local", action="store_true", help="本机 Ollama，不调用付费接口")
    modes.add_argument("--backup", action="store_true", help="Windows 加密快照并启用增量记录")
    modes.add_argument("--verify-backup", action="store_true", help="在内存中演练恢复并核对全部记录")
    modes.add_argument("--restore", action="store_true", help="仅恢复到空白库，需要同机最新增量记录")
    parser.add_argument("--model", choices=MODELS, help="选择已安装的本机模型")
    parser.add_argument("--speak", action="store_true", help="普通模式下本机固定声朗读日文")
    parser.add_argument("--voice", choices=VOICES, default="F1", help="选择固定声，仍需 --speak")
    parser.add_argument("--persona", choices=CARDS, default=CARDS[0], help="本次启动使用的角色卡")
    args = parser.parse_args()
    if args.model and not args.local:
        parser.error("--model 仅与 --local 配合使用")
    regular = Ollama(args.model or MODELS[0]) if args.local else Mock()
    if args.deepseek:
        print("将向 DeepSeek 发送本次输入、近期完整对话、相关已存资料与交流偏好，按供应商计费。")
        try:
            approved = input("确认本次启用请输入 YES > ") == "YES"
            regular = DeepSeek(os.getenv("DEEPSEEK_API_KEY", ""), enabled=approved)
        except (EOFError, KeyboardInterrupt, Refused):
            print("未启用联网。请确认授权及 DEEPSEEK_API_KEY 环境变量。")
            return 1
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    if args.restore and input("将恢复所有普通模式、记忆和账本到空白库。输入 RESTORE > ") != "RESTORE":
        return 1
    if args.backup and input("将加密保存所有普通记录和账本，后续变更持续记入本地增量库。输入 BACKUP > ") != "BACKUP":
        return 1
    with cli_store(root / "Amadeus" / "p1.sqlite3", recover=args.restore) as store:
        if args.backup or args.verify_backup or args.restore:
            try:
                if args.backup:
                    print("加密快照已通过恢复演练。请保留整个备份目录。", store.archive.export())
                    print("独立恢复凭据必须保留在原位置，不能随备份一起回滚。", store.archive.witness)
                elif not store.archive.active:
                    print("尚未启用备份。")
                    return 1
                else:
                    print("恢复并校验通过。" if args.restore else "演练校验通过。", "增量记录数", store.archive.verify())
            except (ValueError, TypeError, OSError, sqlite3.Error):
                print("备份操作失败，请核对 Windows 用户、快照、增量库和磁盘空间。")
                return 1
            return 0
        return interact(store, regular, args.deepseek, args.speak, persona=args.persona, voice=args.voice)


def interact(store, regular, online, speak=False, *, persona=CARDS[0], voice="F1"):
    chat = Chat(store, regular, lang="dual", persona=persona)
    label = "DeepSeek 联网" if online else "离线模拟，无模型推理"
    if regular.name == "ollama":
        label = "本地推理 · " + regular.model + " · 首次加载可能较慢"
    print("Amadeus · P4 语音实验   " + label)
    print("普通记录本机明文保存，勿输入敏感信息。回复中 Ctrl+C 可打断。")
    print("明确偏好和日程自动提取", "已开启，可用 /auto off 关闭。" if store.memory.automatic(regular.name) else "已关闭。")
    print(HELP)
    def receipt(index, status):
        if status == "unavailable":
            print("\n本机朗读失败，已保留文字。请检查可选依赖、模型和输出设备。")
    speaker = Speaker(receipt, lambda: JapaneseVoice(voice)) if speak else None
    transcriber = None
    try:
        while True:
            private = chat.private is not None
            try:
                line = input(("私密模拟" if private else regular.name) + " > ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not line:
                continue
            ticket = speaker.cancel() if speaker else None
            if line == "/quit":
                break
            if line == "/stop":
                print("已取消本轮朗读。" if speaker else "未开启朗读。")
                continue
            if line.split()[0] == "/transcribe":
                if private or len(line.split(maxsplit=1)) < 2:
                    print("请在普通模式指定本机音频文件。")
                    continue
                try:
                    path = Path(line.split(maxsplit=1)[1].strip('"'))
                    if str(path).startswith("\\\\") or not path.is_file():
                        raise ValueError()
                    if transcriber is None:
                        transcriber = Transcriber()
                    draft = transcriber.file(str(path))
                    print("转写草稿（未发送、未保存）", "".join(c for c in draft if c.isprintable()))
                except Exception:
                    print("无法转写。请检查本地依赖、模型和音频文件。")
                continue
            if line == "/private":
                chat.toggle_private()
                chat.provider = regular if private else Mock()
                print("私密上下文已丢弃，回到 " + regular.name if private else
                      "进入隔离模拟，不联网、不写对话库。终端滚动记录仍可见。")
            elif line.split()[0] in ("/remember", "/memory", "/review", "/episode", "/self", "/diary", "/threads", "/followup", "/forget", "/auto", "/agenda", "/source",
                                    "/search", "/semantic", "/pin", "/unpin", "/mute", "/unmute", "/find", "/reindex", "/erase"):
                try:
                    memory_command(chat,line)
                except ValueError as exc:
                    print(exc)
            elif line == "/persona":
                print(chat.card["version"], chat.lang, chat.card["identity"])
            elif line in ("/lang zh", "/lang ja", "/lang dual"):
                chat.lang = line.split()[1]
                print("当前语言模式", chat.lang)
            elif line == "/pending":
                print("请求 ID / 账期 / 预留微元")
                for row in store.pending():
                    print(*row)
            elif line.startswith("/settle ") and not private:
                try:
                    _, key, amount = line.split()
                    micro = int(amount)
                    if input(f"已按供应商账单核实 {key} 为 {micro} 微元？输入 YES > ") == "YES":
                        store.reconcile(key, micro)
                        print("账本已更新。")
                except (Refused, ValueError) as exc:
                    print(str(exc) if isinstance(exc, Refused) else HELP)
            elif line == "/history":
                for q, a, status in chat.history():
                    print(f"你 · {q}\nAmadeus [{status}] · {a}")
            elif line == "/clear":
                chat.project_focus = None
                if private:
                    chat.private.clear()
                    chat.transient.clear()
                elif input("删除当前模式的全部对话和记忆，保留账本。请输入 DELETE > ") == "DELETE":
                    store.clear(regular.name)
                else:
                    continue
                print("当前模式对话已清空。")
            elif line == "/budget":
                used, pending = store.usage()
                print(f"文字占额 {used/1e6:.6f} / {TEXT_LIMIT/1e6:.2f} 元，含 {pending} 笔待核。")
            elif line.startswith("/"):
                print(HELP)
            else:
                print("Amadeus · ", end="", flush=True)
                try:
                    pieces = []
                    def display(piece):
                        print(piece, end="", flush=True)
                        if speaker and not private and chat.lang != "zh":
                            pieces.append(piece)
                            if chat.lang == "dual":
                                speaker.submit(ticket, len(pieces), spoken(piece, chat.lang))
                    state = chat.send(line, display)
                    if speaker and state != "done":
                        speaker.cancel()
                    elif pieces and chat.lang == "ja":
                        speaker.submit(ticket, 1, "".join(pieces))
                    print(" [已打断]" if state == "stopped" else "")
                    if chat.recollection:
                        print(chat.recollection.notes())
                        chat.recollection = None
                    if not private and store.memory.warning:
                        print(store.memory.warning)
                        store.memory.warning = ""
                    if chat.saved:
                        rev, update = chat.saved
                        print(f"记忆 #{rev} · {update.key} = {update.value}  /forget {update.key}")
                except Refused as exc:
                    if speaker:
                        speaker.cancel()
                    print(f"\n{exc}")
                except (ValueError, AttributeError, TypeError, OSError, http.client.HTTPException):
                    if speaker:
                        speaker.cancel()
                    print("\n连接或响应异常。未自动重试，请检查 /budget。")
    except EOFError:
        return 0
    finally:
        if speaker:
            speaker.close()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (EOFError, KeyboardInterrupt):
        print("已退出。")
    except Refused as error:
        raise SystemExit(str(error))
    except (sqlite3.Error, OSError):
        raise SystemExit("本地存储或终端不可用，请检查权限与磁盘。")
