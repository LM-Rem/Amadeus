"""Cross-platform offline local preview for Neo-Amadeus live UI, memory, private mode, and dual stacks.

Uses synthetic isolated AMF1 storage and loopback HTTPS only. Never touches real databases,
keys, paid APIs, or remote hosts. Serves local private `.av86` read-only if present.
"""
import argparse
from contextlib import ExitStack, contextmanager
from datetime import date, datetime, timedelta, timezone
import getpass
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Lock, Thread
from collections import OrderedDict

from . import (
    web_current_speech as current,
    web_daily_live as live,
    web_live_context as live_ctx,
    web_live_providers as providers,
    web_pc_bridge as pc_bridge,
    web_provider_service as gate,
    web_unified as unified,
    web_voice,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_AVATAR = _REPO_ROOT / "assets" / "live2d" / "私人角色.av86"
_SYNTH_KEY = "sk-local-offline-preview-key-000000"


def _find_openssl():
    found = shutil.which("openssl")
    if found:
        return found
    if (git := shutil.which("git")):
        bundled = Path(git).parent.parent / "mingw64" / "bin" / "openssl.exe"
        if bundled.is_file():
            return str(bundled)
    for candidate in (
        r"C:\Program Files\Git\mingw64\bin\openssl.exe",
        r"C:\Program Files\Git\usr\bin\openssl.exe",
        r"C:\Program Files (x86)\Git\usr\bin\openssl.exe",
    ):
        if Path(candidate).is_file():
            return candidate
    raise RuntimeError("openssl_not_found")


def _make_ca_and_leaf(directory):
    openssl = _find_openssl()
    d = Path(directory)
    ca_key, ca_crt = d / "ca.key", d / "ca.pem"
    leaf_key, leaf_csr, leaf_crt, ext = d / "leaf.key", d / "leaf.csr", d / "leaf.pem", d / "leaf.ext"
    subprocess.run(
        [openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
         "-subj", "/CN=Amadeus-Local-Preview-CA",
         "-addext", "basicConstraints=critical,CA:TRUE",
         "-addext", "keyUsage=critical,keyCertSign,cRLSign",
         "-addext", "subjectKeyIdentifier=hash", "-keyout", str(ca_key), "-out", str(ca_crt)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20,
    )
    subprocess.run(
        [openssl, "req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=127.0.0.1",
         "-keyout", str(leaf_key), "-out", str(leaf_csr)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20,
    )
    ext.write_text("subjectAltName=IP:127.0.0.1\nbasicConstraints=critical,CA:FALSE\n"
                   "keyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n"
                   "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n", encoding="utf-8")
    subprocess.run(
        [openssl, "x509", "-req", "-in", str(leaf_csr), "-CA", str(ca_crt), "-CAkey", str(ca_key),
         "-CAcreateserial", "-out", str(leaf_crt), "-days", "2", "-extfile", str(ext)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20,
    )
    return ca_crt, leaf_crt, leaf_key


def _make_synthetic_text_transport(model, *, harness_delays=False):
    def transport(host, path, body, token, guard):
        req = json.loads(body.decode("utf-8"))
        msgs = req.get("messages", [])
        system_txt = msgs[0]["content"] if msgs else ""
        user_txt = msgs[-1]["content"] if msgs else ""
        visual = isinstance(user_txt, list) and any(isinstance(x,dict) and x.get("type")=="image_url" for x in user_txt)
        if isinstance(user_txt,list):
            user_txt = "".join(x.get("text", "") for x in user_txt if isinstance(x,dict) and x.get("type")=="text" and isinstance(x.get("text"),str))
        if not isinstance(user_txt,str):
            user_txt = ""
        history = msgs[1:-1]
        is_private = "私密会话模式" in system_txt
        hist_turns = len(history) // 2
        has_agenda = "当前有效日程（共" in system_txt

        if visual:
            ja, zh, face = "テスト画像を一枚受け取ったわ。", "已收到一张合成图片。", "surprise"
        elif harness_delays and user_txt.startswith("合成连续语音126"):
            ja, zh, face = "一つ目よ。二つ目よ。三つ目よ。", "这是第一段。这是第二段。这是第三段。", "smile"
        elif harness_delays and user_txt == "合成中断测试":
            import time
            time.sleep(1.2)
            ja, zh, face = "遅れて届いたテストよ。", "合成迟到测试已完成。", "surprise"
        elif is_private:
            if hist_turns > 0:
                ja = "秘密の会話は覚えているわ。記録には一切残していないからね。"
                zh = "我记得这段私密对话。不过放心，数据库里一点记录都没留。"
                face = "shy"
            else:
                ja = "ここは二人だけの秘密の回線よ。安心してお話しなさい。"
                zh = "这里是不会落盘的私密通道。放心说吧。"
                face = "smile"
        elif any(k in user_txt for k in ("记得", "刚才", "日程", "实验", "安排")):
            notes = []
            if hist_turns > 0:
                prev_user = history[-2]["content"] if len(history) >= 2 else ""
                notes.append(f"刚才你提到“{prev_user[:16]}”")
            if has_agenda:
                notes.append("当前日程簿里有有效安排")
            summary = "，".join(notes) if notes else "目前记忆里还没有相关条目"
            ja = "ちゃんと確認できたわ。今の発言と予定を照合したのよ。"
            zh = f"我都核对过了。{summary}。"
            face = "surprise" if has_agenda else "smile"
        elif any(k in user_txt for k in ("厉害", "喜欢", "可爱", "害羞")):
            ja = "べ、別に嬉しくなんかないわよ。ちゃんと理論的に考えてるだけ。"
            zh = "我、我才没有开心呢。只是在用科学态度认真回应你而已。"
            face = "shy"
        else:
            ja = "なるほど、受け取ったわ。次はもう少し詳しく検証しましょう。"
            zh = "嗯，我收到了。接下来我们继续把细节核对清楚吧。"
            face = "smile"

        return json.dumps({
            "model": model,
            "choices": [{
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "content": json.dumps({"ja": ja, "zh": zh, "face": face, "motion": "smile1" if face == "smile" else face}, ensure_ascii=False),
                },
            }],
        }, ensure_ascii=False).encode("utf-8")

    return transport


def _make_synthetic_sse_transport():
    import base64
    def transport(req, cancel_event):
        wav = web_voice.MockVoiceBackend(delay=0.03).synthesize("テストです。", cancel_event)
        pcm = wav[44:]
        b64 = base64.b64encode(pcm).decode("ascii")
        usage = {"input_tokens": 12, "output_tokens": 24, "total_tokens": 36, "characters": 6}
        frames = [
            {"request_id": "preview-31", "output": {"type": "sentence-begin", "finish_reason": "null", "sentence": {"index": 0}, "audio": {"data": ""}}},
            {"request_id": "preview-31", "output": {"type": "sentence-synthesis", "finish_reason": "null", "sentence": {"index": 0}, "audio": {"data": b64}}},
            {"request_id": "preview-31", "output": {"type": "sentence-end", "finish_reason": "null", "sentence": {"index": 0}, "audio": {"data": ""}}, "usage": usage},
            {"request_id": "preview-31", "output": {"finish_reason": "stop"}, "usage": usage},
        ]
        raw = b"".join(b"event:result\ndata:" + json.dumps(m).encode("utf-8") + b"\n\n" for m in frames)
        return 200, "text/event-stream", raw
    return transport


@contextmanager
def open_preview(state_dir, password, cert_path, key_path, *, port=0, stack="legacy-2026",
                 context_mode="memory", persona="kurisu-v5", avatar_pack=None, with_local_pc=False,
                 synthetic_asr=True, replica_link=None, proactive_now_fn=None):
    from .web_preview_guard import guard_preview_directory
    with guard_preview_directory(state_dir) as state:
        with _open_preview_owned(state, password, cert_path, key_path, port=port, stack=stack,
                                 context_mode=context_mode, persona=persona, avatar_pack=avatar_pack,
                                 with_local_pc=with_local_pc, synthetic_asr=synthetic_asr,
                                 replica_link=replica_link, proactive_now_fn=proactive_now_fn) as opened:
            yield opened


@contextmanager
def _open_preview_owned(state, password, cert_path, key_path, *, port, stack, context_mode, persona,
                        avatar_pack, with_local_pc, synthetic_asr, replica_link, proactive_now_fn):
    p = live.LivePolicy(
        mode="soft-text-tts",
        workspace="llm-preview00",
        ip="47.94.20.201",
        cap_fen=500,
        valid_until=date(2099, 12, 31),
        stack=stack,
        context_mode=context_mode,
        persona=persona,
    )
    meta_store = live_ctx.TurnMetaStore()
    avatar = Path(avatar_pack) if avatar_pack else _DEFAULT_AVATAR
    settings_store = providers.LiveSettingsStore(state / "live_settings.json")
    bridge_hub = pc_bridge.PCBridgeHub()

    class _SyntheticLocalPC:
        def catalog(self):
            return {
                "online": True,
                "node_name": "Synthetic-PC",
                "llm_models": ["gemma4:12b-it-q4_K_M", "qwen3.5:4b"],
                "tts_voices": ["F1", "F2", "kurisu"],
                "asr_models": ["sensevoice-int8"],
            }

        def run_llm(self, model, messages, cancel_event):
            return "ローカルテストよ。｜是电脑本地模型测试。", "smile"

        def run_tts(self, voice, ja, cancel_event):
            return web_voice.MockVoiceBackend(delay=0.03).synthesize(ja, cancel_event)

        def run_asr(self, pcm_bytes, language, cancel_event):
            return "你好，这是本地语音识别测试"

    local_exec = pc_bridge.LocalPCExecutor() if with_local_pc else (_SyntheticLocalPC() if synthetic_asr else None)

    def _synthetic_custom_transport(url, method, headers, body, guard):
        if url.endswith("/chat/completions"):
            req = json.loads(body.decode("utf-8"))
            content = req["messages"][-1]["content"]
            visual = isinstance(content,list) and any(isinstance(x,dict) and x.get("type")=="image_url" for x in content)
            reply = {"ja":"テスト画像を一枚受け取ったわ。","zh":"已收到一张合成图片。","face":"surprise"} if visual else {"ja":"カスタム接続できたわ。","zh":"自定义模型连接成功。","face":"smile"}
            payload = json.dumps({"choices": [{"message": {"content": json.dumps(reply, ensure_ascii=False)}}]}, ensure_ascii=False).encode("utf-8")
            return 200, "application/json", payload
        if url.endswith("/audio/transcriptions"):
            return 200, "application/json", json.dumps({"text": "自定义云端语音识别成功"}, ensure_ascii=False).encode("utf-8")
        wav = web_voice.MockVoiceBackend(delay=0.03).synthesize("テスト。", None)
        return 200, "audio/wav", wav

    with ExitStack() as es:
        pair = gate._Pair(state / gate.FILES[0], "cloud")
        es.callback(pair.stop)

        def _ctx_for_prompt(prompt):
            return live_ctx.build_live_context(
                pair, prompt, persona_version=p.persona, enabled=(p.context_mode == "memory"),
            )

        text = live._LiveText(
            p, _SYNTH_KEY,
            transport=_make_synthetic_text_transport(p.text_model, harness_delays=proactive_now_fn is not None),
            context_provider=_ctx_for_prompt,
            meta_store=meta_store,
        )
        text._settings_store = settings_store
        text._pc_bridge = bridge_hub
        text._local_pc_executor = local_exec
        text._custom_transport = None if with_local_pc else _synthetic_custom_transport
        if p.stack == "successor-2027":
            base_speech = live._LiveSuccessorSpeech(p, _SYNTH_KEY, transport=_make_synthetic_sse_transport())
        else:
            base_speech = live._LiveSpeech(p, _SYNTH_KEY, transport=lambda ja, ev: web_voice.MockVoiceBackend(delay=0.03).synthesize(ja, ev))
        speech = live._DynamicLiveSpeech(
            base_speech, settings_store,
            pc_bridge_hub=bridge_hub, local_exec=local_exec,
            custom_transport=None if with_local_pc else _synthetic_custom_transport,
        )
        budget = live._UnlimitedBudget()
        server = es.enter_context(
            unified.make_browser(
                pair, password, cert_path, key_path, port,
                text_api=text, budget=budget, local_memory=False,
            )
        )
        # Drain in-flight browser handlers before releasing the owning state lock.
        server.daemon_threads = False
        server.provider_enabled = True
        server.cookie_name = "__Host-amadeus_daily85_" + str(server.server_port)
        server.RequestHandlerClass = gate._Handler
        es.enter_context(current.mount(server, budget, speech_backend=None))
        server.current76.speech = speech
        server.live_policy = p
        server.live_text = text
        server.frozen_input_jobs = text.input_jobs
        server.live_meta = meta_store
        server.live_private = live_ctx.PrivateTurnManager(server.current76.slot)
        server.live_proactive = live.proactive.LiveProactive(pair, state, now_fn=proactive_now_fn)
        vision_frames = live._VisionFrameStore()
        text._vision_frames = vision_frames
        server.live_settings = settings_store
        server.pc_bridge = bridge_hub
        server.pc_bridge_token = ""
        server.local_pc_executor = local_exec
        server.custom_transport = None if with_local_pc else _synthetic_custom_transport
        server.vision_frames = vision_frames
        server.mic_slot = Lock()
        prev_actions = server.service_actions

        def _tick():
            prev_actions()
            with server.gate:
                alive = {s.id for s in server.sessions.values()}
            server.live_private.sweep(alive)
            server.live_proactive.sweep(alive)
            server.vision_frames.sweep(alive)

        server.service_actions = _tick
        server.RequestHandlerClass = live._label_handler(server.RequestHandlerClass, avatar_pack=avatar)
        live._attach_session_persistence(server, state)
        if replica_link is not None:
            from .web_live_replication import mount_cloud
            if type(replica_link) is not dict or set(replica_link) != {"port", "tls"}:
                raise ValueError("invalid_replica_link")
            es.enter_context(mount_cloud(server.replica, **replica_link,
                                         browser_cert=cert_path, browser_key=key_path))
        yield server, live._avatar_pack_available(avatar)


def _resolve_preview_password(args, *, secret_fn=getpass.getpass, env=None):
    env = os.environ if env is None else env
    password = env.get("AMADEUS_PREVIEW_PASSWORD", "")
    if not password and args.interactive:
        print("Amadeus 本地离线全屏预览（合成数据，不调用任何付费 API，仅监听 127.0.0.1）", flush=True)
        password = secret_fn("请输入至少 16 位临时登录口令（输入不回显，输入后回车）: ")
    if len(password) < 16:
        raise SystemExit("请设置至少 16 位的进程环境变量 AMADEUS_PREVIEW_PASSWORD。")
    return password


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--harness", action="store_true", help="JSON stdio harness mode for isolated Edge smoke tests")
    parser.add_argument("--proactive-fixture", action="store_true", help="Use a deterministic daytime clock in harness only")
    parser.add_argument("--db-dir", help="Isolated state directory for interactive mode")
    parser.add_argument("--port", type=int, default=8779)
    parser.add_argument("--stack", choices=tuple(live.STACKS), default="legacy-2026")
    parser.add_argument("--context-mode", choices=live.CONTEXT_MODES, default="memory")
    parser.add_argument("--persona", default=live_ctx.DEFAULT_PERSONA)
    parser.add_argument("--with-local-pc", action="store_true", help="直接接入本机 Ollama / Supertonic / LocalKurisu / SenseVoice")
    parser.add_argument("--interactive", action="store_true", help="缺少环境变量口令时交互式隐藏输入临时登录口令")
    args = parser.parse_args(argv)

    if args.proactive_fixture and not args.harness:
        parser.error("--proactive-fixture requires --harness")
    if args.harness:
        password = sys.stdin.readline().rstrip("\r\n")
        if len(password) < 16:
            raise SystemExit("harness_password_too_short")
        fixture_now = datetime.now(timezone(timedelta(hours=8)))
        if fixture_now.hour >= 21:
            fixture_now = (fixture_now + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
        elif fixture_now.hour < 8:
            fixture_now = fixture_now.replace(hour=8, minute=0, second=0, microsecond=0)
        with tempfile.TemporaryDirectory(prefix="amadeus-live-preview-") as tmp:
            root = Path(tmp)
            ca_crt, leaf_crt, leaf_key = _make_ca_and_leaf(root)
            with open_preview(
                root / "state", password, leaf_crt, leaf_key,
                port=0, stack=args.stack, context_mode=args.context_mode, persona=args.persona,
                proactive_now_fn=(lambda: fixture_now) if args.proactive_fixture else None,
            ) as (server, avatar_hosted):
                t = Thread(target=server.serve_forever, daemon=True, name="amadeus-live-preview")
                t.start()
                try:
                    info = {
                        "origin": server.origin,
                        "caPem": ca_crt.read_text("utf-8"),
                        "leafPem": leaf_crt.read_text("utf-8"),
                        "synthetic": True,
                        "avatarHosted": avatar_hosted,
                        "stack": args.stack,
                        "contextMode": args.context_mode,
                        "persona": args.persona,
                        "proactiveFixtureDate": fixture_now.date().isoformat() if args.proactive_fixture else None,
                    }
                    print(json.dumps(info), flush=True)
                    while True:
                        line = sys.stdin.readline()
                        if not line or line.strip() == "STOP":
                            break
                finally:
                    server.shutdown()
                    t.join(timeout=5)
        return 0

    password = _resolve_preview_password(args)
    db_dir = Path(args.db_dir) if args.db_dir else Path(tempfile.gettempdir()) / "Amadeus-Live-Preview-v122"
    with tempfile.TemporaryDirectory(prefix="amadeus-live-cert-") as cert_tmp:
        _, leaf_crt, leaf_key = _make_ca_and_leaf(cert_tmp)
        with open_preview(
            db_dir, password, leaf_crt, leaf_key,
            port=args.port, stack=args.stack, context_mode=args.context_mode, persona=args.persona,
            with_local_pc=args.with_local_pc, synthetic_asr=not args.with_local_pc,
        ) as (server, avatar_hosted):
            print(f"Amadeus 本地离线全屏预览（合成数据，仅回环）：{server.origin}/", flush=True)
            print(f"模型栈：{args.stack} | 上下文：{args.context_mode} | 人格：{args.persona} | 角色包托管：{avatar_hosted}", flush=True)
            print("注意：本地自签测试证书仅限本机预览，按 Ctrl+C 停止。", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
