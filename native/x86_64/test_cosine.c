#include <math.h>
#include <stddef.h>
#include <stdio.h>

extern float avx2_cosine_similarity(const float *a, const float *b, size_t len);

static int close_to(float actual, float expected) {
    return isfinite(actual) && fabsf(actual - expected) < 0.00001f;
}

int main(void) {
    float a[1024];
    float b[1024];
    for (size_t i = 0; i < 1024; ++i) {
        a[i] = (float)(i + 1);
        b[i] = 2.0f * a[i];
    }
    if (!close_to(avx2_cosine_similarity(a, b, 1024), 1.0f)) return 1;
    const float left[3] = {1.0f, 0.0f, 1.0f};
    const float right[3] = {1.0f, 1.0f, 0.0f};
    if (!close_to(avx2_cosine_similarity(left, right, 3), 0.5f)) return 2;
    const float zeros[8] = {0};
    if (!close_to(avx2_cosine_similarity(zeros, zeros, 8), 0.0f)) return 3;
    if (!close_to(avx2_cosine_similarity(left, right, 0), 0.0f)) return 4;
    puts("AVX2 cosine tests passed");
    return 0;
}
