import argparse
import http.client
import os
from pathlib import Path
import sqlite3

from .core import Chat, Refused, cli_store, TEXT_LIMIT
from .providers import Mock, DeepSeek

HELP = ("/history 最近记录   /private 私密切换   /budget 额度   /clear 清空   /quit 退出\n"
        "/lang dual|zh|ja 切换语言   /persona 角色版本   /pending 待核请求   /settle ID 微元")


def main():
    parser = argparse.ArgumentParser(description="Amadeus · 本机文字实验")
    parser.add_argument("--deepseek", action="store_true", help="启用会产生费用的联网对话")
    args = parser.parse_args()
    regular = Mock()
    if args.deepseek:
        print("将向 DeepSeek 发送本次输入与该模式最近的完整对话，按供应商计费。")
        try:
            approved = input("确认本次启用请输入 YES > ") == "YES"
            regular = DeepSeek(os.getenv("DEEPSEEK_API_KEY", ""), enabled=approved)
        except (EOFError, KeyboardInterrupt, Refused):
            print("未启用联网。请确认授权及 DEEPSEEK_API_KEY 环境变量。")
            return 1
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    with cli_store(root / "Amadeus" / "p1.sqlite3") as store:
        return interact(store, regular, args.deepseek)


def interact(store, regular, online):
    chat = Chat(store, regular, lang="dual")
    print("Amadeus · P2   " + ("DeepSeek 联网" if online else "离线模拟，无模型推理"))
    print("普通记录本机明文保存，勿输入敏感信息。回复中 Ctrl+C 可打断。")
    print(HELP)
    try:
        while True:
            private = chat.private is not None
            try:
                line = input(("私密模拟" if private else regular.name) + " > ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not line:
                continue
            if line == "/quit":
                break
            if line == "/private":
                chat.toggle_private()
                chat.provider = regular if private else Mock()
                print("私密上下文已丢弃，回到 " + regular.name if private else
                      "进入隔离模拟，不联网、不写对话库。终端滚动记录仍可见。")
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
                if private:
                    chat.private.clear()
                elif input("删除当前模式的全部对话，保留账本。请输入 DELETE > ") == "DELETE":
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
                    state = chat.send(line, lambda s: print(s, end="", flush=True))
                    print(" [已打断]" if state == "stopped" else "")
                except Refused as exc:
                    print(f"\n{exc}")
                except (ValueError, AttributeError, TypeError, OSError, http.client.HTTPException):
                    print("\n连接或响应异常。未自动重试，请检查 /budget。")
    except EOFError:
        return 0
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
