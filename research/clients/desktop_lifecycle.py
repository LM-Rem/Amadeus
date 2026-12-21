"""Count-only witnesses for the isolated desktop client gate, not runtime telemetry."""
from collections import deque
from contextlib import ExitStack, contextmanager
import http.client
import json
from threading import local
from time import monotonic
from unittest.mock import patch

from amadeus import desktop
from amadeus.local import GEMMA, _StopReadable


class Lifecycle:
    def __init__(self):
        self.thread = local()
        self.turn = None

    def begin(self, stage):
        self.turn = dict(stage=stage, started=monotonic(), streams=[])

    def on_window(self, event, caption):
        turn = self.turn
        if turn is None:
            return
        if event in ("line","error","ready"):
            turn.setdefault("window_"+event+"_ms",self.elapsed(turn))
        if caption:
            turn.setdefault("window_caption_ms",self.elapsed(turn))

    def snapshot(self):
        if self.turn is None:
            return {}
        turn = self.turn
        return dict(stage=turn["stage"],elapsed_ms=self.elapsed(turn),
                    streams=[dict(row) for row in turn["streams"]],
                    **{k:v for k,v in turn.items() if k.startswith("window_")})

    @staticmethod
    def elapsed(turn):
        return round((monotonic()-turn["started"])*1000)

    @contextmanager
    def install(self):
        original_stream = desktop.Ollama.stream_with_preview
        original_connection = http.client.HTTPConnection
        original_readline = http.client.HTTPResponse.readline
        original_readinto = _StopReadable.readinto
        probe = self

        class Connection(original_connection):
            def request(self, method, url, *args, **kw):
                row = getattr(probe.thread,"stream",None)
                if row is not None and self.host == "127.0.0.1" and method == "POST" and url == "/api/chat":
                    row["request_attempted"] = True
                    result = super().request(method,url,*args,**kw)
                    row["request_sent"] = True
                    return result
                return super().request(method,url,*args,**kw)

            def getresponse(self):
                response = super().getresponse()
                row = getattr(probe.thread,"stream",None)
                if row is not None and row.get("request_attempted"):
                    row["http_status"] = response.status
                    row["headers_ms"] = probe.elapsed(probe.thread.turn)
                return response

        def readline(response, *args, **kw):
            data = original_readline(response,*args,**kw)
            row = getattr(probe.thread,"stream",None)
            if row is not None and row.get("http_status")==200:
                if data:
                    row.setdefault("first_ndjson_ms",probe.elapsed(probe.thread.turn))
                    row["ndjson_lines"] = row.get("ndjson_lines",0)+1
                else:
                    row["read_eof"] = True
            return data

        def readinto(reader, buffer):
            try:
                return original_readinto(reader,buffer)
            except TimeoutError:
                row = getattr(probe.thread,"stream",None)
                if row is not None:
                    row["read_deadline"] = "body" if "http_status" in row else "headers"
                raise

        def stream(model,body,emit,preview,cancelled):
            turn = probe.turn
            if turn is None or model.model != GEMMA:
                return original_stream(model,body,emit,preview,cancelled)
            row = dict(stream_attempted=True)
            turn["streams"].append(row)
            probe.thread.turn,probe.thread.stream = turn,row
            def accepted(piece):
                emit(piece)
                row.setdefault("content_accepted_ms",probe.elapsed(turn))
                row["accepted_deliveries"] = row.get("accepted_deliveries",0)+1
            try:
                result = original_stream(model,body,accepted,preview,cancelled)
                row["outcome"] = "returned"
                return result
            except BaseException as exc:
                row["outcome"] = type(exc).__name__
                if exc.__cause__:
                    row["cause"] = type(exc.__cause__).__name__
                raise
            finally:
                probe.thread.turn = probe.thread.stream = None

        with ExitStack() as stack:
            stack.enter_context(patch.object(http.client,"HTTPConnection",Connection))
            stack.enter_context(patch.object(http.client.HTTPResponse,"readline",readline))
            stack.enter_context(patch.object(_StopReadable,"readinto",readinto))
            stack.enter_context(patch.object(desktop.Ollama,"stream_with_preview",stream))
            yield


class CaptionWitness:
    """Read-only Tk eligibility observations; never a claim that someone saw pixels."""
    WINDOWS = ("Map","Unmap","Visibility","FocusIn","FocusOut")

    def __init__(self, root):
        self.root = root
        self.created = monotonic()
        self.events = deque(maxlen=12)
        self.lines = deque(maxlen=8)
        self.start_ms = 0
        for name in self.WINDOWS:
            root.bind("<"+name+">", lambda event, key=name: self.window_event(key,event), add="+")

    def ms(self):
        return round((monotonic()-self.created)*1000)

    def begin(self):
        self.lines.clear()
        self.start_ms = self.ms()

    def layout(self):
        state = self.root.state()
        return dict(wm=state if state in ("normal","iconic","withdrawn","zoomed") else "unknown",
                    mapped=bool(self.root.winfo_ismapped()),viewable=bool(self.root.winfo_viewable()))

    def window_event(self, name, event):
        if event.widget is self.root:
            self.events.append(dict(event=name,ms=self.ms(),**self.layout()))

    def received_line(self, at_entry, caption_stored):
        self.lines.append(dict(ms=self.ms(),**at_entry,caption_stored=bool(caption_stored)))

    def eligible_caption(self, caption_stored, *, ordinary):
        return bool(caption_stored and ordinary and self.root.winfo_viewable())

    def snapshot(self):
        current = self.layout()
        if not self.lines:
            reason = "no_window_line"
        elif not any(row["viewable"] for row in self.lines):
            reason = "window_not_viewable_at_lines"
        elif any(row["viewable"] and row["caption_stored"] for row in self.lines):
            reason = ("eligible_caption_observed"
                      if current["viewable"] else "window_lost_viewability_after_caption")
        else:
            reason = "viewable_line_without_stored_caption"
        return dict(window=current,classification=reason,attempt_ms=self.start_ms,
                    recent_root_events=list(self.events),recent_lines=list(self.lines))


def announce(kind, cycle, evidence):
    print("Lifecycle",json.dumps({"kind":kind,"cycle":cycle,**evidence},ensure_ascii=True),flush=True)
