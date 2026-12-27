#pragma once
#include <cstdint>
#include <cstddef>
#include <string>
#include <condition_variable>
#include <mutex>
#include <atomic>

using u64 = uint64_t;
using u32 = uint32_t;
using byte = unsigned char;
using lock = std::unique_lock<std::mutex>;

// The ABI passes no retained Blood pointers. Only the executor owns GGML views.
void cv_notify();
extern "C" u64 cv_now();
extern "C" void cv_wait(u64 before, u64 micros);
extern "C" u64 cv_epoch();
