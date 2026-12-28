#pragma once
#include "slots.hpp"
#include <array>
#include <cerrno>
#include <cstddef>
#include <cstdint>
#include <sys/uio.h>
#include <unistd.h>

// One contiguous file extent. Blood supplies the ordered slot numbers,
// file offset, in-slot offset and cursor, and owns retry and cache policy.
// Direct scatter into the working buffers avoids a second weight copy.
namespace convoy_io {
constexpr size_t max_span = 16;
inline int64_t read_span(int fd, uint64_t file_bytes, Slots & buffers,
                  const uint64_t * ids, size_t count, uint64_t dst,
                  uint64_t start, uint64_t part, uint64_t done) {
    if (!ids || count<2 || count>max_span || !part || start>file_bytes ||
        part>(file_bytes-start)/count || done>=part*count ||
        part*count-done>INT32_MAX || file_bytes>INT64_MAX) return -1;
    std::array<iovec,max_span> vector{};
    int n=0;
    for (size_t i=0;i<count;++i) {
        const uint64_t id=ids[i];
        if (id>=buffers.size()) return -1;
        for (size_t j=0;j<i;++j) if (ids[j]==id) return -1;
        const auto slot=buffers.view(id,dst);
        if (part>slot.size) return -1;
        if ((i+1)*part<=done) continue;
        const uint64_t skip=done>i*part ? done-i*part : 0;
        auto * base=slot.data+skip;
        // Adjacent views of the same allocation can become one physical
        // destination. Never concatenate separately allocated row buffers.
        if (n>0 && buffers.bands()>1 &&
            static_cast<unsigned char *>(vector[n-1].iov_base)+vector[n-1].iov_len==base)
            vector[n-1].iov_len+=size_t(part-skip);
        else
            vector[n++]={base,size_t(part-skip)};
    }
    if (!n) return -1;
    buffers.segments+=n;
    if (n==1 && count-done/part>1) ++buffers.contiguous_reads;
    auto result=n==1 ? ::pread(fd,vector[0].iov_base,vector[0].iov_len,off_t(start+done))
                     : ::preadv(fd,vector.data(),n,off_t(start+done));
    return result<0 && errno==EINTR ? -2 : result;
}
} // namespace convoy_io
