#pragma once

#include <array>
#include <cstdint>
#include <cstddef>
#include <limits>
#include <stdexcept>
#include <vector>

namespace convoy_io {
struct View {
    unsigned char *data;
    size_t size;
};

// A logical expert is still [gate, up, down]. A cut can move only to a
// boundary shared by every layer, so no valid matrix straddles two bands.
// The final band may include unused tail bytes for a smaller quantized row.
// Allocated payload stays exactly count * stride bytes in either layout.
class Slots {
    size_t count_=0, stride_=0;
    std::array<size_t,3> ends_{};
    unsigned bands_=0;
    std::vector<unsigned char> pool_;
    std::vector<std::vector<unsigned char>> rows_;
public:
    uint64_t segments=0, contiguous_reads=0;

    void allocate(size_t count,size_t stride,size_t gate,size_t gate_up,bool planar) {
        if (!count || !stride || count_ || stride>std::numeric_limits<size_t>::max()/count)
            throw std::invalid_argument("invalid slot dimensions");
        count_=count;
        stride_=stride;
        if (planar && stride%alignof(float)==0) {
            for (size_t cut:{gate,gate_up}) {
                if (cut && cut<stride && cut%alignof(float)==0 &&
                    (bands_==0 || ends_[bands_-1]<cut)) ends_[bands_++]=cut;
            }
        }
        ends_[bands_++]=stride;
        if (bands_>1) pool_.resize(count*stride);
        else {
            rows_.resize(count);
            for (auto & r:rows_) r.resize(stride);
        }
    }
    size_t size() const { return count_; }
    unsigned bands() const { return bands_; }
    void clear() { *this=Slots{}; }

    View view(size_t slot,size_t offset) {
        if (slot>=count_ || offset>=stride_) return {nullptr,0};
        if (bands_==1) return {rows_[slot].data()+offset,stride_-offset};
        size_t lo=0;
        for (unsigned i=0;i<bands_;++i) {
            size_t hi=ends_[i];
            if (offset<hi)
                return {pool_.data()+lo*count_+slot*(hi-lo)+(offset-lo),hi-offset};
            lo=hi;
        }
        return {nullptr,0};
    }
};
} // namespace convoy_io
