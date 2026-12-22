import getpass
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
import webbrowser
import argparse
from amadeus.web_avatar_lab import make_http_server


def main():
    p = argparse.ArgumentParser(description="Private local-only synthetic avatar lab; no real data or model calls.")
    p.add_argument("--model-dir", type=Path)
    p.add_argument("--runtime-dir", type=Path)
    p.add_argument("--choose-project-model", action="store_true")
    args = p.parse_args()
    if args.choose_project_model:
        if args.model_dir is not None or args.runtime_dir is not None:
            p.error("不能混用路径与交互选择")
        root = Path(__file__).resolve().parents[2] / "assets" / "live2d"
        print("本机角色目录：", root / "kurisu-new", "\n本机运行时目录：", root / "runtime")
        if input("本次加载以上角色吗？[y/N] ").strip().lower() in ("y", "yes", "是"):
            args.model_dir, args.runtime_dir = root / "kurisu-new", root / "runtime"
    password = getpass.getpass("本次本机口令（16字符以上；直接回车则生成随机试用口令）：")
    if not password:
        password = secrets.token_urlsafe(18)
        print("仅在本机网页输入此临时口令：", password)
    with TemporaryDirectory(prefix="amadeus-avatar-local-") as tmp:
        try:
            server = make_http_server(Path(tmp)/"fixture.sqlite3", password,
                                      model_root=args.model_dir, runtime_root=args.runtime_dir)
        except (OSError, RuntimeError, ValueError):
            p.exit(2, "启动失败。请检查临时口令、两个本地素材目录及固定来源摘要。\n")
        with server:
            print("仅本机试验，非公网；请只用合成资料。按 Ctrl+C 关闭。", flush=True)
            print(server.origin+"/", flush=True)
            webbrowser.open(server.origin+"/")
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.replica.stop()


if __name__ == "__main__":
    main()
