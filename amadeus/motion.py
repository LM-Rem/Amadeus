"""Optional native pose bridge and output-clock projection. No device access on import."""
from collections import deque
from ctypes import (CDLL, POINTER, Structure, c_float, c_int, c_int64, c_uint32, byref)
from math import isfinite
from pathlib import Path
import sys
from threading import Event
from time import perf_counter

IDLE, LISTEN, THINK, SPEAK = range(4)
LIBRARY = Path(__file__).resolve().parents[1] / "build" / "amadeus_motion.dll"


class Affect(Structure):
    _fields_ = [(n,c_float) for n in ("pleasure","arousal","dominance","curiosity","embarrassment")]


class Pose(Structure):
    _fields_ = [(n,c_float) for n in ("mouth","smile","lids","brow","gaze_x","gaze_y",
                                     "head_x","head_y","torso_x","breath")]


class Controller:
    def __init__(self, path=LIBRARY):
        self.lib = CDLL(str(path))
        if self.lib.ama_motion_version() != 1:
            raise ValueError("表现控制器版本不符。")
        self.lib.ama_envelope.argtypes = [POINTER(c_float),c_int,c_int,POINTER(c_float),c_int]
        self.lib.ama_pose.argtypes = [c_uint32,c_int64,c_int64,c_int,POINTER(Affect),
                                      POINTER(c_float),c_int,POINTER(Pose)]

    def envelope(self, pcm, rate):
        if not 8000 <= rate <= 96000 or not 0 < len(pcm) <= 120*rate:
            raise ValueError("语音长度或采样率无效。")
        count = (100*len(pcm)+rate-1)//rate
        curve = (c_float*count)()
        if hasattr(pcm, "ctypes") and pcm.dtype.name == "float32" and pcm.flags.c_contiguous and pcm.ndim == 1:
            raw = pcm.ctypes.data_as(POINTER(c_float))
        else:
            raw = (c_float*len(pcm))(*pcm)
        if self.lib.ama_envelope(raw,len(pcm),rate,curve,count) != count:
            raise ValueError("合成波形无效。")
        return curve

    def pose(self, elapsed, mode=IDLE, affect=None, curve=None, media=-1, seed=23):
        out = Pose()
        if self.lib.ama_pose(seed, elapsed, media, mode, byref(affect or Affect()), curve,
                             len(curve) if curve is not None else 0, byref(out)) != 0:
            raise ValueError("姿态参数无效。")
        return out


class Clip:
    """A render prediction only. Never commit a heard receipt from these clocks."""
    def __init__(self, ticket, curve, rate):
        self.ticket, self.curve, self.rate = ticket, curve, rate
        self.stamps = deque(maxlen=256)
        self.played = -1

    def sync(self, offset, length, delay, now):
        if not self.ticket.is_set() and isfinite(delay) and 0 <= delay < 2:
            self.stamps.append((now+delay,offset,length))

    def cursor(self, now):
        if self.ticket.is_set():
            return -1
        for start, offset, length in reversed(tuple(self.stamps)):
            if now >= start:
                local = (now-start)*self.rate
                if local >= length:
                    return -1
                self.played = max(self.played,int((offset+local)*1000/self.rate))
                return self.played
        return -1


def same_default_wasapi(driver, rate):
    """Prefer the shared WASAPI default only when it matches the default endpoint.

    Names alone don't choose a device: both have to be host defaults, with exactly
    one matching WASAPI device. Never change sounddevice or OS preferences.
    """
    try:
        default = driver.query_devices(kind="output")
        hosts = driver.query_hostapis()
        if hosts[default["hostapi"]]["default_output_device"] != default["index"]:
            return None
        if hosts[default["hostapi"]]["name"] == "Windows WASAPI":
            return None
        api = next(host for host in hosts if host["name"] == "Windows WASAPI")
        names = [device for device in driver.query_devices()
                 if device["name"] == default["name"] and device["max_output_channels"] > 0]
        if sum(device["hostapi"] == default["hostapi"] for device in names) != 1:
            return None
        matches = [device for device in names if hosts[device["hostapi"]]["name"] == "Windows WASAPI"]
        if len(matches) != 1 or matches[0]["index"] != api["default_output_device"]:
            return None
        device = matches[0]["index"]
        settings = driver.WasapiSettings(auto_convert=True)
        driver.check_output_settings(device=device, channels=1, dtype="float32",
                                     samplerate=rate, extra_settings=settings)
        return device, settings
    except (StopIteration, KeyError, IndexError, TypeError, ValueError, OSError, AttributeError):
        return None
    except driver.PortAudioError:
        return None


def open_output_stream(driver, route, **options):
    if route is not None:
        device, settings = route
        try:
            return driver.OutputStream(device=device, extra_settings=settings, **options)
        except (OSError, ValueError, driver.PortAudioError):
            # No stream was opened and nothing was queued. Retain default behavior.
            pass
    return driver.OutputStream(**options)


class Output:
    def __init__(self, controller, driver=None, clock=perf_counter, *, prefer_wasapi=False):
        self.controller, self.driver, self.clock = controller, driver, clock
        self.prefer_wasapi = prefer_wasapi
        self.active = None

    def frame(self, elapsed, mode, affect):
        clip = self.active
        cursor = clip.cursor(self.clock()) if clip else -1
        if cursor < 0:
            return self.controller.pose(elapsed, mode, affect)
        return self.controller.pose(elapsed, SPEAK, affect, clip.curve, cursor)

    def __call__(self, samples, rate, ticket):
        driver = self.driver
        if driver is None:
            import sounddevice as driver
        clip = Clip(ticket, self.controller.envelope(samples, rate), rate)
        self.active = clip
        offset = 0
        ended = Event()

        def fill(out, frames, timing, status):
            nonlocal offset
            out.fill(0)
            if ticket.is_set():
                raise driver.CallbackAbort
            length = min(frames,len(samples)-offset)
            out[:length,0] = samples[offset:offset+length]
            clip.sync(offset, length, timing.outputBufferDacTime-timing.currentTime, self.clock())
            offset += length
            if offset == len(samples):
                raise driver.CallbackStop

        try:
            if ticket.is_set():
                return
            route = same_default_wasapi(driver, rate) if self.prefer_wasapi and sys.platform == "win32" else None
            stream = open_output_stream(driver, route, samplerate=rate, channels=1, dtype="float32",
                                        blocksize=rate//50, latency="low", callback=fill,
                                        finished_callback=ended.set)
            try:
                if ticket.is_set():
                    return
                stream.start()
                deadline = self.clock()+len(samples)/rate+5
                while not ended.wait(.01):
                    if ticket.is_set():
                        stream.abort()
                        return
                    if self.clock() >= deadline:
                        stream.abort()
                        raise OSError("播放设备超时")
                if offset != len(samples) and not ticket.is_set():
                    raise OSError("播放设备提前停止")
            finally:
                stream.close()
        finally:
            if self.active is clip:
                self.active = None
