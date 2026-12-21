"""Windows source flow. --no-device simulates playback; --fixture-pairs also replaces Gemma."""
from argparse import ArgumentParser
from collections import Counter
from contextlib import ExitStack
from contextlib import closing, contextmanager, nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
import tkinter as tk
from unittest.mock import patch

from amadeus import desktop
from amadeus.avatar import command
from amadeus.local import GEMMA
from amadeus.persona import pair
from research.clients.desktop_lifecycle import CaptionWitness, Lifecycle, announce

ROOT = Path(__file__).resolve().parents[2]
FIRST = "雨が止んだあとに、水たまりが残るのはどうして？一文だけで。"
SECOND = "请用日语两句解释为什么会有彩虹，分别说说光的变化和彩虹出现的条件。"


@contextmanager
def fixture_replies(cycles=1,exercise_503=False):
    """No model: three ordinary synthetic pairs per cycle, same loopback NDJSON wire protocol."""
    script = iter((
        ("低いところには水がたまるの。", "低洼的地方会积水。"),
        ("太陽の光が水滴に当たるからよ。雨が止んで太陽が出ると虹が見えるの。", "阳光照在水滴上，雨停后出了太阳就可能看见彩虹。"),
        ("葉っぱは緑色よ。", "叶子是绿色的。"),
    ) * cycles)
    count = []
    failed = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_args):
            pass
        def do_POST(self):
            size = int(self.headers.get("Content-Length",0))
            if self.path != "/api/chat" or not 0<size<=1048576:
                return self.send_error(400)
            data=json.loads(self.rfile.read(size))
            if data["model"]!=GEMMA or not data.get("format"):
                return self.send_error(400)
            if exercise_503 and len(count)==3 and not failed:
                failed.append(True)
                return self.send_error(503)
            try:
                ja,zh=next(script)
            except StopIteration:
                return self.send_error(400)
            count.append(True)
            content=json.dumps({"ja":ja,"zh":zh},ensure_ascii=False)
            body=(json.dumps({"message":{"content":content},"done":True,"done_reason":"stop"},
                             ensure_ascii=False)+"\n").encode()
            self.send_response(200)
            self.send_header("Content-Type","application/x-ndjson")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    thread=Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        yield SimpleNamespace(port=server.server_port,start_for=lambda model:model==GEMMA,
                              close=lambda:None),count
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)


class ManualRecoveryObserved(RuntimeError):
    """Recovered by a local UI action; this did not pass uninterrupted."""


class GateStopped(RuntimeError):
    """An operator asked a device-free validation run to cleanly close."""


def run(no_device=False,fixture=False,cycles=1,*,observe=False,recover=False,
        existing=False,exercise_503=False,synthetic_voice=None,checkpoint=None,stop_requested=None,logic_only=False):
    if not 1 <= cycles <= 2000 or (cycles > 1 and not no_device):
        raise ValueError("repeat cycles require --no-device and 1..2000 cycles")
    if logic_only and not (fixture and no_device and synthetic_voice is not None):
        raise ValueError("logic-only requires isolated model, PCM and output fixtures")
    if synthetic_voice is not None and not (fixture and no_device):
        raise ValueError("synthetic voice requires isolated model and output fixtures")
    if (checkpoint is not None or stop_requested is not None) and not no_device:
        raise ValueError("resource sampling requires isolated output")
    if fixture and not no_device:
        raise ValueError("fixture requires --no-device")
    if (observe and not no_device or recover and not observe or existing and fixture
            or exercise_503 and not (fixture and recover and cycles >= 2)):
        raise ValueError("trace/recovery options require the explicitly isolated combinations")
    if existing:
        from amadeus.ollama_service import PORT,target_registered
        if not target_registered(GEMMA,PORT):
            raise RuntimeError("exact Gemma tag not available on the existing fixed endpoint; no service started")
    witness = Lifecycle() if observe else None
    recovery_count = 0
    args = re.search(r"-m amadeus.desktop ([^\r\n]+)",
                     (ROOT / "Amadeus-Live2D.cmd").read_text("ascii"))[1].split()
    with TemporaryDirectory(prefix="amadeus-live2d-e2e-") as tmp:
        original, errors = desktop.Window, []

        owned_threads = []
        model_calls = []
        events=[]
        def record(stage,**_fields):
            events.append((stage,monotonic()))

        def window(root, session, style, **options):
            root.attributes("-alpha",0.0)  # mapped for caption controls but invisible
            ui = original(root, session, style, **options)
            receipts, frames = Queue(), Queue()
            process = None
            original_handle=ui.handle
            caption_probe=CaptionWitness(root)
            window_errors=[]
            private_replies=[]
            event_kinds=Counter()
            def handle(kind,value):
                event_kinds[kind]+=1
                if kind in ("error","fatal"):
                    window_errors.append(str(value)[:220])
                line_layout=(caption_probe.layout()
                             if kind=="line" and not ui.private and not ui.stopped else None)
                if kind == "line" and ui.private and not ui.stopped:
                    private_replies.append(all(pair(value)))
                original_handle(kind,value)
                if line_layout is not None:
                    caption_probe.received_line(line_layout,ui.captions is not None and ui.captions.display.get())
                if witness and kind!="fatal":
                    witness.on_window(kind,ui.captions is not None and bool(ui.captions.display.get()))
            ui.handle=handle
            actual_notify = ui.speaker.notify
            def receipt(i, status):
                receipts.put(status)
                actual_notify(i, status)
            ui.speaker.notify = receipt

            def launch():
                nonlocal process
                a = ui.avatar
                assert a is not None
                a.profile = TemporaryDirectory(prefix="amadeus-render-e2e-", ignore_cleanup_errors=True)
                argv = command(a.browser, a.profile.name, a.host.url, headless=True)
                argv[-1:-1] = ["--remote-debugging-port=0", "--window-size=540,700"]
                a.process = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                process = subprocess.Popen(["node", str(Path(__file__).with_name("live2d_probe.mjs")),
                                            a.profile.name, a.host.url], stdout=subprocess.PIPE,
                                            text=True, encoding="utf-8")
                def receive():
                    for line in process.stdout:
                        frames.put(json.loads(line))
                reader=Thread(target=receive,name="avatar-probe-reader",daemon=True)
                owned_threads.append(reader)
                reader.start()

            def drive(predicate, seconds, why):
                until = monotonic() + seconds
                while monotonic() < until:
                    if stop_requested is not None and stop_requested():
                        raise GateStopped("operator stopped software validation")
                    root.update()
                    if window_errors:
                        raise RuntimeError(why + ": " + window_errors[-1])
                    if predicate():
                        return
                    sleep(.012)
                raise AssertionError(why)

            marks = []
            scope = Path(session.path)
            def latest():
                frame = None
                while True:
                    try:
                        frame = frames.get_nowait()
                    except Empty:
                        return frame
                    if frame["error"]:
                        raise AssertionError(frame["error"])
                    marks.append(frame["mouth"])
                    if image := frame.get("image"):
                        png = tk.PhotoImage(data=image, master=root)
                        bright = 0
                        for x in range(png.width()//5, png.width()*4//5, 12):
                            for y in range(png.height()//5, png.height()*4//5, 12):
                                r,g,b = png.get(x,y)
                                bright += r > 122 and g > 34 and b > 25
                        assert bright > 20, f"expected visible character pixels, got {bright}"
                        assert "ParamMouthOpenY" in frame["params"]
                        timing["pixels"] = bright

            def send(q):
                ui.entry.insert(0, q)
                ui.send_btn.invoke()

            def escape():
                # Invoke the actual registered Tk binding, not developer stop internals.
                binding = root.bind("<Escape>")
                assert binding
                command_name = re.search(r'\[([^\s]+)',binding)[1]
                root.tk.call(command_name, *(["0"] * len(root._subst_format)))

            def visual():
                return dict(events=dict(event_kinds),busy=ui.busy,
                            viewable=bool(root.winfo_viewable()),caption=bool(ui.captions.display.get()),
                            caption_mode=ui.captions.mode.get(),private=ui.private)

            def first_caption():
                if caption_probe.eligible_caption(ui.captions.display.get(),ordinary=not ui.private):
                    return True
                if not ui.busy:
                    state=caption_probe.snapshot()["classification"]
                    raise AssertionError("ordinary turn ended without eligible Chinese caption: "+state)
                return False

            def ordinary_line_only():
                assert root.state()=="withdrawn" and not root.winfo_viewable(), "logic-only window became visible"
                assert not ui.captions.display.get(), "withdrawn window unexpectedly stored a live caption"
                if not ui.busy:
                    assert caption_probe.lines, "ordinary turn ended without a window line"
                    return True
                return False

            def signalled_after(start):
                return any(stage=="signal" for stage,_ in events[start:])

            def ordinary(index,stage,question,proof,*,both):
                nonlocal recovery_count
                def begin(q):
                    event_kinds.clear()
                    caption_probe.begin()
                    if witness:
                        witness.begin(stage)
                    send(q)
                    proof()
                try:
                    begin(question)
                except (RuntimeError,AssertionError) as exc:
                    if witness:
                        announce("interruption",index+1,dict(**witness.snapshot(),**visual(),
                                                           failure_type=type(exc).__name__))
                    if isinstance(exc,GateStopped) or not recover or not witness or recovery_count or ui.private:
                        raise
                    witness_id = len(witness.snapshot().get("streams",()))
                    window_errors.clear()
                    if ui.busy:
                        escape()
                        drive(lambda: not ui.busy,8,"Esc did not end the failed attempt")
                    drive(ui.speaker.output_idle,8,"failed attempt still holds output")
                    before = len(witness.snapshot()["streams"])
                    # Allow the event loop to run without clicking. Never silently resubmit.
                    until = monotonic()+.25
                    drive(lambda: monotonic()>=until,.5,"idle wait did not complete")
                    assert not ui.busy and len(witness.snapshot()["streams"])==before==witness_id
                    recovered_draft = ui.entry.get()==question
                    assert not ui.entry.get() or recovered_draft
                    with closing(sqlite3.connect(scope)) as conn:
                        saved = [status for (status,) in conn.execute(
                            "SELECT status FROM turns WHERE question=?", (question,))]
                    announce("before-manual-send",index+1,dict(stage=stage,draft_restored=recovered_draft,
                             rows=saved,automatic_resend=False))
                    recovery_count += 1
                    recovered = question+" （手动复核）"
                    ui.entry.delete(0,"end")
                    both.add(question)
                    begin(recovered)
                    announce("after-manual-send",index+1,dict(**witness.snapshot(),**visual()))
                    return recovered
                if witness:
                    announce("ordinary-observed",index+1,dict(**witness.snapshot(),**visual()))
                return question

            timing = {}
            def execute():
                try:
                    assert scope.is_relative_to(Path(tmp))
                    assert session.provider.model == GEMMA and style == "F1" and ui.voiced.get()
                    assert ui.captions is not None and ui.avatar_output is not None
                    if no_device:
                        assert ui.avatar_output.driver is paced
                    drive(lambda: not ui.busy, 12, "client busy at start")
                    if logic_only:
                        assert root.state()=="withdrawn" and ui.avatar is None and not root.winfo_viewable()
                    else:
                        drive(lambda: latest() and "pixels" in timing, 25, "avatar not rendered")
                    began = monotonic()
                    first_answers, completed, public_questions, private_questions = {}, [], set(), set()
                    worker = ui.speaker.worker
                    owned_threads.extend((worker,session.worker))
                    if not logic_only:
                        owned_threads.append(ui.avatar.host.worker)
                    for index in range(cycles):
                        previous_recoveries = recovery_count
                        if index:
                            # Return via the actual button. Re-enable F1 explicitly: privacy never auto-resumes it.
                            ui.privacy.invoke()
                            drive(lambda: not ui.private and not ui.busy, 8, "cannot return to ordinary mode")
                            assert not ui.voiced.get() and ui.library["state"] == "normal"
                            ui.voice.invoke()
                            assert ui.voiced.get()
                        def tagged(q):
                            return q if not index else f"{q} （样例 {index + 1}）"
                        first,second=tagged(FIRST),tagged(SECOND)
                        assert receipts.empty(), "previous cycle left an audio receipt"
                        latest()
                        marks.clear()
                        events.clear()
                        t = monotonic()
                        proof=(ordinary_line_only if logic_only else first_caption)
                        first=ordinary(index,"first-window-line" if logic_only else "caption",first,
                            lambda:drive(proof,130,"no eligible first response"),both=public_questions)
                        assert ui.captions.mode.get()=="zh"
                        drive(lambda: not ui.busy, 130, "local Gemma no reply")
                        timing["first_reply_s"] = round(monotonic()-t, 2)
                        if logic_only:
                            drive(lambda:signalled_after(0),30,"no paced PCM after ordinary line")
                            timing["first_simulated_pcm_s"] = round(monotonic()-t,2)
                        else:
                            start = len(marks)
                            drive(lambda: (latest() is not None and max(marks[start:],default=0)>.11),
                                  30, "no mouth movement from actual local audio")
                            timing["first_mouth_s"] = round(monotonic()-t, 2)
                        drive(lambda: not receipts.empty(), 20, "no device completion")
                        assert receipts.get_nowait() == "drained", "F1 playback failed"
                        def closed():
                            if logic_only:
                                return ui.speaker.output_idle()
                            x = latest()
                            return x is not None and x["mouth"] < .03
                        drive(closed, 3, "prior output did not become quiet")
                        start, audio_start = len(marks), len(events)
                        def second_signal():
                            if logic_only:
                                assert root.state()=="withdrawn" and not root.winfo_viewable()
                                return signalled_after(audio_start)
                            return latest() is not None and max(marks[start:],default=0)>.11
                        second=ordinary(index,"play-before-Esc",second,lambda:drive(
                            second_signal,130,"second local reply did not reach audio"),both=public_questions)
                        t = monotonic()
                        ticket=ui.ticket
                        assert not ticket.is_set()
                        escape()
                        assert ticket.is_set() and not ui.captions.display.get()
                        drive(closed,2.0,"Esc did not clear output")
                        drive(ui.speaker.output_idle,8,"old F1 output did not stop")
                        handle="esc_output_idle_ms" if logic_only else "esc_closed_ms"
                        timing[handle] = round((monotonic()-t)*1000)
                        drive(lambda: not ui.busy, 4, "window still busy after Esc")
                        assert not ui.speaker.submit(ticket,99,"読まない試験文。")
                        while not receipts.empty():
                            receipts.get_nowait()
                        third=tagged("请用一句很短的话说嫩叶是什么颜色，日语与中文字幕。")
                        def follow_through():
                            drive(ordinary_line_only if logic_only else lambda:not ui.busy,
                                  130,"next local Gemma answer missing")
                            drive(lambda:not receipts.empty(),45,"no next F1 receipt")
                        third=ordinary(index,"new-turn",third,follow_through,both=public_questions)
                        assert ui.ticket is not ticket
                        drive(lambda:not receipts.empty(),45,"no next F1 receipt")
                        assert receipts.get_nowait()=="drained"
                        drive(ui.speaker.output_idle,25,"new turn did not drain")
                        ui.privacy.invoke()
                        drive(lambda: not ui.busy and ui.private, 4, "cannot enter private mode")
                        assert not ui.voiced.get() and ui.library["state"] == "disabled"
                        before=len(events)
                        n_private=len(private_replies)
                        if fixture:
                            assert len(fixture_calls)==3*(index+1), "exactly three ordinary model requests"
                        prior_model_calls = len(model_calls)
                        private_q=tagged("合成私密小题：海水是什么颜色？用很短的一句回答。")
                        if witness:
                            witness.begin("private")
                        send(private_q)
                        drive(lambda:not ui.busy,130,"no private local answer")
                        assert not ui.captions.display.get() and ui.speaker.output_idle()
                        assert len(model_calls)==prior_model_calls, "private turn contacted ordinary model"
                        if witness:
                            assert not witness.snapshot()["streams"], "private request reached HTTP probe"
                        assert len(events)==before and private_replies[n_private:]==[True]
                        if fixture:
                            assert len(fixture_calls)==3*(index+1), "private mock must not contact the local model"
                        with closing(sqlite3.connect(scope)) as conn:
                            assert not conn.execute("SELECT 1 FROM turns WHERE question=?", (private_q,)).fetchone()
                            assert conn.execute("SELECT 1 FROM turns WHERE question=? AND status='done'",(third,)).fetchone()
                            reply = conn.execute("SELECT answer FROM turns WHERE question=? AND status='done'",
                                                 (first,)).fetchone()
                            assert reply and all(pair(reply[0]))
                        if no_device:
                            assert sum(x=="signal" for x,_ in events)>2
                            mode="synthetic PCM" if synthetic_voice is not None else "real F1 PCM"
                            timing.update(output=f"simulated-device; {mode}",rendered=not logic_only,
                                          fresh_turn_drained=True,private_silent=True)
                            if logic_only:
                                timing.update(caption_scope="not evaluated: withdrawn",eligible_caption_checks=0)
                            else:
                                timing["valid_caption"]=True
                        first_answers[first] = reply[0]
                        completed.extend((first,third))
                        public_questions.update((first,second,third))
                        private_questions.add(private_q)
                        with closing(sqlite3.connect(scope)) as conn:
                            rows = conn.execute("SELECT question,answer,status FROM turns").fetchall()
                        visible = {q for q,_,_ in rows}
                        done = {q:a for q,a,status in rows if status=="done"}
                        assert not (visible & private_questions) and visible <= public_questions
                        assert len(visible)==len(rows) and all(q in done for q in completed)
                        assert all(done[q] == answer for q,answer in first_answers.items())
                        with ui.speaker.condition:
                            assert ui.speaker.worker is worker and worker.is_alive()
                            assert not ui.speaker.pending and not ui.speaker.output_active
                        if checkpoint is not None:
                            checkpoint(index+1,root,ui,receipts.qsize(),frames.qsize())
                        if cycles > 1:
                            result = "recovered" if recovery_count != previous_recoveries else "passed"
                            print(f"cycle {index+1}/{cycles} {result}; {len(rows)} ordinary rows; "
                                  f"{monotonic()-began:.1f}s elapsed",flush=True)
                    timing.update(cycles=cycles,completed_public_required=len(completed),private_turns=len(private_questions),
                                  ordinary_rows=len(rows),elapsed_s=round(monotonic()-began,2))
                    if no_device and not fixture:
                        assert len(model_calls)>=3*cycles, "ordinary turns did not reach actual local inference"
                        timing["ordinary_stream_calls"] = len(model_calls)
                    if cycles > 1:
                        timing["first_and_esc_timing_scope"] = "last cycle only; not acoustic"
                    timing["provider"] = "synthetic loopback; no Gemma inference" if fixture else "real local Gemma"
                    if witness:
                        timing["manual_recoveries"] = recovery_count
                    headline="Windows synthetic dialog logic " if logic_only else "Windows source flow "
                    print(headline+("RECOVERED (not uninterrupted):" if recovery_count else "PASS:"),
                          json.dumps(timing),flush=True)
                except BaseException as exc:
                    if scope.is_relative_to(Path(tmp)) and scope.is_file():
                        with closing(sqlite3.connect(scope)) as conn:
                            statuses=dict(conn.execute("SELECT status,count(*) FROM turns GROUP BY status"))
                        # Diagnostics are counts/flags for this run only. Never emit user text.
                        print("Desktop gate diagnostic:",json.dumps(dict(cycle=locals().get("index",-1)+1,
                              busy=ui.busy,private=ui.private,voiced=bool(ui.voiced.get()),
                              viewable=bool(root.winfo_viewable()),caption_mode=ui.captions.mode.get(),
                              attempted_streams=len(model_calls),events=dict(event_kinds),rows=statuses,
                              caption_probe=caption_probe.snapshot())),
                              flush=True)
                    errors.append(exc)
                finally:
                    if process and process.poll() is None:
                        process.terminate()
                        process.wait(2)
                    if process:
                        process.stdout.close()
                    ui.close()

            avatar_probe=nullcontext() if logic_only else patch.object(ui.avatar, "show", launch)
            with avatar_probe:
                # The registered Tk callback resolves Avatar.show only when invoked.
                root.after(180, execute)
                root.mainloop()
            return ui
        # The test wrapper drives the same window while it is being created, then
        # supplies a no-op main loop to avoid re-entering a destroyed interpreter.
        def patched_window(root, session, style, **opts):
            ui = window(root, session, style, **opts)
            root.mainloop = lambda: None
            return ui
        with ExitStack() as stack:
            if existing:
                def refuse_new_service(service,model):
                    if not target_registered(model,PORT):
                        raise RuntimeError("existing Ollama disappeared; no service started")
                    return True
                stack.enter_context(patch.object(desktop.LocalOllama,"start_for",refuse_new_service))
            if witness:
                stack.enter_context(witness.install())
            if fixture:
                service,fixture_calls=stack.enter_context(fixture_replies(cycles,exercise_503))
                stack.enter_context(patch.object(desktop,"LocalOllama",lambda:service))
            if no_device and not fixture:
                original_stream=desktop.Ollama.stream_with_preview
                def traced(model,*parameters):
                    model_calls.append(True)
                    try:
                        return original_stream(model,*parameters)
                    except Exception as exc:
                        cause=exc.__cause__
                        # No prompts, replies, DB, or model-service logs in diagnostics.
                        print("Real local request failed:",type(exc).__name__,
                              "cause:",type(cause).__name__ if cause else "not specified",
                              "port:",model.port,flush=True)
                        raise
                stack.enter_context(patch.object(desktop.Ollama,"stream_with_preview",traced))
            if synthetic_voice is not None:
                stack.enter_context(patch.object(desktop,"JapaneseVoice",synthetic_voice))
            if no_device:
                from research.voice.kurisu_prefetch_probe import PacedDriver
                from amadeus.motion import Output
                paced=PacedDriver(record,expected_rate=44100)
                stack.enter_context(patch.object(desktop,"Output",lambda c,**_kw:Output(c,driver=paced)))
                stack.enter_context(patch.object(desktop,"HoldRecorder",side_effect=AssertionError("No physical input")))
            stack.enter_context(patch.dict(os.environ,{"LOCALAPPDATA":tmp}))
            stack.enter_context(patch.object(sys,"argv",["desktop",*args]))
            stack.enter_context(patch.object(desktop,"Window",patched_window))
            desktop.main()
        if errors:
            raise errors[0]
        assert owned_threads and all(not task.is_alive() for task in owned_threads), "window workers survived application close"
        suffix="" if logic_only else ", avatar host and probe-reader"
        print(f"Shutdown verified: speech and session{suffix} threads stopped.",flush=True)
        if recovery_count:
            raise ManualRecoveryObserved("manual recovery observed; uninterrupted gate did not pass")


if __name__ == "__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--no-device",action="store_true",help="simulate only output hardware")
    parser.add_argument("--fixture-pairs",action="store_true",help="replace only Gemma with three public HTTP pairs; private traffic is forbidden; requires --no-device")
    parser.add_argument("--cycles", type=int, default=1, help="repeat a full public/interrupt/private cycle in the same temporary profile and window (requires --no-device when >1)")
    parser.add_argument("--observe-lifecycle",action="store_true",help="print only counts and lifecycle facts, not content; requires --no-device")
    parser.add_argument("--manual-recovery",action="store_true",help="one explicit local click after a failed turn; recovered run exits 2")
    parser.add_argument("--existing-ollama",action="store_true",help="reuse exact tag on 127.0.0.1:11434 or refuse; cannot start a service")
    parser.add_argument("--exercise-503",action="store_true",help="inject one failure at the second synthetic cycle only")
    options=parser.parse_args()
    try:
        run(options.no_device,options.fixture_pairs,options.cycles,observe=options.observe_lifecycle,
            recover=options.manual_recovery,existing=options.existing_ollama,exercise_503=options.exercise_503)
    except ManualRecoveryObserved as exc:
        parser.exit(2,f"{exc}\n")
