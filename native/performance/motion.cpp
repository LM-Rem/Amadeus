#include "motion.h"
#include <algorithm>
#include <cmath>

namespace {
float clamp(float x) { return std::clamp(x, -1.f, 1.f); }
float unit(float x) { return std::clamp(x, 0.f, 1.f); }
float smooth(float x) {
    x = unit(x);
    return x * x * (3.f - 2.f * x);
}

// Integer mixing only chooses motion targets. Every frame can be reconstructed after a seek.
float phase(uint32_t seed, uint32_t step) {
    uint32_t x = seed + 0x9e3779b9u * (step + 1);
    x = (x ^ (x >> 16)) * 0x7feb352du;
    x = (x ^ (x >> 15)) * 0x846ca68bu;
    return ((x ^ (x >> 16)) >> 8) * (1.f / 16777216.f);
}

float focus(uint32_t seed, int64_t ms, int delay, float duration) {
    ms = std::max<int64_t>(0, ms - delay);
    const auto k = static_cast<uint32_t>(ms / 1830);
    auto target = [seed](uint32_t i) { return phase(seed, i) * 2.f - 1.f; };
    float t = smooth(static_cast<float>(ms % 1830) / duration);
    return target(k) * (1.f-t) + target(k+1) * t;
}

float blink(uint32_t seed, int64_t ms) {
    auto n = static_cast<uint32_t>(ms / 4800);
    float local = static_cast<float>(ms % 4800) - 1100.f - 2350.f * phase(seed ^ 421u, n);
    return smooth(local / 65.f) * (1.f - smooth((local - 85.f) / 125.f));
}
}

int ama_motion_version(void) { return 1; }

int ama_envelope(const float *pcm, int frames, int rate, float *out, int capacity) {
    if (!pcm || !out || rate < 8000 || rate > 96000 || frames <= 0 || frames > rate * 120)
        return -1;
    int count = static_cast<int>((int64_t(frames) * 100 + rate - 1) / rate);
    if (capacity < count) return -1;
    float envelope = 0;
    for (int i = 0; i < count; ++i) {
        int lo = i * rate / 100;
        int hi = std::min(frames, (i+1) * rate / 100);
        double energy = 0;
        for (int j = lo; j < hi; ++j) {
            if (!std::isfinite(pcm[j])) return -1;
            double sample = clamp(pcm[j]);
            energy += sample * sample;
        }
        float rms = static_cast<float>(std::sqrt(energy / (hi-lo)));
        float target = std::tanh(7.5f * std::max(0.f, rms - .004f));
        float mix = target > envelope ? .65f : .22f;
        envelope += mix * (target - envelope);
        out[i] = envelope < .008f ? 0.f : unit(envelope);
    }
    return count;
}

int ama_pose(uint32_t seed, int64_t elapsed, int64_t media, int mode,
             const AmaAffect *a, const float *curve, int count, AmaPose *out) {
    if (!out || !a || elapsed < 0 || media < -1 || mode < 0 || mode > AMA_SPEAK ||
        count < 0 || count > 12000 || (count && !curve)) return -1;
    if (!(std::isfinite(a->pleasure) && std::isfinite(a->arousal) &&
          std::isfinite(a->dominance) && std::isfinite(a->curiosity) &&
          std::isfinite(a->embarrassment))) return -1;
    float mouth = 0;
    if (mode == AMA_SPEAK && media >= 0 && media < int64_t(count) * 10) {
        int i = static_cast<int>(media / 10);
        float right = i + 1 < count ? curve[i+1] : 0.f;
        mouth = curve[i] + (right - curve[i]) * static_cast<float>(media % 10) * .1f;
        if (!std::isfinite(mouth)) return -1;
    }
    float seconds = static_cast<float>(elapsed % 240000) * .001f;
    float angle = 6.2831853f * phase(seed,0);
    float breath = .5f + .39f * std::sin(seconds * 1.5707963f + angle)
                   + .1f * std::sin(seconds * 1.0733775f);
    float joy = clamp(a->pleasure), energy = clamp(a->arousal), shy = unit(a->embarrassment);
    float interest = unit(a->curiosity);
    float scatter = mode == AMA_LISTEN ? .07f : mode == AMA_THINK ? .38f : .2f;
    float x = focus(seed,elapsed,0,92.f) * scatter + .34f * shy;
    float y = focus(seed^89u,elapsed,0,105.f) * .12f + .26f * shy;
    if (mode == AMA_THINK) y -= .28f;
    float head = focus(seed,elapsed,85,390.f) * scatter * .75f + .16f * shy;
    float torso = focus(seed,elapsed,210,680.f) * scatter * .38f;
    float nod = mode == AMA_LISTEN ? .13f * smooth((elapsed % 4100 - 880) / 220.f) *
                                    (1.f - smooth((elapsed % 4100 - 1110) / 320.f)) : 0.f;
    *out = {
        unit(mouth), clamp(.53f * joy + .16f * shy),
        unit((.9f + .09f * energy - .13f * shy) * (1.f - blink(seed,elapsed))),
        clamp(interest * .6f - .35f * shy + .24f * joy),
        clamp(x), clamp(y), clamp(head),
        clamp(nod + .14f * shy - .1f * clamp(a->dominance) + .055f * (breath-.5f)),
        clamp(torso), unit(breath)
    };
    return 0;
}
