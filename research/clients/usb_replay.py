"""Run the actual Android transport on the host JVM with a synthetic PC Session."""
from argparse import ArgumentParser
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory

from amadeus.phone import Bridge, Link
from amadeus.playback import Speaker
from amadeus.providers import Mock
from amadeus.session import Session


def replay(jdk, audio):
    source = Path("clients/android/link/org/amadeus/preview")
    with TemporaryDirectory() as tmp:
        run([jdk/"javac.exe", "-encoding", "UTF-8", "--release", "17", "-d", tmp,
             source/"UsbClient.java", source/"LeaseWatch.java", Path(__file__).with_name("UsbReplay.java")],
            check=True)
        session = Session(Path(tmp)/"s.sqlite", Mock(0))
        speaker = Speaker(lambda *_: None)
        link = Link(session, speaker)
        session.link = link
        bridge = Bridge(link, 0)
        try:
            session.request("send", "明天有面试")
            while session.events.get(timeout=5)[0] != "ready":
                pass
            while session.events.get(timeout=5)[0] != "ready":
                pass
            run([jdk/"java.exe", "-cp", tmp, "UsbReplay", str(bridge.server_address[1]),
                 *(["audio"] if audio else [])], check=True, timeout=90, input=(link.code+"\n").encode())
        finally:
            bridge.close()
            session.request("exit")
            session.worker.join(5)
            speaker.close()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--jdk", type=Path, default=Path(r"D:\Code\Android Studio\jbr\bin"))
    parser.add_argument("--audio", action="store_true")
    args = parser.parse_args()
    replay(args.jdk, args.audio)
