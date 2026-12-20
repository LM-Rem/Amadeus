"""Run the .101 offline mouse/keyboard conversation probes, never a real audio test."""
import subprocess
import sys

import check_conversation as core
from release_pins import PINS, VERSION

VOICE_GUARD = """
import sys
DENIED_MODULES = frozenset(("sounddevice", "soundfile", "pyaudio", "winsound", "supertonic", "onnxruntime", "torch", "sherpa_onnx"))
if DENIED_MODULES.intersection(sys.modules):
    raise RuntimeError("Requested device-free probe already has an audio or inference module loaded")
def no_audio_or_inference(event, args):
    if event == "import" and args[0].partition(".")[0] in DENIED_MODULES:
        raise RuntimeError("Audio or model runtime import in a device-free probe")
sys.addaudithook(no_audio_or_inference)
"""


def main():
    core.VERSION = VERSION
    core.BUNDLE = f"Amadeus-{VERSION}.zip"
    core.MANAGER = f"Amadeus-Manager-{VERSION}.pyz"
    core.PINS = PINS
    core.PROBES = (*core.PROBES, ("probe_hold", "Keyboard scope, repeat"))
    core.CHILD = VOICE_GUARD + core.CHILD
    result = core.run()
    print("通过：鼠标和键盘按住插话、提前松开不补录、合成转写仅作草稿。")
    return result


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as err:
        print("检查未通过：" + str(err), file=sys.stderr)
        raise SystemExit(2)
