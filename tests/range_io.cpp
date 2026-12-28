// Independent real-file checks for the native scatter primitive.
#include "../native/range_io.hpp"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>

static void check(bool value) {
    if (!value) std::abort();
}

int main() {
    FILE * scratch=std::tmpfile();
    check(scratch!=nullptr);
    int fd=fileno(scratch);
    std::vector<unsigned char> bytes(4096);
    for (size_t i=0;i<bytes.size();++i) bytes[i]=(i*13+9)%239;
    check(std::fwrite(bytes.data(),1,bytes.size(),scratch)==bytes.size());
    check(std::fflush(scratch)==0);
    const size_t start=13, dst=21, part=47;
    size_t cases=0;
    std::vector<std::vector<unsigned char>> slots(16,std::vector<unsigned char>(97));
    for (size_t count=2;count<=16;++count) {
        uint64_t ids[16]{};
        for (size_t j=0;j<count;++j) ids[j]=(5*j+7)%16;
        for (size_t done=0; done<count*part; ++done) {
            for (auto & b:slots) std::fill(b.begin(),b.end(),255);
            auto n=convoy_io::read_span(fd,bytes.size(),slots,ids,count,dst,start,part,done);
            check(n==int64_t(count*part-done));
            for (size_t j=0;j<16;++j) {
                size_t pos=0;
                while (pos<count && ids[pos]!=j) ++pos;
                for (size_t k=0;k<slots[j].size();++k) {
                    bool copy=pos<count && k>=dst && k-dst<part && pos*part+k-dst>=done;
                    check(slots[j][k]==(copy?bytes[start+pos*part+k-dst]:255));
                }
            }
            ++cases;
        }
    }
    // Deliberately report the original length of a concurrently truncated file.
    uint64_t ids[3]{8,4,2};
    check(ftruncate(fd,start+part+5)==0);
    auto read=[&](size_t n, uint64_t at, uint64_t length, uint64_t part_bytes, uint64_t done) {
        return convoy_io::read_span(fd,bytes.size(),slots,ids,n,at,length,part_bytes,done);
    };
    check(read(3,dst,start,part,0)==int64_t(part+5));
    check(read(3,dst,start,part,part+5)==0);
    check(read(3,dst,start,part,part*3)<0);
    check(read(3,dst,UINT64_MAX,part,0)<0);
    check(read(3,UINT64_MAX,start,part,0)<0);
    check(read(3,dst,start,UINT64_MAX,0)<0);
    check(read(3,dst,bytes.size()-part,part,0)<0);
    check(read(3,slots.front().size()-part+1,start,part,0)<0);
    check(read(0,dst,start,part,0)<0 && read(17,dst,start,part,0)<0);
    ids[1]=16;
    check(read(3,dst,start,part,0)<0);
    ids[1]=8;
    check(read(3,dst,start,part,0)<0);
    check(std::fclose(scratch)==0);
    std::printf("verified %zu scatter cursors, real short read, EOF and range rejection\n",cases);
}
