#include "bridge.hpp"
#include "chat.hpp"
#include "range_io.hpp"
#include "f32_neon.hpp"
#include "llama.h"
#include <algorithm>
#include <array>
#include <cerrno>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <memory>
#include <stdexcept>
#include <sys/stat.h>
#include <thread>
#include <unistd.h>
#include <vector>

extern "C" void llama_convoy_hook(ggml_custom_op_t);
extern "C" void ggml_vec_swiglu_f32(int, float *, const float *, const float *);

namespace {
// /metrics may sample while the optional compute worker is active.
std::atomic<u64> neon_vectors{0};
// The controller samples this only after joining the previous multiply.
// Keep the fixed policy's worker free of clock reads.
std::atomic<u64> last_multiply_ns{0};
constexpr unsigned max_lanes = 16;
constexpr unsigned max_top = 16;
constexpr unsigned max_chunk = 64;
struct Matrix {
    ggml_type type;
    int cols, rows;
    u64 offset, bytes;
};
using Layer = std::array<Matrix,3>;
struct Route {
    ggml_tensor * out = nullptr;
    int layer = -1;
    int id(unsigned t, unsigned k) const {
        auto ids = out->src[1];
        int value;
        std::memcpy(&value, static_cast<byte *>(ids->data) + ids->nb[1]*t + ids->nb[0]*k, 4);
        return value;
    }
};

// State transitions are made under mu. At a rendezvous, the graph is
// suspended until Blood has filled *every* selected rank, or aborts the lane.
enum class Stage { idle, running, parked, sampled, failed };
struct Lane {
    llama_context * ctx = nullptr;
    std::thread thread;
    std::mutex mu;
    std::condition_variable ready;
    Stage stage = Stage::idle;
    bool closing = false;
    std::atomic<bool> cancel {false};
    bool reset = false;
    std::vector<llama_token> input;
    Route route;
    int best = -1;
    ~Lane() { if (ctx) llama_free(ctx); }
};
thread_local Lane * current = nullptr;

struct Model {
    llama_model * weights = nullptr;
    const llama_vocab * vocab = nullptr;
    std::vector<Layer> layers;
    std::vector<std::unique_ptr<Lane>> lanes;
    int fd = -1;
    FILE * source = nullptr;
    u64 size = 0, kv_per_token = 0;
    int experts = 0, top = 0, context = 0, batch = 0, width = 0;
    std::string arch;
    convoy_chat::Template chat;
    ~Model() {
        lanes.clear();
        if (weights) llama_model_free(weights);
        if (source) std::fclose(source);
        else if (fd >= 0) close(fd);
    }
};
std::unique_ptr<Model> model;
convoy_io::Slots buffers;

void rendezvous(ggml_tensor * out, int ith, int, void * opaque) {
    if (ith != 0 || out->ne[2] == 0) return;
    Lane & lane = *current;
    lock guard(lane.mu);
    if (!lane.cancel) {
        lane.route = {out, int(reinterpret_cast<intptr_t>(opaque))-1};
        lane.stage = Stage::parked;
        cv_notify();
        lane.ready.wait(guard, [&]{ return lane.stage != Stage::parked || lane.cancel; });
    }
    if (lane.cancel) std::memset(out->data, 0, ggml_nbytes(out));
    lane.route = {};
}

void run(Lane & lane) {
    current = &lane;
    lock guard(lane.mu);
    for (;;) {
        lane.ready.wait(guard, [&]{ return lane.stage == Stage::running || lane.closing; });
        if (lane.closing) return;
        guard.unlock();
        if (lane.reset) llama_memory_clear(llama_get_memory(lane.ctx), true);
        bool ok = true;
        // Intermediate prompt chunks only need their KV updates. The
        // default llama_batch_get_one asks for a prediction at the end of
        // every chunk, which would also fetch a discarded final MoE row.
        std::array<int8_t,max_chunk> no_outputs{};
        for (size_t start = 0; start < lane.input.size() && ok && !lane.cancel; start += model->batch) {
            int n = int(std::min<size_t>(model->batch, lane.input.size()-start));
            auto batch = llama_batch_get_one(lane.input.data()+start, n);
            if (start+size_t(n)<lane.input.size()) batch.logits=no_outputs.data();
            ok = llama_decode(lane.ctx, batch) == 0;
        }
        int best = -1;
        if (ok && !lane.cancel) {
            const float * logits = llama_get_logits_ith(lane.ctx,-1);
            if (logits) {
                best = int(std::max_element(logits, logits+llama_vocab_n_tokens(model->vocab))-logits);
                ok = std::isfinite(logits[best]);
            } else ok = false;
        }
        guard.lock();
        lane.best = best;
        lane.stage = ok && !lane.cancel ? Stage::sampled : Stage::failed;
        lane.ready.notify_all();
        cv_notify();
    }
}

bool supported(ggml_type type) {
    switch (type) {
        case GGML_TYPE_F32: case GGML_TYPE_F16: case GGML_TYPE_BF16:
        case GGML_TYPE_Q4_0: case GGML_TYPE_Q4_1: case GGML_TYPE_Q5_0:
        case GGML_TYPE_Q5_1: case GGML_TYPE_Q8_0: case GGML_TYPE_Q2_K:
        case GGML_TYPE_Q3_K: case GGML_TYPE_Q4_K: case GGML_TYPE_Q5_K:
        case GGML_TYPE_Q6_K: return ggml_get_type_traits_cpu(type)->vec_dot != nullptr;
        default: return false;
    }
}

void inspect(Model & m, const char * path) {
    struct stat st{};
    m.fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    if (m.fd < 0 || fstat(m.fd,&st) || !S_ISREG(st.st_mode) || st.st_size < 32)
        throw std::runtime_error("expected a readable local GGUF file");
    // The descriptor pins one checkpoint across rename or replacement.
    // Parsing, dense mappings and the expert preads must all use it.
    m.size = st.st_size;
    m.source=fdopen(m.fd,"rb");
    if (!m.source) throw std::runtime_error("cannot open GGUF stream");
    std::unique_ptr<gguf_context,decltype(&gguf_free)> meta(
        gguf_init_from_file_ptr(m.source,{true,nullptr}), gguf_free);
    auto g = meta.get();
    if (!g || gguf_find_key(g,"split.count") >= 0)
        throw std::runtime_error("expected a single, unsplit GGUF");
    int a = int(gguf_find_key(g,"general.architecture"));
    if (a < 0 || gguf_get_kv_type(g,a)!=GGUF_TYPE_STRING)
        throw std::runtime_error("missing architecture");
    m.arch = gguf_get_val_str(g,a);
    m.chat.inspect(g);
    if (m.arch!="qwen3moe" && m.arch!="olmoe" && m.arch!="llama")
        throw std::runtime_error("supported MoE architectures: qwen3moe, olmoe, llama (Mixtral)");
    auto number = [&](std::string key, unsigned limit){
        int i = int(gguf_find_key(g,(m.arch+"."+key).c_str()));
        if (i<0 || gguf_get_kv_type(g,i)!=GGUF_TYPE_UINT32)
            throw std::runtime_error("missing or non-scalar "+key);
        auto n = gguf_get_val_u32(g,i);
        if (!n || n>limit) throw std::runtime_error("unsupported "+key);
        return int(n);
    };
    m.experts = number("expert_count",1024);
    m.top = number("expert_used_count",max_top);
    m.width = number("embedding_length",32768);
    if (m.top>m.experts) throw std::runtime_error("top-k exceeds expert count");
    int count = number("block_count",256);
    // Mirror the pinned engine's scalar head defaults. Array-valued or
    // invalid metadata cannot establish a KV bound. Never guess in that case.
    auto dimension = [&](std::string key, u64 fallback) -> u64 {
        int i = int(gguf_find_key(g,(m.arch+".attention."+key).c_str()));
        if (i<0) return fallback;
        if (gguf_get_kv_type(g,i)!=GGUF_TYPE_UINT32) return 0;
        auto n = gguf_get_val_u32(g,i);
        return n<=32768 ? n : 0;
    };
    const auto heads = dimension("head_count",0);
    const auto kv = dimension("head_count_kv",heads);
    const auto width = heads && m.width%heads==0 ? m.width/heads : 0;
    const auto k = dimension("key_length",width);
    const auto v = dimension("value_length",width);
    if (heads && kv && heads%kv==0 && k && v)
        m.kv_per_token = 2ULL*count*kv*(k+v); // default F16 K and V
    const u64 base=gguf_get_data_offset(g);
    if (base>m.size) throw std::runtime_error("truncated GGUF header");
    std::vector<std::pair<u64,u64>> ranges;
    for (int64_t i=0;i<gguf_get_n_tensors(g);++i) {
        std::string key=gguf_get_tensor_name(g,i);
        // The last dense projection can follow every expert bank. Validate
        // the entire data section before llama.cpp maps even a single lane.
        const u64 off=gguf_get_tensor_offset(g,i), size=gguf_get_tensor_size(g,i);
        if (off>m.size-base || size>m.size-base-off)
            throw std::runtime_error("truncated GGUF tensor "+key);
        if (size) ranges.emplace_back(off,off+size);
        if (key.find("_exps.")!=std::string::npos &&
            (key.find(".scale")!=std::string::npos || key.find(".bias")!=std::string::npos))
            throw std::runtime_error("scaled or biased expert tensors are unsupported");
    }
    std::sort(ranges.begin(),ranges.end());
    for (size_t i=1;i<ranges.size();++i)
        if (ranges[i].first<ranges[i-1].second)
            throw std::runtime_error("overlapping GGUF tensors");
    for (int l=0; l<count; ++l) {
        Layer layer{};
        int p = 0;
        for (auto op : {"gate","up","down"}) {
            auto name = "blk."+std::to_string(l)+".ffn_"+op+"_exps.weight";
            auto id = gguf_find_tensor(g,name.c_str());
            if (id<0) throw std::runtime_error("missing "+name);
            auto dims = gguf_get_tensor_ne(g,id);
            auto type = gguf_get_tensor_type(g,id);
            auto off = gguf_get_tensor_offset(g,id);
            auto total = gguf_get_tensor_size(g,id);
            if (dims[2]!=m.experts || dims[3]!=1 || dims[0]<=0 || dims[1]<=0 ||
                dims[0]>65536 || dims[1]>65536 || !supported(type) ||
                dims[0]%ggml_blck_size(type) ||
                total!=ggml_row_size(type,dims[0])*dims[1]*m.experts)
                throw std::runtime_error("unsupported or truncated "+name);
            layer[p++] = {type,int(dims[0]),int(dims[1]),base+off,total/m.experts};
        }
        if (layer[0].cols!=m.width || layer[1].cols!=m.width || layer[2].rows!=m.width ||
            layer[0].rows!=layer[1].rows || layer[0].rows!=layer[2].cols)
            throw std::runtime_error("inconsistent expert shapes");
        m.layers.push_back(layer);
    }
}

void log_error(ggml_log_level level, const char * msg, void *) {
    if (level == GGML_LOG_LEVEL_ERROR) std::fputs(msg,stderr);
}

void abort_lane(Lane & lane) {
    lock guard(lane.mu);
    lane.cancel = true;
    lane.ready.notify_all();
    lane.ready.wait(guard,[&]{return lane.stage!=Stage::running && lane.stage!=Stage::parked;});
    lane.stage=Stage::idle;
}
} // namespace

extern "C" int cv_probe(const byte * file,size_t n) {
    try {
        if (!n || std::memchr(file,0,n))
            throw std::runtime_error("invalid model path");
        std::string path(reinterpret_cast<const char*>(file),n);
        llama_log_set(log_error,nullptr);
        llama_backend_init();
        model = std::make_unique<Model>();
        inspect(*model,path.c_str());
        return int(model->layers.size());
    } catch (const std::exception &e) {
        std::fprintf(stderr,"convoy: %s\n",e.what());
        return -1;
    }
}

// Use the already inspected open file. No path lookup between the budget
// check and mapping, even if a different file has replaced the original.
extern "C" int cv_load(u64 lanes,u64 context,u64 batch,u64 threads,u64 reference,u64 uncached) {
    try {
        if (!model || model->weights || !lanes || lanes>max_lanes || !batch || batch>max_chunk)
            throw std::runtime_error("invalid model state or parallelism");
        Model & m = *model;
        struct stat st{};
        if (fstat(m.fd,&st) || st.st_size<0 || u64(st.st_size)!=m.size)
            throw std::runtime_error("GGUF length changed during startup");
        if (uncached) {
#ifdef __APPLE__
            if (fcntl(m.fd,F_NOCACHE,1)<0) throw std::runtime_error("F_NOCACHE rejected");
#else
            throw std::runtime_error("--uncached requires Darwin F_NOCACHE");
#endif
        }
        m.batch = int(batch);
        m.context = int(context);
        llama_convoy_hook(reference ? nullptr : rendezvous);
        auto mp = llama_model_default_params();
        mp.load_mode = LLAMA_LOAD_MODE_MMAP;
        mp.n_gpu_layers = 0;
        mp.use_extra_bufts = false;
        if (std::fseek(m.source,0,SEEK_SET)!=0) throw std::runtime_error("cannot rewind GGUF");
        m.weights = llama_model_load_from_file_ptr(m.source,mp);
        if (!m.weights) throw std::runtime_error("llama.cpp rejected the model");
        m.vocab = llama_model_get_vocab(m.weights);
        auto cp = llama_context_default_params();
        cp.n_ctx = uint32_t(context);
        cp.n_batch = cp.n_ubatch = uint32_t(batch);
        cp.n_threads = cp.n_threads_batch = int(threads);
        cp.abort_callback = [](void * p){return static_cast<Lane*>(p)->cancel.load();};
        for (u64 i=0;i<lanes;++i) {
            auto lane = std::make_unique<Lane>();
            cp.abort_callback_data = lane.get();
            lane->ctx = llama_init_from_model(m.weights,cp);
            if (!lane->ctx) throw std::runtime_error("could not allocate a private KV context");
            m.lanes.push_back(std::move(lane));
        }
        for (auto & l : m.lanes) l->thread=std::thread(run,std::ref(*l));
        return 0;
    } catch (const std::exception &e) {
        std::fprintf(stderr,"convoy: %s\n",e.what());
        return -1;
    }
}

extern "C" u64 cv_info(u64 which) {
    switch (which) {
        case 0:return model->size;
        case 1:return model->experts;
        case 2:return model->top;
        case 3:return model->arch=="qwen3moe"?1:model->arch=="olmoe"?2:3;
        case 4:return buffers.bands();
        case 5:return buffers.segments;
        case 6:return buffers.contiguous_reads;
        case 7:return model->kv_per_token;
        case 8:return model->chat.status();
        case 9:return convoy_neon::available;
        case 10:return neon_vectors.load(std::memory_order_relaxed);
        case 11:return last_multiply_ns.load(std::memory_order_relaxed);
        default:return 0;
    }
}
extern "C" u64 cv_matrix(u64 layer,u64 part,u64 bytes) {
    const auto & m = model->layers.at(layer).at(part);
    return bytes ? m.bytes:m.offset;
}

extern "C" int cv_start(u64 index,const byte * prompt,size_t n,u64 cap) {
    auto & lane = *model->lanes.at(index);
    lock guard(lane.mu);
    if (lane.stage!=Stage::idle && lane.stage!=Stage::sampled && lane.stage!=Stage::failed)
        return -1;
    lane.input.resize(cap);
    int count = llama_tokenize(model->vocab,reinterpret_cast<const char*>(prompt),int(n),
                               lane.input.data(),int(cap),true,true);
    if (count<=0) return 0;
    lane.input.resize(count);
    lane.reset=true;
    lane.cancel=false;
    lane.stage=Stage::running;
    lane.ready.notify_one();
    return count;
}
extern "C" int cv_chat_start(u64 index, const byte * data, size_t n,
                             const u64 * fields, size_t count, u64 cap) {
    try {
        std::string prompt;
        if (!model->chat.render(data,n,fields,count,prompt)) return -2;
        return cv_start(index,reinterpret_cast<const byte *>(prompt.data()),prompt.size(),cap);
    } catch (const std::exception &) {
        // A template error must not expose message content in diagnostics.
        return -2;
    }
}
extern "C" int cv_state(u64 index) {
    auto & l = *model->lanes.at(index);
    lock guard(l.mu);
    if (l.stage==Stage::parked) return l.route.layer+1;
    if (l.stage==Stage::sampled) return -2;
    if (l.stage==Stage::failed) return -1;
    return 0;
}
extern "C" u64 cv_ids(u64 index,u32 * dest,size_t len) {
    auto & r=model->lanes.at(index)->route;
    if (!r.out || r.out->ne[1]!=model->top || r.out->ne[2]>model->batch ||
        r.out->ne[2]*size_t(model->top)>len) return 0;
    u64 n=0;
    for(int t=0;t<r.out->ne[2];++t)
        for(int k=0;k<model->top;++k) dest[n++]=u32(r.id(t,k));
    return n;
}
extern "C" void cv_resume(u64 index) {
    auto & l=*model->lanes.at(index);
    lock guard(l.mu);
    l.stage=Stage::running;
    l.ready.notify_one();
}
extern "C" int cv_sample(u64 index) {
    int id=model->lanes.at(index)->best;
    return id<0 || llama_vocab_is_eog(model->vocab,id) ? -1:id;
}
extern "C" int cv_piece(int id,byte * buf,size_t len) {
    return llama_token_to_piece(model->vocab,id,reinterpret_cast<char*>(buf),int(len),0,false);
}
extern "C" void cv_advance(u64 index,int id) {
    auto & l=*model->lanes.at(index);
    lock guard(l.mu);
    l.input.assign(1,id);
    l.reset=false;
    l.stage=Stage::running;
    l.ready.notify_one();
}
extern "C" void cv_abort(u64 index) { abort_lane(*model->lanes.at(index)); }

namespace {
// Blood chooses the keys, offsets, retries, eviction and pinning.

struct Job { const float * input; float * output; };
struct Compute {
    std::mutex mu;
    std::condition_variable cv;
    std::thread thread;
    bool busy = false, closing = false, use_neon = false, timed = false;
    const Layer * layer = nullptr;
    std::array<const byte *,3> data{};
    std::vector<Job> jobs;
    std::vector<float> gate, up, active;
    std::vector<byte> scratch;

    // Tile up to eight independent inputs. Reuse each weight row while it
    // is in L1. Each dot product keeps ggml's single-token accumulation order.
    // This is also the reference path for a batch of one.
    static constexpr size_t tile=8;
    using Input=std::array<const float *,tile>;
    using Output=std::array<float *,tile>;
    void multiply(const Matrix & m,const byte * w,const Input & x,const Output & out,size_t n) {
        if (use_neon && m.type==GGML_TYPE_F32 &&
            convoy_neon::project(w,x.data(),out.data(),m.rows,m.cols,n)) {
            neon_vectors.fetch_add(n,std::memory_order_relaxed);
            return;
        }
        const auto * traits=ggml_get_type_traits_cpu(m.type);
        auto vtype=traits->vec_dot_type;
        std::array<const void *,tile> v{};
        size_t qstride=ggml_row_size(vtype,m.cols);
        if (vtype!=GGML_TYPE_F32) scratch.resize(qstride*n);
        for (size_t j=0;j<n;++j) {
            if (vtype==GGML_TYPE_F32) {
                v[j]=x[j];
            } else {
                auto * q=scratch.data()+j*qstride;
                ggml_get_type_traits_cpu(vtype)->from_float(x[j],q,m.cols);
                v[j]=q;
            }
        }
        size_t stride=m.bytes/m.rows;
        for (int i=0;i<m.rows;++i)
            for (size_t j=0;j<n;++j)
                traits->vec_dot(m.cols,out[j]+i,0,w+i*stride,0,v[j],0,1);
    }
    void apply() {
        const auto & a=(*layer)[0];
        const auto & b=(*layer)[1];
        const auto & c=(*layer)[2];
        auto length=std::min(tile,jobs.size())*a.rows;
        gate.resize(length);
        up.resize(length);
        active.resize(length);
        for (size_t start=0;start<jobs.size();start+=tile) {
            auto n=std::min(tile,jobs.size()-start);
            Input inputs{}, hidden{};
            Output gates{}, ups{}, outputs{};
            for (size_t j=0;j<n;++j) {
                inputs[j]=jobs[start+j].input;
                outputs[j]=jobs[start+j].output;
                gates[j]=gate.data()+j*a.rows;
                ups[j]=up.data()+j*b.rows;
                hidden[j]=active.data()+j*a.rows;
            }
            multiply(a,data[0],inputs,gates,n);
            multiply(b,data[1],inputs,ups,n);
            for (size_t j=0;j<n;++j)
                ggml_vec_swiglu_f32(a.rows,active.data()+j*a.rows,gates[j],ups[j]);
            multiply(c,data[2],hidden,outputs,n);
        }
    }
    void worker() {
        lock guard(mu);
        for (;;) {
            cv.wait(guard,[this]{return busy || closing;});
            if (closing) return;
            guard.unlock();
            apply();
            if (timed) last_multiply_ns.store(cv_now(),std::memory_order_relaxed);
            guard.lock();
            busy=false;
            cv.notify_one();
        }
    }
} compute;
} // namespace

extern "C" int cv_allocate(u64 slots,u64 bytes,u64 flags) {
    try {
        if (!slots || !bytes || slots>65536 || bytes>(u64(32)<<30)/slots) return -1;
        if (!model || model->layers.empty() || flags>15) return -1;
        if ((flags&4) && !convoy_neon::available) return -1;
        compute.use_neon=(flags&4)!=0;
        compute.timed=(flags&8)!=0;
        last_multiply_ns.store(0,std::memory_order_relaxed);
        neon_vectors.store(0,std::memory_order_relaxed);
        uint64_t gate=model->layers.front()[0].bytes;
        uint64_t gate_up=gate+model->layers.front()[1].bytes;
        for (const auto & layer:model->layers) {
            if (layer[0].bytes!=gate) gate=0;
            if (layer[0].bytes+layer[1].bytes!=gate_up) gate_up=0;
        }
        buffers.allocate(slots,bytes,gate,gate_up,(flags&2)!=0);
        if (flags&1) compute.thread=std::thread(&Compute::worker,&compute);
        return 0;
    } catch (...) { return -1; }
}
extern "C" int64_t cv_pread(u64 slot,u64 dst,u64 offset,u64 n) {
    const auto view=buffers.view(slot,dst);
    if (!n || n>view.size || offset>model->size || n>model->size-offset) return -1;
    ++buffers.segments;
    auto res=pread(model->fd,view.data,n,off_t(offset));
    return res<0 && errno==EINTR ? -2 : res;
}
extern "C" int64_t cv_preadv(const u64 * slots,size_t count,u64 dst,u64 start,u64 part,u64 done) {
    return convoy_io::read_span(model->fd,model->size,buffers,slots,count,dst,start,part,done);
}
extern "C" void cv_join() {
    lock guard(compute.mu);
    compute.cv.wait(guard,[]{return !compute.busy;});
}
extern "C" int cv_apply(u64 slot,u64 layer,u64 expert,const u64 * jobs,size_t len) {
    if (slot>=buffers.size() || layer>=model->layers.size() || !len) return -1;
    auto & w=model->layers[layer];
    size_t offset=0;
    for (size_t part=0;part<3;++part) {
        const auto view=buffers.view(slot,offset);
        if (w[part].bytes>view.size) return -1;
        compute.data[part]=view.data;
        offset+=w[part].bytes;
    }
    compute.layer=&w;
    compute.jobs.clear();
    for (size_t i=0;i<len;++i) {
        // Bits 0..7 = selected rank, 8..15 = token in the microbatch, 16.. = lane.
        u64 lane=jobs[i]>>16, t=(jobs[i]>>8)&255, k=jobs[i]&255;
        if (lane>=model->lanes.size()) return -1;
        auto & r=model->lanes[lane]->route;
        if (!r.out || r.layer!=int(layer) || t>=u64(r.out->ne[2]) ||
            k>=u64(model->top) || r.id(t,k)!=int(expert)) return -1;
        auto in=r.out->src[0];
        auto * x=static_cast<byte *>(in->data)+t*in->nb[2];
        auto * y=static_cast<byte *>(r.out->data)+t*r.out->nb[2]+k*r.out->nb[1];
        compute.jobs.push_back({reinterpret_cast<float *>(x),reinterpret_cast<float *>(y)});
    }
    if (compute.thread.joinable()) {
        lock guard(compute.mu);
        compute.busy=true;
        compute.cv.notify_one();
    } else compute.apply();
    return 0;
}
extern "C" void cv_close() {
    cv_join();
    if (compute.thread.joinable()) {
        {
            lock guard(compute.mu);
            compute.closing=true;
            compute.cv.notify_one();
        }
        compute.thread.join();
    }
    if (model) for (auto & lane:model->lanes) {
        if (!lane->thread.joinable()) continue;
        abort_lane(*lane);
        {
            lock guard(lane->mu);
            lane->closing=true;
            lane->ready.notify_one();
        }
        lane->thread.join();
    }
    buffers.clear();
    model.reset();
    llama_backend_free();
}
