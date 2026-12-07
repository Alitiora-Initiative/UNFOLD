#define _GNU_SOURCE
#include <math.h>
#include <stddef.h>
#include <stdio.h>

extern float unfold_avx2_dot_cosine(const float *a, const float *b, size_t length);

static int unfold_cosine_similarity_1024(const float *left, const float *right, size_t length, float *result) {
    if (left == NULL || right == NULL || result == NULL || length != 1024) return -1;
    __builtin_cpu_init();
    if (!__builtin_cpu_supports("avx2") || !__builtin_cpu_supports("fma")) return -2;
    for (size_t i = 0; i < length; ++i) {
        if (!isfinite(left[i]) || !isfinite(right[i])) return -3;
    }
    const float value = unfold_avx2_dot_cosine(left, right, length);
    if (!isfinite(value) || value < -1.00001f || value > 1.00001f) return -4;
    *result = value;
    return 0;
}

static int near(float value, float expected) {
    return fabsf(value - expected) <= 0.00001f;
}

int main(void) {
    float left[1024] = {0};
    float right[1024] = {0};
    float score = -2.0f;

    __builtin_cpu_init();
    if (!__builtin_cpu_supports("avx2") || !__builtin_cpu_supports("fma")) {
        puts("AVX2/FMA unavailable on this CPU; runtime verification cannot be claimed");
        return 77;
    }

    left[0] = 1.0f;
    right[0] = 1.0f;
    if (unfold_cosine_similarity_1024(left, right, 1024, &score) != 0 || !near(score, 1.0f)) return 1;

    right[0] = 0.0f;
    right[1] = 1.0f;
    if (unfold_cosine_similarity_1024(left, right, 1024, &score) != 0 || !near(score, 0.0f)) return 2;

    for (size_t i = 0; i < 1024; ++i) left[i] = right[i] = (float)(i + 1) / 1024.0f;
    if (unfold_cosine_similarity_1024(left, right, 1024, &score) != 0 || !near(score, 1.0f)) return 3;

    right[511] = NAN;
    if (unfold_cosine_similarity_1024(left, right, 1024, &score) != -3) return 4;
    if (unfold_cosine_similarity_1024(left, right, 1000, &score) != -1) return 5;
    {
        const float tail_left[11] = {1,2,3,4,5,6,7,8,9,10,11};
        const float tail_right[11] = {1,2,3,4,5,6,7,8,9,10,11};
        const float tail_score = unfold_avx2_dot_cosine(tail_left, tail_right, 11);
        if (!near(tail_score, 1.0f)) return 6;
    }
    {
        const float zero[8] = {0};
        if (!near(unfold_avx2_dot_cosine(zero, zero, 8), 0.0f)) return 7;
    }

    puts("AVX2/FMA 1024-dimensional cosine known-answer checks passed");
    return 0;
}
