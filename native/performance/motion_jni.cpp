#include "motion.h"
#include <jni.h>
#include <vector>
#include <new>

// All native buffers live for the duration of one call. No Java references are retained.
extern "C" JNIEXPORT jfloatArray JNICALL
Java_org_amadeus_motion_NativeMotion_envelope(JNIEnv *env, jclass, jfloatArray samples, jint rate) {
    if (!samples || rate < 8000 || rate > 96000) return nullptr;
    int frames = env->GetArrayLength(samples);
    if (frames < 1 || frames > rate * 120) return nullptr;
    int count = static_cast<int>((int64_t(frames)*100 + rate - 1)/rate);
    try {
        std::vector<float> curve(count);
        auto pcm = env->GetFloatArrayElements(samples, nullptr);
        if (!pcm) return nullptr;
        int result = ama_envelope(pcm, frames, rate, curve.data(), count);
        env->ReleaseFloatArrayElements(samples, pcm, JNI_ABORT);
        if (result != count) return nullptr;
        jfloatArray output = env->NewFloatArray(count);
        if (output) env->SetFloatArrayRegion(output, 0, count, curve.data());
        return output;
    } catch (const std::bad_alloc &) {
        return nullptr;
    }
}

extern "C" JNIEXPORT jboolean JNICALL
Java_org_amadeus_motion_NativeMotion_sample(JNIEnv *env, jclass, jint seed, jlong elapsed,
        jlong media, jint mode, jfloatArray affect, jfloatArray curve, jfloatArray pose) {
    if (!affect || !curve || !pose || env->GetArrayLength(affect) != 5 ||
        env->GetArrayLength(pose) != 10) return JNI_FALSE;
    int count = env->GetArrayLength(curve);
    if (count > 12000) return JNI_FALSE;
    float fields[5];
    env->GetFloatArrayRegion(affect, 0, 5, fields);
    if (env->ExceptionCheck()) return JNI_FALSE;
    AmaAffect state{fields[0],fields[1],fields[2],fields[3],fields[4]};
    // Only the two adjacent envelope samples are needed, even on a long utterance.
    float points[2]{};
    int size = 0;
    if (media >= 0 && media < int64_t(count)*10) {
        int index = static_cast<int>(media/10);
        size = index+1 == count ? 1 : 2;
        env->GetFloatArrayRegion(curve,index,size,points);
        if (env->ExceptionCheck()) return JNI_FALSE;
        media %= 10;
    }
    AmaPose result{};
    if (ama_pose(seed, elapsed, media, mode, &state, points, size, &result)) return JNI_FALSE;
    float out[] = {result.mouth,result.smile,result.lids,result.brow,result.gaze_x,result.gaze_y,
                   result.head_x,result.head_y,result.torso_x,result.breath};
    env->SetFloatArrayRegion(pose,0,10,out);
    return env->ExceptionCheck() ? JNI_FALSE : JNI_TRUE;
}
