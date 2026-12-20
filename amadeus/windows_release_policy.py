"""Curated Windows preview ZIP membership and version grammar."""
import re

_RUNTIME = """__init__ __main__ archive avatar calendar_reply capture center clipboard_image cognition
companion core desktop document_input document_panel document_qa episodes extraction followup handoff
kurisu_tts kurisu_voice_worker local_readiness local management mobile_agenda motion ollama_service
persona phone_memory phone pictures playback pocket_import preview protection providers readiness_panel
recall recovery reflection retrieval review screenshot_qa self_view session speech_resume speech
startup_check startup_dependencies threads timeline voice_fast work_brief work_inbox work_sidebar
mini video_input video_panel video_qa window_layout windows_material windows_release windows_release_policy"""
_LAUNCHERS = ("Amadeus","Amadeus-Gemma","Amadeus-Live2D","Amadeus-Memory","Amadeus-Companion","Amadeus-Check")
REQUIRED = frozenset([*(f"{name}.cmd" for name in _LAUNCHERS),"README.md",
                      "amadeus/desktop.py","amadeus/__init__.py","amadeus/cards/kurisu-v3.json"])
ALLOWED = REQUIRED | frozenset([
    *(f"amadeus/{name}.py" for name in _RUNTIME.split()),
    *(f"amadeus/cards/kurisu-v{i}.json" for i in range(1,6)),
    *(f"clients/live2d/{name}" for name in ("index.html","runtime-config.js","viewer.js","viewer.css")),
    "native/performance/motion.cpp","native/performance/motion.h",
    "requirements-voice.txt","requirements-pictures.txt","requirements-kurisu-tts.txt","requirements-kurisu-pilot.txt",
    "tools/build_motion.py","tools/prepare_live2d.py","tools/prepare_kurisu_cpu.py","tools/build_windows_preview.py",
    "doc/P1使用手册.md","doc/Windows客户端设计.md","doc/Live2D表现系统设计.md","doc/语音依赖记录.md",
    "doc/Kurisu语音CPU试用.md","doc/Kurisu小模型本机训练.md","doc/Windows-preview-release.md", "doc/Windows-local-video-mini.md",
])


def allowed_member(path: str) -> bool:
    return isinstance(path,str) and path in ALLOWED


def valid_version(version: str) -> bool:
    return isinstance(version,str) and re.fullmatch(
        r"(?:0|[1-9][0-9]{0,3})[.](?:0|[1-9][0-9]{0,3})[.](?:0|[1-9][0-9]{0,3})-preview[.][1-9][0-9]{0,5}",
        version, re.ASCII) is not None

