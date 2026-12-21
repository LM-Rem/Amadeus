"""Real local pilot PCM with paced output-clock callbacks, no Windows audio device."""
import argparse
import json
from threading import Event, Thread
from time import perf_counter, sleep
from types import SimpleNamespace

import numpy as np

from amadeus.motion import Controller, IDLE, Output
from amadeus.pipelined_voice import PrefetchPilot, pilot_parts
from amadeus.playback import Speaker, split_utterance

SHORT = "明日また話しましょう。"
MEDIUM = "実験の結果は出ました。数値をもう一度確かめます。"
LONG = "最初の実験は終わりました。次に条件を変えます。最後に結果を比べます。"


class Stop(Exception):
    pass


class Abort(Exception):
    pass


class PacedDriver:
    CallbackAbort = Abort
    CallbackStop = Stop

    def __init__(self, note, expected_rate=24000):
        self.note = note
        self.expected_rate = expected_rate

    def OutputStream(self, callback, finished_callback, samplerate, channels, dtype,
                     blocksize, latency):
        if samplerate != self.expected_rate or channels != 1 or dtype != "float32":
            raise ValueError("Unexpected PCM rate, channel count or dtype")
        stop = Event()
        def handle():
            self.note("callback_start")
            try:
                signal = np.zeros((blocksize,1),dtype=np.float32)
                while not stop.is_set():
                    ts = perf_counter()
                    try:
                        callback(signal,blocksize,SimpleNamespace(outputBufferDacTime=ts,currentTime=ts),None)
                        ended = False
                    except Stop:
                        ended = True
                    active = np.flatnonzero(np.abs(signal[:,0]) >= .018)
                    if len(active):
                        self.note("signal", start=ts+int(active[0])/samplerate,
                                  last=ts+int(active[-1])/samplerate)
                    stop.wait(blocksize/samplerate)
                    if ended:
                        break
            except Abort:
                pass
            finally:
                self.note("callback_end")
                finished_callback()
        thread = Thread(target=handle, name="paced-audio", daemon=True)
        def abort():
            stop.set()
            thread.join()
        def close():
            if thread.ident is not None:
                abort()
        return SimpleNamespace(start=thread.start, abort=abort, close=close)


def bench(enabled):
    trace = []
    def note(name, **fields):
        trace.append(dict(stage=name, t=perf_counter(), **fields))
    driver = PacedDriver(note)
    output = Output(Controller(), driver=driver)
    class Voice(PrefetchPilot):
        def generate_interruptible(self, text, stop):
            note("synth_begin")
            data = super().generate_interruptible(text,stop)
            if data is not None:
                note("pcm", duration=len(data)/24000)
            else:
                note("synth_cancel")
            return data
    done = Event()
    def notify(index, status):
        note(status)
        done.set()
    s = Speaker(notify, Voice, output, segment=True, chunk_size=40, prefetch_parts=enabled)
    try:
        for tag,text in (("cold-medium",MEDIUM),("warm-medium-1",MEDIUM),("warm-medium-2",MEDIUM),
                         ("warm-short",SHORT),("warm-long",LONG)):
            trace.clear()
            done.clear()
            origin = perf_counter()
            if not s.submit(s.cancel(),1,text) or not done.wait(65):
                raise RuntimeError("submit or drain timeout")
            rows = tuple(trace)
            def events(stage):
                return [r for r in rows if r["stage"] == stage]
            ends = events("callback_end")
            begins = events("callback_start")
            signals = events("signal")
            clips = [(next(r["start"] for r in signals if a["t"]<=r["t"]<=b["t"]),
                       max(r["last"] for r in signals if a["t"]<=r["t"]<=b["t"]))
                      for a,b in zip(begins,ends)]
            if len(events("drained")) != 1 or not clips or output.active is not None:
                raise RuntimeError("did not fully drain original logical sentence")
            following = events("synth_begin")[1:]
            summary = dict(path="prefetch" if enabled else "stock", case=tag,
                           parts=len(clips), first_pcm=events("pcm")[0]["t"]-origin,
                           first_signal=clips[0][0]-origin, drained=ends[-1]["t"]-origin,
                           max_gap=max((c[0]-prior[1] for prior,c in zip(clips,clips[1:])),default=0),
                           synth_starts=[round(r["t"]-origin,3) for r in events("synth_begin")],
                           output_intervals=[[round(a["t"]-origin,3),round(b["t"]-origin,3)]
                                             for a,b in zip(begins,ends)],
                           synth_overlap=any(a["t"] < n["t"] < b["t"] or n["t"] < a["t"] <
                               events("pcm")[i+1]["t"] for i,(n,a,b) in enumerate(zip(following,begins,ends))))
            print(json.dumps(summary),flush=True)
        if enabled:
            trace.clear()
            done.clear()
            t=s.cancel()
            assert s.submit(t,1,MEDIUM)
            deadline=perf_counter()+20
            while not any(r["stage"]=="signal" for r in trace):
                if perf_counter()>deadline: raise RuntimeError("no real signal to cancel")
                sleep(.004)
            origin=perf_counter()
            new,receipt=s.cancel_report(t)
            assert receipt==frozenset() and s.playing_index(t) is None
            assert output.frame(0,IDLE,None).mouth==0 and not s.submit(t,2,SHORT)
            assert s.submit(new,2,SHORT) and done.wait(25)
            assert sum(r["stage"]=="callback_start" for r in trace)==2
            assert sum(r["stage"]=="drained" for r in trace)==1
            end=next(r["t"] for r in trace if r["stage"]=="callback_end")
            print(json.dumps(dict(real_pcm_cancel=True,old_callback_stopped_ms=round((end-origin)*1000,1),
                                  immediately_neutral=True,new_ticket_drains=True)),flush=True)
    finally:
        s.close()


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--first",choices=["stock","prefetch"],default="stock")
    a=p.parse_args()
    assert len(split_utterance(MEDIUM,40))==1 and len(pilot_parts(MEDIUM))==2
    for enabled in (a.first=="prefetch",a.first!="prefetch"):
        bench(enabled)

