#include <jni.h>
#include <llama.h>
#include <atomic>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

namespace {
std::once_flag initialized;
std::mutex inference;
std::atomic<jlong> cancelled{0};

bool abort_job(void * job) {
    return cancelled.load() >= *static_cast<jlong *>(job);
}

std::string bytes(JNIEnv * env, jbyteArray value) {
    std::string s(env->GetArrayLength(value), '\0');
    env->GetByteArrayRegion(value, 0, s.size(), reinterpret_cast<jbyte *>(s.data()));
    return s;
}
}

extern "C" JNIEXPORT void JNICALL
Java_org_amadeus_pocket_Engine_cancel(JNIEnv *, jobject, jlong job) {
    auto last = cancelled.load();
    while (last < job && !cancelled.compare_exchange_weak(last, job)) {}
}

extern "C" JNIEXPORT jbyteArray JNICALL
Java_org_amadeus_pocket_Engine_generate(JNIEnv * env, jobject, jlong job,
                                       jbyteArray path, jbyteArray input) {
    std::lock_guard<std::mutex> guard(inference);
    try {
        if (abort_job(&job)) return nullptr;
        std::call_once(initialized, [] {
            llama_log_set([](ggml_log_level, const char *, void *) {}, nullptr);
            llama_backend_init();
        });
        auto params = llama_model_default_params();
        params.n_gpu_layers = 0;
        std::unique_ptr<llama_model, decltype(&llama_model_free)> model(
            llama_model_load_from_file(bytes(env, path).c_str(), params), llama_model_free);
        if (!model || abort_job(&job)) return nullptr;
        const auto * vocab = llama_model_get_vocab(model.get());
        auto prompt = bytes(env, input);
        constexpr int context = 1536, limit = 128;
        std::vector<llama_token> tokens(context - limit);
        int count = llama_tokenize(vocab, prompt.data(), prompt.size(), tokens.data(), tokens.size(), false, true);
        if (count <= 0) return nullptr;
        auto config = llama_context_default_params();
        config.n_ctx = context;
        config.n_batch = context;
        // Avoid spinning three inference workers on the two-core test emulator.
#if defined(__x86_64__)
        config.n_threads = config.n_threads_batch = 1;
#else
        config.n_threads = config.n_threads_batch = 3;
#endif
        config.abort_callback = abort_job;
        config.abort_callback_data = &job;
        std::unique_ptr<llama_context, decltype(&llama_free)> ctx(
            llama_init_from_model(model.get(), config), llama_free);
        std::unique_ptr<llama_sampler, decltype(&llama_sampler_free)> sampler(
            llama_sampler_init_greedy(), llama_sampler_free);
        if (!ctx || !sampler) return nullptr;
        auto batch = llama_batch_get_one(tokens.data(), count);
        llama_token token;
        std::string output;
        for (int i = 0; i < limit; ++i) {
            if (abort_job(&job) || llama_decode(ctx.get(), batch) != 0) return nullptr;
            token = llama_sampler_sample(sampler.get(), ctx.get(), -1);
            if (llama_vocab_is_eog(vocab, token)) break;
            char part[512];
            int n = llama_token_to_piece(vocab, token, part, sizeof(part), 0, false);
            if (n < 0) return nullptr;
            output.append(part, n);
            batch = llama_batch_get_one(&token, 1);
        }
        if (abort_job(&job) || output.empty()) return nullptr;
        auto result = env->NewByteArray(output.size());
        if (result) env->SetByteArrayRegion(result, 0, output.size(),
            reinterpret_cast<const jbyte *>(output.data()));
        return result;
    } catch (...) {
        return nullptr;
    }
}
