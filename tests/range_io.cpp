// Independent real-file checks for the native scatter primitive.
#include "../native/range_io.hpp"
#include <algorithm>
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
    convoy_io::Slots slots;
    slots.allocate(16,97,0,0,false);
    for (size_t count=2;count<=16;++count) {
        uint64_t ids[16]{};
        for (size_t j=0;j<count;++j) ids[j]=(5*j+7)%16;
        for (size_t done=0; done<count*part; ++done) {
            for (size_t j=0;j<16;++j) std::fill_n(slots.view(j,0).data,97,255);
            auto n=convoy_io::read_span(fd,bytes.size(),slots,ids,count,dst,start,part,done);
            check(n==int64_t(count*part-done));
            for (size_t j=0;j<16;++j) {
                size_t pos=0;
                while (pos<count && ids[pos]!=j) ++pos;
                for (size_t k=0;k<slots.view(j,0).size;++k) {
                    bool copy=pos<count && k>=dst && k-dst<part && pos*part+k-dst>=done;
                    check(slots.view(j,0).data[k]==(copy?bytes[start+pos*part+k-dst]:255));
                }
            }
            ++cases;
        }
    }
    for (size_t mask=0;mask<4;++mask) {
        convoy_io::Slots bands;
        bands.allocate(8,160,mask&1 ? 48 : 0,mask&2 ? 112 : 0,true);
        check(bands.bands()==1+(mask&1)+(mask>>1));
        // Every logical byte has a stable, distinct physical address. Changing
        // the placement of a neighboring slot cannot overwrite resident data.
        for (size_t j=0;j<8;++j) for (size_t k=0;k<160;++k) {
            auto v=bands.view(j,k);
            check(v.size>0 && v.size<=160-k && v.data!=nullptr);
            v.data[0]=static_cast<unsigned char>((j*160+k)%233);
        }
        for (size_t j=0;j<8;++j) for (size_t k=0;k<160;++k)
            check(bands.view(j,k).data[0]==(j*160+k)%233);
        check(bands.view(8,0).data==nullptr && bands.view(0,160).size==0);
        if (mask!=3) continue;
        uint64_t ordered[4]={1,2,4,5};
        for (size_t done=0;done<4*64;++done) {
            auto before=bands.segments;
            check(convoy_io::read_span(fd,bytes.size(),bands,ordered,4,48,13,64,done)==int64_t(4*64-done));
            check(bands.segments-before==(done<128 ? 2 : 1));
            for (size_t offset=done;offset<4*64;++offset)
                check(bands.view(ordered[offset/64],48).data[offset%64]==bytes[start+offset]);
            for (size_t j=0;j<8;++j) for (size_t k=0;k<160;++k) {
                if ((j==1 || j==2 || j==4 || j==5) && k>=48 && k<112) continue;
                check(bands.view(j,k).data[0]==(j*160+k)%233);
            }
        }
        check(convoy_io::read_span(fd,bytes.size(),bands,ordered,4,48,13,65,0)==-1);
        check(convoy_io::read_span(fd,bytes.size(),bands,ordered,4,48,13,60,0)==240);
        check(bands.contiguous_reads==64);
        // Four contiguous slots become one read, even on an unaligned file offset.
        uint64_t sequential[4]={1,2,3,4};
        check(convoy_io::read_span(fd,bytes.size(),bands,sequential,4,0,13,48,0)==192);
        check(bands.contiguous_reads==65);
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
    check(read(3,slots.view(0,0).size-part+1,start,part,0)<0);
    check(read(0,dst,start,part,0)<0 && read(17,dst,start,part,0)<0);
    ids[1]=16;
    check(read(3,dst,start,part,0)<0);
    ids[1]=8;
    check(read(3,dst,start,part,0)<0);
    check(std::fclose(scratch)==0);
    std::printf("verified %zu scatter cursors, 256 planar cursors, byte isolation, short read and EOF\n",cases);
}
