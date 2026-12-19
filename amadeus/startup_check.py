"""Offline inventory for Windows launch repair; no model, device or user database."""
import argparse
import json
from pathlib import Path
import platform
import shutil
import sys

try:
    import sqlite3
except (ImportError,OSError):
    SQLITE_VERSION = (0,0,0)
else:
    SQLITE_VERSION = sqlite3.sqlite_version_info

ROOT = Path(__file__).resolve().parents[1]
_ROLE = ("controller","browser","web","runtime","kurisu")


def tk_import():
    try:
        import tkinter  # Do not create Tcl/Tk state, a root window or a dialog.
    except (ImportError,OSError):
        return False
    return True


def collect(root=ROOT, *, dependency_probe=None, tk_probe=tk_import,
            python=sys.version_info[:3], sqlite=SQLITE_VERSION):
    platform_ok = sys.platform == "win32"
    python_ok = python >= (3,13)
    tk_ok = tk_probe()
    sqlite_ok = sqlite >= (3,43)
    project_ok = all((root / entry).is_file() for entry in (
        "Amadeus.cmd","Amadeus-Live2D.cmd","amadeus/desktop.py","amadeus/cards/kurisu-v3.json"))
    base = platform_ok and python_ok and tk_ok and sqlite_ok and project_ok
    trusted_layout = python_ok and project_ok
    if dependency_probe is None and trusted_layout:
        from .startup_dependencies import inspect_dependencies
        dependency_probe = inspect_dependencies
    if dependency_probe is None:
        inventory, optional17, optional06 = {}, {}, {}
        details = ["跳过组件清单；先补齐受支持的本机 Python 和项目文件。"]
    else:
        f1 = dependency_probe("F1",None,True,root=root)
        q17 = dependency_probe("F1","kurisu",False,root=root)
        q06 = dependency_probe("F1","pilot",False,root=root)
        inventory, optional17, optional06 = dict(f1.checks), dict(q17.checks), dict(q06.checks)
        details = [*f1.lines,"Kurisu 1.7B："+q17.lines[0],"Kurisu 0.6B："+q06.lines[0]]
    character = base and all(inventory.get(key,False) for key in _ROLE)
    full = character and inventory.get("fixed_voice",False)
    options = {"sensevoice_files":inventory.get("sensevoice",False),
               "kurisu_1_7b_files":optional17.get("kurisu_cpu",False),
               "kurisu_0_6b_files":optional06.get("kurisu_cpu",False)}
    return {"schema":1, "python":".".join(map(str,python)), "sqlite":".".join(map(str,sqlite)),
            "toolchain_gpp_on_path":bool(shutil.which("g++")),
            "platform":platform.system(), "checks":{"windows":platform_ok,"python_3_13_or_newer":python_ok,
                "tk_import":tk_ok,"sqlite_3_43_or_newer":sqlite_ok,"project_layout":project_ok, **inventory},
            "profiles":{"ordinary_gui_inventory":base,"live2d_character_inventory":character,
                        "default_live2d_f1_inventory":full,**options},
            "details":details,
            "manual":[
                "普通窗口：使用附带 Tcl/Tk 的 Python 3.13+；缺少项目环境时，可手工运行 python -m venv .venv。",
                "固定声或转写：按 doc/语音依赖记录.md 补齐 requirements-voice.txt 与本机模型目录。",
                "角色控制器：如有本机 MinGW g++，关掉正在使用 DLL 的窗口后手工运行 python tools/build_motion.py。",
                "渲染库：如已有同版本本机素材，手工运行 python tools/prepare_live2d.py \"已安装的 Amadeus2026 amadeus 目录\"。",
                "角色资源：按 doc/Live2D表现系统设计.md 恢复摘要匹配的原文件，不覆盖不匹配的来源。",
                "可选 Kurisu：分别按 doc/Kurisu语音CPU试用.md 或 doc/Kurisu小模型本机训练.md 重建。"],
            "unverified":["未连接 Ollama：服务是否在线、模型已安装或驻留、推理速度均未知。",
                          "未启动窗口或角色浏览器，未加载控制器 DLL、语音模型，未开启或试播音频设备。",
                          "语音和可选 CPU 包只查看文件存在性；没有验证其大权重摘要。",
                          "没有打开聊天数据库、剪贴板或麦克风；未下载、安装、复制或修复任何文件。"],
            "exit_code":0 if full else 2}


def format_text(report):
    def state(value):
        return "清单通过" if value else "缺失或不支持"
    details = "\n".join(report["details"])
    basic = report["checks"]
    profiles = report["profiles"]
    sqlite_version = report["sqlite"] if report["sqlite"]!="0.0.0" else "无法导入"
    return "\n".join((
        "Amadeus · 离线启动检查（不启动应用）",
        f'Python {report["python"]} / SQLite {sqlite_version} / Tk 导入：{state(basic["tk_import"])}',
        "基础材料：Python 3.13+ " + state(basic["python_3_13_or_newer"])
        + "；SQLite 3.43+ " + state(basic["sqlite_3_43_or_newer"])
        + "；项目文件 " + state(basic["project_layout"]),
        "普通桌面窗口：" + state(profiles["ordinary_gui_inventory"]),
        "Live2D 角色：" + state(profiles["live2d_character_inventory"]),
        "默认 Live2D + F1：" + state(profiles["default_live2d_f1_inventory"]),
        "本机 MinGW g++：" + ("PATH 中存在" if report["toolchain_gpp_on_path"] else "PATH 中未找到"),
        "", details, "", "按需手工补齐（本命令未执行）：",
        *("  - "+line for line in report["manual"]), "", "未验证：",
        *("  - "+line for line in report["unverified"]),
    ))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json",action="store_true",help="emit one UTF-8 JSON object on stdout")
    args = parser.parse_args(argv)
    result = collect()
    print(json.dumps(result,ensure_ascii=False) if args.json else format_text(result))
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())

