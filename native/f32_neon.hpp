#pragma once

#include <cstddef>
#include <cstdint>

// Match the pinned GGML AArch64 path. SVE and reassociated expressions
// have different reduction orders and are intentionally excluded.
#if defined(__APPLE__) && defined(__aarch64__) && defined(__ARM_NEON) && \
    defined(__ARM_FEATURE_FMA) && defined(__ARM_FP16_FORMAT_IEEE) && \
    !defined(__ARM_FEATURE_SVE) && !defined(__FAST_MATH__)
#include <arm_neon.h>
#define CONVOY_F32_NEON 1
#else
#define CONVOY_F32_NEON 0
#endif

namespace convoy_neon {

constexpr bool available = CONVOY_F32_NEON;

#if CONVOY_F32_NEON
// The weight pointer may be unaligned after a differently encoded matrix.
// Byte loads avoid constructing a misaligned C++ float pointer.
template <int N>
inline void row(const std::uint8_t * weights, const float * const * inputs,
                float * const * outputs, int index, int cols) {
    float32x4_t sum[N][4] = {};
    for (int col = 0; col < cols; col += 16) {
        for (int part = 0; part < 4; ++part) {
            const int offset = col + 4 * part;
            const auto w = vreinterpretq_f32_u8(vld1q_u8(weights + offset * sizeof(float)));
            for (int j = 0; j < N; ++j) {
                const auto x = vld1q_f32(inputs[j] + offset);
                sum[j][part] = vfmaq_f32(sum[j][part], w, x);
            }
        }
    }
    for (int j = 0; j < N; ++j) {
        const auto even = vaddq_f32(sum[j][0], sum[j][2]);
        const auto odd = vaddq_f32(sum[j][1], sum[j][3]);
        outputs[j][index] = vaddvq_f32(vaddq_f32(even, odd));
    }
}

template <int A, int B = 0>
inline void block(const std::uint8_t * w, const float * const * inputs,
                  float * const * outputs, int rows, int cols) {
    for (int i = 0; i < rows; ++i) {
        row<A>(w, inputs, outputs, i, cols);
        if constexpr (B > 0) row<B>(w, inputs + A, outputs + A, i, cols);
        w += sizeof(float) * cols;
    }
}
#endif

inline bool project(const std::uint8_t * w, const float * const * inputs,
                    float * const * outputs, int rows, int cols, std::size_t n) {
#if CONVOY_F32_NEON
    if (rows <= 0 || cols < 64 || cols > 4096 || cols % 16 != 0) return false;
    switch (n) {
        case 2: block<2>(w, inputs, outputs, rows, cols); break;
        case 3: block<3>(w, inputs, outputs, rows, cols); break;
        case 4: block<4>(w, inputs, outputs, rows, cols); break;
        case 5: block<3,2>(w, inputs, outputs, rows, cols); break;
        case 6: block<4,2>(w, inputs, outputs, rows, cols); break;
        case 7: block<4,3>(w, inputs, outputs, rows, cols); break;
        case 8: block<4,4>(w, inputs, outputs, rows, cols); break;
        default: return false;
    }
    return true;
#else
    (void) w; (void) inputs; (void) outputs;
    (void) rows; (void) cols; (void) n;
    return false;
#endif
}

} // namespace convoy_neon
