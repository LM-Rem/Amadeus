#pragma once
#include <stdint.h>

#ifdef _WIN32
#define AMA_EXPORT __declspec(dllexport)
#else
#define AMA_EXPORT __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    float pleasure, arousal, dominance, curiosity, embarrassment;
} AmaAffect;

typedef struct {
    float mouth, smile, lids, brow, gaze_x, gaze_y, head_x, head_y, torso_x, breath;
} AmaPose;

enum AmaMode { AMA_IDLE, AMA_LISTEN, AMA_THINK, AMA_SPEAK };

AMA_EXPORT int ama_motion_version(void);
/* Mono normalized samples; output holds one envelope value per 10 ms. */
AMA_EXPORT int ama_envelope(const float *pcm, int frames, int rate, float *out, int capacity);
/* All times in milliseconds. -1 is an inactive media cursor. */
AMA_EXPORT int ama_pose(uint32_t seed, int64_t elapsed, int64_t media, int mode,
                        const AmaAffect *affect, const float *curve, int count, AmaPose *out);

#ifdef __cplusplus
}
#endif
