"""Compare JNI samples and desktop ABI on Windows. Requires local MinGW and JAVA_HOME."""
import os
from pathlib import Path
import struct
import subprocess

from amadeus.motion import Affect, Controller, Pose, SPEAK
from tools.build_motion import build


def run():
    root = Path(__file__).resolve().parents[2]
    src = root / "native/performance"
    java = Path(os.environ["JAVA_HOME"])
    module = root / "clients/android/motion/src/main/java/org/amadeus/motion"
    dest = root / "build/replay"
    dest.mkdir(exist_ok=True,parents=True)
    build()
    subprocess.run(["g++","-std=c++17","-O2","-Wall","-Wextra","-Werror","-shared",
                    "-static-libstdc++","-static-libgcc", "-I",java/"include","-I",java/"include/win32",
                    src/"motion.cpp",src/"motion_jni.cpp","-o",dest/"amadeus_motion_jni.dll"],check=True)
    subprocess.run([java/"bin/javac.exe", "--release","8","-d",dest,
                    module/"NativeMotion.java",module/"PlaybackGate.java",
                    root/"research/clients/MotionReplay.java"],check=True)
    data = subprocess.check_output([java/"bin/java.exe","--enable-native-access=ALL-UNNAMED",
                                    f"-Djava.library.path={dest}","-cp",dest,"MotionReplay"])
    if len(data) != 40000:
        raise AssertionError(len(data))
    controller = Controller()
    curve = controller.envelope([(i//160%7)*.0625 for i in range(16000)],16000)
    mood = Affect(-.25,.5,.125,.75,.125)
    errors = []
    for t, values in enumerate(struct.iter_unpack(">10f",data)):
        frame = controller.pose(t,SPEAK,mood,curve,t,17)
        errors.extend(abs(getattr(frame,field)-value) for (field,_), value in zip(Pose._fields_,values))
    if max(errors) > 1e-6:
        raise AssertionError(max(errors))
    print("JNI parity",len(errors),"values, max error",max(errors), "handoff and cancel OK")


if __name__ == "__main__":
    run()
