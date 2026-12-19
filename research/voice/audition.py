"""Five stock voice samples from one original sentence. No playback or recording."""
from pathlib import Path
import numpy as np
import soundfile as sf
from amadeus.speech import JapaneseVoice, Transcriber
from .roundtrip import normalized

LINE = "こんにちは。今日は何を調べますか。"
ROOT = Path(__file__).parent / "private"


def generate():
    ROOT.mkdir(exist_ok=True)
    voice = JapaneseVoice()
    decoder = Transcriber("ja")
    for i in range(1, 6):
        name = f"F{i}"
        voice.style = voice.engine.get_voice_style(voice_name=name)
        np.random.seed(0)
        samples = voice.generate(LINE)
        heard = decoder.decode(samples, voice.rate)
        print(name, heard, normalized(heard) == normalized(LINE))
        sf.write(str(ROOT / (name + ".wav")), samples, voice.rate, subtype="PCM_16")


if __name__ == "__main__":
    generate()
