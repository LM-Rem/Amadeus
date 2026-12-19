package org.amadeus.motion;

/** JNI surface shared by the Android caller and the desktop replay harness. */
public final class NativeMotion {
    static { System.loadLibrary("amadeus_motion_jni"); }
    private NativeMotion() {}
    public static final int IDLE = 0, LISTEN = 1, THINK = 2, SPEAK = 3;
    public static final int MOUTH = 0, SMILE = 1, LIDS = 2, BROW = 3, GAZE_X = 4,
            GAZE_Y = 5, HEAD_X = 6, HEAD_Y = 7, TORSO_X = 8, BREATH = 9;

    public static native float[] envelope(float[] pcm, int rate);
    public static native boolean sample(int seed, long elapsedMs, long mediaMs, int mode,
                                        float[] affect, float[] curve, float[] pose);
}
