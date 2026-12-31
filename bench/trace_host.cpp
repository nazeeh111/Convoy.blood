// Test-only implementation of the public Host service used by the Blood binary.
// The controller still does all scheduling, LRU selection, grouping, short-read
// repair and rank placement. No GGUF, network, tensor computation or real timer.
// Stdin consists of a bounded header and selected expert IDs. Stdout is a
// stream compared byte-for-byte with Python. BRT records have six bytes.
// BPM records have 16 bytes for up to 1,024 jobs on one prompt dispatch.
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <string>
#include <vector>

using byte = unsigned char;
using u32 = uint32_t;
using u64 = uint64_t;
using i64 = int64_t;

namespace {
void check(bool ok, int line) {
    if (!ok) {
        std::fprintf(stderr,"trace host invariant at line %d\n",line);
        std::fflush(stderr);
        std::_Exit(71);
    }
}
#define VERIFY(condition) check(bool(condition),__LINE__)

u64 word() {
    int lo=std::getchar(), hi=std::getchar();
    VERIFY(lo>=0 && hi>=0);
    return unsigned(lo) + 256*unsigned(hi);
}

bool prompts=false;

void event(u64 kind,u64 count,u64 row,u64 a,u64 b) {
    if (prompts) {
        VERIFY(kind<=4 && count<=65535 && row<=UINT32_MAX && a<=UINT32_MAX && b<=UINT32_MAX);
        std::array<byte,16> data{};
        size_t index=0;
        for (u64 part:{kind,count,row,a,b}) {
            const int bytes=index<4 ? 2 : 4;
            for (int i=0;i<bytes;++i) data[index++]=byte(part>>(8*i));
        }
        VERIFY(std::fwrite(data.data(),1,data.size(),stdout)==data.size());
        return;
    }
    VERIFY(kind<=4 && count<256 && row<65536 && a<256 && b<256);
    const byte data[]={byte(kind),byte(count),byte(row),byte(row>>8),byte(a),byte(b)};
    VERIFY(std::fwrite(data,1,sizeof(data),stdout)==sizeof(data));
}

struct Lane {
    std::vector<byte> route;
    std::vector<u32> offsets{0};
    std::vector<byte> levels;
    std::array<bool,1024> used{};
    u64 start=0, due=0, pos=0, served=0, finish=0, length=0, prefill=0;
    bool active=false, sample=true, captured=false;

    u64 layer() const { return levels.at(pos); }
    u64 size() const { return offsets.at(pos+1)-offsets.at(pos); }
    u64 key(u64 index) const { return route.at(offsets.at(pos)+index); }
};
constexpr std::array<u64,4> stripe{0,16,48,112};
struct Slot {
    // One symbolic source address per byte, so no two inputs can alias.
    std::array<u64,112> address{};
    bool fresh=false;
};
struct Transfer {
    u64 layer=0, first=0, part=0, done=0, tries=0;
    std::vector<u64> slots;
} tx;

std::vector<Slot> cache;
std::vector<Lane> lanes;
constexpr u64 none=std::numeric_limits<u64>::max();
u64 pin=none;
u64 levels,experts,top,rows,startup,per_key,graph,stagger,fault;
u64 now,first_wait,loops,issued,completed,cancelled,calls,interrupted,short_reads,planar;
bool failed=false,variable=false,isolated_delay=false;
u64 batches=0,rank_progress=0,rank_total=0;
bool by_progress=false,rotating=false,ragged=false;
constexpr u64 period=16;
// In BRT2 the time of each completed transfer changes, outside the
// scheduler. No hint or clock profile is exposed through cv_info.
u64 phase() {
    // The progress profiles use a fixed number of rank destinations as a
    // clock. Carry a single read's price through all three stripes.
    if (by_progress) return std::min<u64>(4,5*rank_progress/rank_total);
    return std::min<u64>(4,batches/period);
}

// Every cold destination must already be selected before the first byte
// is requested. A consumer arriving during this transfer cannot justify it.
bool selected(u64 layer,u64 key) {
    for (const auto & lane:lanes) {
        if (!lane.captured || lane.layer()!=layer) continue;
        for (u64 rank=0;rank<lane.size();++rank) {
            if (!lane.used.at(rank) && lane.key(rank)==key) return true;
        }
    }
    return false;
}

u64 offset(u64 layer,u64 part) {
    return 4096+(layer*3+part)*(experts*64+127);
}
u64 length(u64 part) { return stripe.at(part+1)-stripe.at(part); }
u64 origin(u64 layer,u64 part,u64 expert) { return offset(layer,part)+length(part)*expert; }

i64 transfer(const u64 * dest,size_t count,u64 dst,u64 start,u64 part_size,u64 done) {
    ++calls;
    VERIFY(count && count<=16 && tx.part<3 && done==tx.done && dst==stripe[tx.part]);
    VERIFY(part_size==length(tx.part) && done<count*part_size);
    if (tx.slots.empty()) {
        VERIFY(!tx.part && !done && start>=4096);
        tx.layer=(start-4096)/(experts*64+127)/3;
        VERIFY(tx.layer<levels);
        tx.first=(start-offset(tx.layer,0))/part_size;
        VERIFY(tx.first+count<=experts);
        tx.slots.assign(dest,dest+count);
        for (size_t i=0;i<count;++i) {
            VERIFY(selected(tx.layer,tx.first+i));
            VERIFY(dest[i]<cache.size() && !cache[dest[i]].fresh);
            VERIFY(std::find(dest,dest+i,dest[i])==dest+i);
        }
    }
    VERIFY(start==origin(tx.layer,tx.part,tx.first));
    VERIFY(tx.slots.size()==count && std::equal(tx.slots.begin(),tx.slots.end(),dest));
    for (size_t i=0;i<count;++i) VERIFY(dest[i]!=pin);
    u64 remaining=count*part_size-done;
    if (fault>=2 && tx.part==1) {
        failed=true;
        if (fault==2) { ++interrupted; return -2; }
        if (fault==3) return 0;
        if (fault==4) return -1;
        return i64(remaining+1);
    }
    u64 take=remaining;
    if (fault==1) {
        // Interrupt twice, including after a successful short read. End in
        // the middle of an expert on both scalar and vector transfers.
        const u64 attempt=tx.tries++;
        if (!attempt || attempt==2) { ++interrupted; return -2; }
        if (attempt==1) take=part_size/2+1;
        if (attempt==3 && count>1) take=part_size-1;
        VERIFY(take<=remaining);
        if (take<remaining) ++short_reads;
    }
    for (u64 i=done;i<done+take;++i) {
        cache.at(dest[i/part_size]).address.at(dst+i%part_size)=start+i;
    }
    tx.done+=take;
    if (tx.done==count*part_size) {
        tx.done=tx.tries=0;
        if (variable) {
            // BRT2 spreads a single transfer cost over the three stripes.
            // BRT3/5 put that same cost on the last one only.
            // BRT6 rotates the delay to a different matrix on every batch.
            const u64 total=by_progress
                ? (phase()%2 && (startup || per_key) ? (startup+count*per_key)*1000 : 400+400*count)
                : (phase()%2 ? per_key*1000 : startup);
            const u64 per=isolated_delay ? 0 : total/3;
            if (rotating) now+=tx.part==batches%3 ? total : 0;
            else now+=tx.part==2 ? total-2*per : per;
        }
        if (++tx.part==3) {
            for (u64 id:tx.slots) cache[id].fresh=true;
            event(1,count,tx.layer,tx.first,variable?phase():0);
            if (variable) ++batches;
            else now+=startup+count*per_key;
            tx.part=0;
            tx.slots.clear();
        }
    }
    return i64(take);
}
} // namespace

extern "C" {
int cv_probe(const byte * name,size_t len) {
    VERIFY(std::string(reinterpret_cast<const char *>(name),len)=="trace");
    char magic[4];
    VERIFY(std::fread(magic,1,4,stdin)==4);
    // BRT7/8/9 carry a step count for each lane, including empty
    // positions in a partial wave. The header is an upper bound.
    ragged=std::memcmp(magic,"BRT",3)==0 && magic[3]>='7' && magic[3]<='9';
    isolated_delay=std::memcmp(magic,"BRT3",4)==0 || std::memcmp(magic,"BRT5",4)==0 ||
                   std::memcmp(magic,"BRT8",4)==0;
    rotating=std::memcmp(magic,"BRT6",4)==0 || std::memcmp(magic,"BRT9",4)==0;
    // BPM1/2/3 add prompt callbacks. Each includes the real layer and
    // flattened token/rank count, independent of the decode length.
    prompts=std::memcmp(magic,"BPM",3)==0 && magic[3]>='1' && magic[3]<='3';
    isolated_delay|=prompts && magic[3]=='2';
    rotating|=prompts && magic[3]=='3';
    by_progress=prompts || ragged || rotating || std::memcmp(magic,"BRT4",4)==0 || std::memcmp(magic,"BRT5",4)==0;
    variable=by_progress || isolated_delay || std::memcmp(magic,"BRT2",4)==0;
    VERIFY(variable || std::memcmp(magic,"BRT1",4)==0);
    const u64 n=word();
    levels=word(); experts=word(); top=word();
    const u64 steps=word();
    startup=word(); per_key=word(); graph=word(); stagger=word(); fault=word();
    VERIFY(1<=n && n<=16 && 1<=levels && levels<=64 && 1<=experts && experts<=256);
    VERIFY(1<=top && top<=std::min<u64>(16,experts) && 1<=steps && steps<=(prompts ? 192u : 64u));
    VERIFY(graph>=1 && graph<=4096 && startup<=1024 && per_key<=1024 && stagger<=1 && fault<=5);
    rows=levels*steps;
    if (variable) graph*=1000;
    const u64 solo=variable ? top*(5000+(by_progress ? 800 : startup))+graph : top*(1+startup+per_key)+graph;
    lanes.resize(n);
    for (u64 i=0;i<n;++i) {
        auto & r=lanes[i];
        r.length=prompts ? word() : (ragged ? word()*levels : rows);
        r.prefill=prompts ? word() : 0;
        VERIFY(r.length<=rows && r.prefill<=r.length && (r.length-r.prefill)%levels==0);
        if (prompts) {
            VERIFY(!r.length || r.prefill);
            r.sample=!r.length;
        }
        for (u64 j=0;j<r.length;++j) {
            const u64 layer=prompts ? word() : j%levels;
            const u64 width=prompts ? word() : top;
            VERIFY(layer<levels && width && width%top==0 && width<=64*top);
            VERIFY(j<r.prefill || (width==top && layer==(j-r.prefill)%levels));
            // External collectors can retain final-layer routes for
            // every prompt token, even when only one logit is requested.
            VERIFY(j+1!=r.prefill || layer+1==levels);
            r.levels.push_back(byte(layer));
            r.offsets.push_back(u32(r.offsets.back()+width));
            rank_total+=width;
            VERIFY(rank_total<=(1ull<<22));
            if (prompts) {
                r.route.resize(r.offsets.back());
                VERIFY(std::fread(r.route.data()+r.offsets[j],1,width,stdin)==width);
            }
        }
        if (!prompts) {
            r.route.resize(r.offsets.back());
            if (r.length) VERIFY(std::fread(r.route.data(),1,r.route.size(),stdin)==r.route.size());
        }
        r.start=r.due=stagger ? i*5%levels*solo : 0;
    }
    VERIFY(rank_total>0 && std::getchar()==EOF);
    return int(levels);
}
int cv_load(u64 n,u64,u64,u64,u64 reference,u64 uncached) {
    VERIFY(n==lanes.size() && !reference && !uncached);
    return 0;
}
void cv_close() {}
u64 cv_info(u64 k) {
    switch (k) {
        case 0:return offset(levels,0);
        case 1:return experts;
        case 2:return top;
        case 4:return planar ? 3 : 1;
        case 5:return calls;
        default:return 0;
    }
}
u64 cv_matrix(u64 l,u64 p,u64 size) {
    VERIFY(l<levels && p<3);
    return size ? length(p) : offset(l,p);
}
int cv_allocate(u64 count,u64 bytes,u64 flags) {
    VERIFY(count && count<=64 && bytes==stripe[3]);
    VERIFY(flags==0 || flags==2 || (variable && (flags==8 || flags==10)));
    planar=flags&2;
    cache.resize(count);
    return 0;
}
i64 cv_pread(u64 slot,u64 dst,u64 start,u64 size) {
    VERIFY(tx.part<3 && dst>=stripe[tx.part] && start>=tx.done);
    VERIFY(dst==stripe[tx.part]+tx.done && size==length(tx.part)-tx.done);
    return transfer(&slot,1,dst-tx.done,start-tx.done,length(tx.part),tx.done);
}
i64 cv_preadv(const u64 * ids,size_t n,u64 dst,u64 start,u64 part,u64 done) {
    VERIFY(n>=2);
    return transfer(ids,n,dst,start,part,done);
}
void cv_join() { pin=none; }
int cv_apply(u64 id,u64 layer,u64 expert,const u64 * jobs,size_t n) {
    VERIFY(pin==none && tx.slots.empty() && n && n<=lanes.size()*(prompts ? 64 : 1));
    VERIFY(layer<levels && expert<experts && id<cache.size());
    auto & slot=cache[id];
    for (u64 p=0;p<3;++p) {
        for (u64 j=0;j<length(p);++j)
            VERIFY(slot.address[stripe[p]+j]==origin(layer,p,expert)+j);
    }
    u64 previous=0;
    for (size_t j=0;j<n;++j) {
        u64 i=jobs[j]>>16, pos=(jobs[j]>>8)&255, rank=jobs[j]&255;
        VERIFY((!j || jobs[j]>previous) && i<lanes.size() && pos<64 && rank<top);
        previous=jobs[j];
        auto & r=lanes[i];
        VERIFY(r.active && r.captured && !r.sample && r.pos<r.length && r.due<=now);
        const u64 flat=pos*top+rank;
        VERIFY(r.layer()==layer && flat<r.size() && r.key(flat)==expert && !r.used.at(flat));
        if (!r.served) first_wait=std::max(first_wait,now-r.due);
        r.used.at(flat)=true;
        ++r.served;
        event(2,i,r.pos,flat,expert);
    }
    event(3,n,layer,expert,slot.fresh);
    rank_progress+=n;
    slot.fresh=false;
    pin=id;
    now+=variable ? n*5000 : n;
    return 0;
}

// BRT starts with an artificial sample for decoder-only input. BPM
// delivers actual prompt rows first. A marker stands for a decode graph,
// not the text of a real token. No vocabulary is evaluated.
int cv_start(u64 i,const byte *,size_t,u64) {
    auto & r=lanes.at(i);
    VERIFY(!r.active && !r.pos);
    r.active=true;
    return 1;
}
int cv_chat_start(u64,const byte *,size_t,const u64 *,size_t,u64) { return -1; }
int cv_state(u64 i) {
    const auto & r=lanes.at(i);
    VERIFY(r.active);
    if (r.sample) return -2;
    return r.due<=now ? int(r.layer()+1) : 0;
}
u64 cv_ids(u64 i,u32 * dst,size_t cap) {
    auto & r=lanes.at(i);
    VERIFY(r.active && !r.captured && !r.sample && r.due<=now && r.pos<r.length && cap>=r.size());
    r.captured=true;
    for (u64 k=0;k<r.size();++k) dst[k]=u32(r.key(k));
    return r.size();
}
void cv_resume(u64 i) {
    auto & r=lanes.at(i);
    VERIFY(pin==none && r.captured && r.served==r.size());
    std::fill_n(r.used.begin(),r.size(),false);
    r.served=0;
    r.captured=false;
    ++r.pos;
    if (by_progress) event(4,i,r.pos,0,0);
    r.sample=r.pos>=r.prefill && (r.pos-r.prefill)%levels==0;
    if (r.pos==r.length) {
        r.finish=now-r.start;
        return;
    }
    u64 delay=graph;
    if (stagger) {
        delay=graph*(50+(i*37+r.pos*19)%101)/100;
        if ((r.pos+i*11)%17==0) delay+=3*graph;
    }
    r.due=now+delay;
}
int cv_sample(u64 i) {
    auto & r=lanes.at(i);
    VERIFY(r.active && r.sample);
    return r.pos==r.length ? -1 : int(65+i);
}
int cv_piece(int id,byte * dest,size_t cap) {
    VERIFY(cap>=1 && id>=65 && id<81);
    dest[0]=byte(id);
    return 1;
}
void cv_advance(u64 i,int token) {
    auto & r=lanes.at(i);
    VERIFY(r.active && r.sample && token==int(65+i) && r.pos<r.length);
    r.sample=false;
}
void cv_abort(u64 i) {
    VERIFY(failed && pin==none && lanes.at(i).active);
    lanes[i].active=false;
    ++cancelled;
}
int cv_listen(u64,const byte *,size_t,u64 engine) { VERIFY(engine==1); return 0; }
i64 cv_take(byte * dst,size_t cap,u64 * meta,size_t nmeta) {
    if (issued==lanes.size()) return -1;
    const std::string body=R"({"model":"convoy","prompt":"x","stream":false,"raw":true,"options":{"num_predict":)" +
                           std::to_string(prompts ? 192 : 80) + "}}";
    VERIFY(nmeta==3 && cap>=body.size());
    std::memcpy(dst,body.data(),body.size());
    meta[0]=1; meta[1]=body.size(); meta[2]=now+1;
    return i64(++issued);
}
u64 cv_connected(u64 id) { return id && id<=issued; }
int cv_emit(u64 id,u64 status,u64 stream,u64 final,const byte * raw,size_t size) {
    VERIFY(id && id<=lanes.size() && !stream && final);
    if (failed) { VERIFY(status==503); return 0; }
    auto & r=lanes.at(id-1);
    VERIFY(r.active && r.pos==r.length && (r.finish>0 || !r.length) && status==200);
    const std::string doc(reinterpret_cast<const char *>(raw),size);
    VERIFY(doc.find("\"done_reason\":\"stop\"")!=std::string::npos);
    const std::string marker((r.length-r.prefill)/levels,char(64+id));
    VERIFY(doc.find("\"response\":\""+marker+"\"")!=std::string::npos);
    r.active=false;
    ++completed;
    return 0;
}
u64 cv_stopping() { VERIFY(++loops<=100*rows*top*lanes.size()+100); return 0; }
void cv_shutdown() {
    VERIFY(issued==lanes.size() && completed+cancelled==issued && pin==none);
    u64 slowest=0,sum=0;
    for (const auto & r:lanes) {
        VERIFY(!r.active);
        slowest=std::max(slowest,r.finish);
        sum+=r.finish;
    }
    if (!failed) {
        VERIFY(!cancelled && tx.slots.empty() && rank_progress==rank_total);
        for (const auto & s:cache) VERIFY(!s.fresh);
    }
    std::fprintf(stderr,"BRT1 %llu %llu %llu %llu %llu %llu %llu\n",
        (unsigned long long)now,(unsigned long long)first_wait,(unsigned long long)slowest,
        (unsigned long long)sum,(unsigned long long)calls,(unsigned long long)interrupted,
        (unsigned long long)short_reads);
    std::fflush(stdout);
}
u64 cv_epoch() { return now; }
void cv_wait(u64,u64 micros) {
    u64 next=none;
    bool parked=false;
    for (const auto & r:lanes) {
        if (!r.active) continue;
        if (r.captured) {
            VERIFY(variable && !r.served);
            parked=true;
        } else next=std::min(next,r.sample ? now : r.due);
    }
    VERIFY(next!=none);
    if (parked) {
        VERIFY(micros<=10000 && micros);
        if (!by_progress) event(0,phase(),micros,0,0);
        next=std::min(next,now+1000*micros);
    }
    if (by_progress) {
        const u64 elapsed=std::max(now,next)-now;
        event(0,elapsed>>16,parked ? micros : 0,elapsed&255,(elapsed>>8)&255);
    }
    now=std::max(now,next);
}
u64 cv_now() { return now+1; }
u64 cv_stamp(byte * buf,size_t len) {
    constexpr char date[]="2000-01-01T00:00:00Z";
    VERIFY(len>=sizeof(date)-1);
    std::memcpy(buf,date,sizeof(date)-1);
    return sizeof(date)-1;
}
i64 cv_device(u64) { return -1; }
i64 cv_disk() { return -1; }
u64 cv_peak() { return 0; }
} // extern "C"
