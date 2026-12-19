"""Prepare a single explicitly synthetic local test utterance. No real audio sources."""
from pathlib import Path
import wave


def prepare():
    root = Path(__file__).resolve().parents[1]
    sample = root / "research/voice/private/F1.wav"
    with wave.open(str(sample), "rb") as audio:
        if (audio.getnchannels(),audio.getsampwidth(),audio.getframerate()) != (1,2,44100):
            raise ValueError("Expected mono 44.1 kHz PCM16")
        if not 0 < audio.getnframes() <= 441000:
            raise ValueError("Invalid audition duration")
        data = audio.readframes(audio.getnframes())
        if len(data) != audio.getnframes()*2:
            raise ValueError("Incomplete audition")
    dest = root / "clients/android/private/voice"
    dest.mkdir(parents=True,exist_ok=True)
    (dest / "greeting.pcm").write_bytes(data)
    print("greeting.pcm",len(data)//2,"frames")


if __name__ == "__main__":
    prepare()
