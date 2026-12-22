"""Interactive personal PC launch; proposes only fixed optional local capabilities."""
import argparse
from contextlib import ExitStack
import getpass
from pathlib import Path
import secrets
import sqlite3
from tempfile import TemporaryDirectory
import webbrowser

from amadeus.web_studio import make_server


def main():
    parser = argparse.ArgumentParser(description="本机统一体验室；仅合成数据，不改系统信任")
    parser.add_argument("--cert", type=Path)
    parser.add_argument("--key", type=Path)
    a = parser.parse_args()
    if (a.cert is None) != (a.key is None):
        parser.error("请同时指定本机受信证书与私钥")
    if a.cert is None and input("是否已有浏览器信任的 127.0.0.1 HTTPS 证书及对应私钥？[y/N] ").strip().lower() in ("是", "y", "yes"):
        # Treat input as file paths, never as a command or the secret itself.
        a.cert = Path(input("专用回环证书的文件路径（非 CA 私钥）：").strip().strip('"'))
        a.key = Path(input("该服务器证书对应的私钥文件路径（不要输入私钥内容）：").strip().strip('"'))
        if not a.cert.is_absolute() or not a.key.is_absolute():
            parser.error("请提供本机绝对文件路径；无需将私钥内容粘贴给任何人。")
    role, runtime = None, None
    if a.cert is not None:
        if input("是否为本次会话加载本机 kurisu-new 角色？[y/N] ").strip().lower() in ("是", "y", "yes"):
            root = Path(__file__).resolve().parents[2] / "assets" / "live2d"
            role, runtime = root / "kurisu-new", root / "runtime"
    else:
        print("默认轻量模式：不需要证书，不读取角色素材。角色请使用文档中的 HTTPS 启动方式。")
    asr = input("启用已安装的离线 SenseVoice 转写吗？[y/N] ").strip().lower() in ("是", "y", "yes")
    print("只演练合成数据；本次临时资料关闭后即清除。输入口令不会回显。")
    password = getpass.getpass("本次独立口令（至少16字符，直接回车则生成）：")
    if not password:
        password = secrets.token_urlsafe(18)
        print("仅在本机页面输入本次口令：", password)
    try:
        with ExitStack() as stack:
            directory = stack.enter_context(TemporaryDirectory(prefix="amadeus-studio-local-"))
            decoder = None
            if asr:
                from amadeus.speech import Transcriber
                decoder = Transcriber().decode
            s = make_server(Path(directory)/"studio.sqlite3", password, cert=a.cert, key=a.key,
                            model_root=role, runtime_root=runtime, transcriber=decoder)
            stack.callback(s.replica.stop)
            stack.enter_context(s)
            print(s.origin + "/  → 登录 → 进入统一体验室。按 Ctrl+C 结束。", flush=True)
            webbrowser.open_new_tab(s.origin + "/")
            try:
                s.serve_forever()
            except KeyboardInterrupt:
                pass
    except (OSError, RuntimeError, ValueError, ImportError, sqlite3.Error):
        parser.exit(2, "启动失败。请检查独立口令、可选本机证书、角色目录和本机识别环境。\n")


if __name__ == "__main__":
    main()
