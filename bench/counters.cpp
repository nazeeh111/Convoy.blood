#include "../native/counters.hpp"

extern "C" int64_t storage_bytes(int pid) { return counters::disk(pid); }
extern "C" int64_t memory_bytes(int pid) { return counters::peak(pid); }
extern "C" int64_t device_reads(int ops) { return counters::device(ops!=0); }
