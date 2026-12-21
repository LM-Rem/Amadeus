"""Optional local P4 speech. Imports never initialize audio devices."""
from pathlib import Path
from datetime import date
import re
from threading import Event, Thread
from .persona import pair

ROOT = Path(__file__).resolve().parents[1] / "models"
ASR = ROOT / "sensevoice"
TTS_DIR = ROOT / "supertonic-3"
VOICES = ("F1", "F2", "F3", "F4", "F5")

_DATE = re.compile(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)(?:（([月火水木金土日])）)?")
_DAYS = ("", "ついたち", "ふつか", "みっか", "よっか", "いつか", "むいか",
         "なのか", "ようか", "ここのか", "とおか")
_MONTHS = ("", "いち", "に", "さん", "し", "ご", "ろく", "しち", "はち", "く", "じゅう", "じゅういち", "じゅうに")


def reading(text):
    def replace(match):
        when = date.fromisoformat(match[1])
        if match[2] and match[2] != "月火水木金土日"[when.weekday()]:
            raise ValueError("日期与星期不一致")
        day = when.day
        suffix = ("げつ", "か", "すい", "もく", "きん", "ど", "にち")[when.weekday()]
        special = {14:"じゅうよっか", 20:"はつか", 24:"にじゅうよっか"}
        spoken_day = _DAYS[day] if day <= 10 else special.get(day, f"{day}日")
        return (f"{when.year}年{_MONTHS[when.month]}がつ{spoken_day}"
                + (f"、{suffix}ようび" if match[2] else ""))
    return _DATE.sub(replace, text)


def spoken(line, language):
    if language == "dual":
        return pair(line)[0]
    if language == "ja":
        return line.strip()
    raise ValueError("当前固定声只朗读日文。")


class JapaneseVoice:
    def __init__(self, style="F1", *, allow_cancel=False, model_dir=None):
        if style not in VOICES:
            raise ValueError("未知固定声")
        from supertonic import TTS
        self.engine = TTS(model_dir=TTS_DIR if model_dir is None else model_dir, auto_download=False, intra_op_num_threads=4)
        self.style = self.engine.get_voice_style(voice_name=style)
        self.rate = self.engine.sample_rate
        self._run_options = None
        self.supports_fenced_preview = allow_cancel and self._enable_graph_cancel()

    def _enable_graph_cancel(self):
        # Keep the official pipeline and model weights; route its existing ONNX
        # sessions through per-call RunOptions only for the explicit experiment.
        try:
            from onnxruntime import RunOptions
            marker = RunOptions()
            marker.terminate = False
            model = self.engine.model
            graphs = tuple(getattr(model,key) for key in ("dp_ort","text_enc_ort","vector_est_ort","vocoder_ort"))
        except (AttributeError, ImportError, RuntimeError):
            return False
        for graph in graphs:
            original = graph.run
            def guarded(names, feeds, run_options=None, _run=original):
                options = self._run_options if self._run_options is not None else run_options
                return _run(names, feeds, options)
            graph.run = guarded
        self._run_options_factory = RunOptions
        return True

    def prime(self, stop):
        self.generate_interruptible("こんにちは。", stop)

    def generate_interruptible(self, text, stop):
        if stop.is_set():
            raise ValueError("朗读已停止")
        if not self.supports_fenced_preview:
            return self.generate(text)
        options, done = self._run_options_factory(), Event()
        def monitor():
            while not done.wait(.008):
                if stop.is_set():
                    options.terminate = True
                    return
        worker = Thread(target=monitor, name="f1-cancel-fence", daemon=True)
        self._run_options = options
        try:
            worker.start()
            return self.generate(text)
        finally:
            self._run_options = None
            done.set()
            if worker.ident is not None:
                worker.join()

    def generate(self, text):
        import numpy as np
        if not text.strip():
            raise ValueError("空语音")
        samples, _ = self.engine.synthesize(reading(text), voice_style=self.style, lang="ja",
                                            total_steps=5, speed=1.05)
        samples = np.asarray(samples,dtype="float32").reshape(-1)
        if not len(samples) or not np.isfinite(samples).all() or np.max(np.abs(samples))<1e-5:
            raise ValueError("无有效波形")
        return np.clip(samples,-1,1)


class Transcriber:
    def __init__(self, language="auto", *, model_dir=None):
        if language not in ("auto", "zh", "ja"):
            raise ValueError("不支持的识别语言")
        directory = ASR if model_dir is None else Path(model_dir)
        if not all((directory / name).is_file() for name in ("model.int8.onnx", "tokens.txt")):
            raise FileNotFoundError("缺少本机语音识别模型")
        import sherpa_onnx
        self.engine = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(directory/"model.int8.onnx"),tokens=str(directory/"tokens.txt"),
            num_threads=4,language=language,use_itn=True)

    def decode(self, samples, rate):
        import numpy as np
        if not 8000 <= rate <= 96000 or not 0 < len(samples) <= 60*rate:
            raise ValueError("仅接受 60 秒内、8–96 kHz 音频。")
        audio = np.asarray(samples,dtype="float32")
        if audio.ndim != 1 or not np.isfinite(audio).all():
            raise ValueError("需要单声道有限采样。")
        stream = self.engine.create_stream()
        stream.accept_waveform(rate,audio)
        self.engine.decode_stream(stream)
        return stream.result.text.strip()

    def file(self, path):
        import soundfile as sf
        with sf.SoundFile(path) as f:
            if not 8000 <= f.samplerate <= 96000 or not 0 < len(f) <= 60*f.samplerate or f.channels > 2:
                raise ValueError("仅支持一分钟内的单声道或双声道文件。")
            return self.decode(f.read(dtype="float32",always_2d=True).mean(axis=1),f.samplerate)
