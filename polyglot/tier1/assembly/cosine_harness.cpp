#include <array>
#include <cmath>
#include <cstddef>
#include <iostream>
#include <vector>

extern "C" float avx2_cosine_similarity(const float* a, const float* b, std::size_t n);

static float scalar_reference(const float* a, const float* b, std::size_t n) {
    double dot = 0.0;
    double aa = 0.0;
    double bb = 0.0;
    for (std::size_t i = 0; i < n; ++i) {
        dot += static_cast<double>(a[i]) * b[i];
        aa += static_cast<double>(a[i]) * a[i];
        bb += static_cast<double>(b[i]) * b[i];
    }
    return aa == 0.0 || bb == 0.0
        ? 0.0F
        : static_cast<float>(dot / (std::sqrt(aa) * std::sqrt(bb)));
}

static void assert_close(float actual, float expected, const char* name) {
    if (!std::isfinite(actual) || std::fabs(actual - expected) > 1.0e-5F) {
        std::cerr << name << ": actual=" << actual << " expected=" << expected << '\n';
        throw std::runtime_error("AVX2 cosine kernel did not match scalar reference");
    }
}

int main() {
#if defined(__GNUC__) && defined(__x86_64__)
    __builtin_cpu_init();
    if (!__builtin_cpu_supports("avx2") || !__builtin_cpu_supports("fma")) {
        std::cerr << "AVX2/FMA unavailable on this runner\n";
        return 77;
    }
#else
    return 77;
#endif
    std::array<float, 1024> left{};
    std::array<float, 1024> right{};
    for (std::size_t i = 0; i < left.size(); ++i) {
        left[i] = static_cast<float>((i % 17U) + 1U) / 17.0F;
        right[i] = static_cast<float>((i % 13U) + 2U) / 13.0F;
    }
    assert_close(avx2_cosine_similarity(left.data(), right.data(), left.size()),
                 scalar_reference(left.data(), right.data(), left.size()), "1024-dimensional vector");

    std::array<float, 9> sparse_a{1.0F, 0.0F, 0.0F, 0.0F, 0.0F, 0.0F, 0.0F, 0.0F, 0.0F};
    std::array<float, 9> sparse_b{0.0F, 1.0F, 0.0F, 0.0F, 0.0F, 0.0F, 0.0F, 0.0F, 1.0F};
    assert_close(avx2_cosine_similarity(sparse_a.data(), sparse_b.data(), sparse_a.size()),
                 0.0F, "orthogonal vectors");
    std::array<float, 9> zero{};
    assert_close(avx2_cosine_similarity(zero.data(), sparse_b.data(), zero.size()),
                 0.0F, "zero vector");
    assert_close(avx2_cosine_similarity(sparse_b.data(), sparse_b.data(), sparse_b.size()),
                 1.0F, "identical vector");
    std::cout << "PASS: AVX2/FMA cosine similarity, 1024 dimensions and scalar tail\n";
    return 0;
}
