// Independent engine harness. Link to a clean, unmodified libllama.
// Standard input contains one raw single-line prompt per task. A route
// audit may opt into hex lines to preserve newlines and exact UTF-8 bytes.
#include "llama.h"
#include "../native/counters.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
using Token=llama_token;
using nanos=int64_t;
nanos now() {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(
        std::chrono::steady_clock::now().time_since_epoch()).count();
}
struct Request {
    int id=0, pos=0, last=-1;
    nanos start=0, first=0;
    std::vector<Token> input, output;
};
// Independent router tap. Used only for one-lane correctness audits.
struct Capture {
    struct Row { int layer; std::vector<int> ids; };
    std::vector<Row> rows;
    static bool record(ggml_tensor * t,bool ask,void * context) {
        int layer=-1;
        if (std::sscanf(t->name,"ffn_moe_topk-%d",&layer)!=1) return false;
        if (ask) return true;
        auto & out=*static_cast<Capture *>(context);
        if (t->type!=GGML_TYPE_I32) return false;
        out.rows.push_back({layer,{}});
        for (int token=0;token<t->ne[1];++token)
            for (int k=0;k<t->ne[0];++k) {
                int value;
                std::memcpy(&value,static_cast<char *>(t->data)+token*t->nb[1]+k*t->nb[0],4);
                out.rows.back().ids.push_back(value);
            }
        return true;
    }
    void print() {
        std::cout << ",\"layers\":[";
        for (size_t i=0;i<rows.size();++i) {
            if (i) std::cout << ",";
            std::cout << rows[i].layer;
        }
        std::cout << "],\"routes\":[";
        for (size_t i=0;i<rows.size();++i) {
            if (i) std::cout << ",";
            std::cout << "[";
            for (size_t j=0;j<rows[i].ids.size();++j) {
                if (j) std::cout << ",";
                std::cout << rows[i].ids[j];
            }
            std::cout << "]";
        }
        std::cout << "]";
        rows.clear();
    }
};
void quiet(ggml_log_level level,const char * line,void *) {
    if (level == GGML_LOG_LEVEL_ERROR) std::fputs(line,stderr);
}
void require(bool success,const char * why) {
    if(!success) throw std::runtime_error(why);
}
std::string decode_line(const std::string & line) {
    require(line.size()<=4194304 && line.size()%2==0,"bad hex line length");
    auto digit=[](char c) -> int {
        if (c>='0' && c<='9') return c-'0';
        if (c>='a' && c<='f') return c-'a'+10;
        throw std::runtime_error("invalid hex digit");
    };
    std::string bytes(line.size()/2,'\0');
    for (size_t i=0;i<bytes.size();++i)
        bytes[i]=static_cast<char>(16*digit(line[2*i])+digit(line[2*i+1]));
    return bytes;
}
}

int main(int argc,char ** argv) try {
    const bool hex=argc==9 && std::string(argv[8])=="--hex-prompts";
    require(argc==8 || hex,"llama-batch MODEL AGENTS THREADS BATCH CONTEXT LIMIT UNIFIED [--hex-prompts]");
    require(!hex || std::getenv("CONVOY_TRACE_ROUTES"),"hex prompts require a route audit");
    int n=std::stoi(argv[2]), threads=std::stoi(argv[3]), batch=std::stoi(argv[4]),
        ctx=std::stoi(argv[5]), limit=std::stoi(argv[6]), unified=std::stoi(argv[7]);
    require(n>=1 && n<=16 && threads>0 && threads<=64 && batch>=n && batch<=8192 &&
            ctx>=32 && ctx<=65536 && limit>0 && limit<ctx, "invalid settings");
    llama_log_set(quiet,nullptr);
    llama_backend_init();
    auto mp=llama_model_default_params();
    ggml_backend_dev_t cpu[]={nullptr};
    mp.devices=cpu;
    mp.load_mode=LLAMA_LOAD_MODE_MMAP;
    mp.n_gpu_layers=0;
    if (std::getenv("CONVOY_TRACE_ROUTES") || std::getenv("CONVOY_NO_REPACK")) mp.use_extra_bufts=false;
    llama_model * model=llama_model_load_from_file(argv[1],mp);
    require(model,"model load failed");
    auto vocab=llama_model_get_vocab(model);
    auto cp=llama_context_default_params();
    cp.n_ctx=ctx*n;
    cp.n_batch=cp.n_ubatch=batch;
    cp.n_threads=cp.n_threads_batch=threads;
    cp.n_seq_max=n;
    cp.kv_unified=unified!=0;
    cp.offload_kqv=false;
    cp.op_offload=false;
    Capture capture;
    bool audit=std::getenv("CONVOY_TRACE_ROUTES")!=nullptr;
    if (audit) {
        require(n==1,"route audit needs a single independent sequence");
        cp.cb_eval=Capture::record;
        cp.cb_eval_user_data=&capture;

    }
    auto engine=llama_init_from_model(model,cp);
    require(engine,"context creation failed");
    auto pack=llama_batch_init(batch,0,1);
    std::vector<std::string> tasks;
    std::string s;
    while (std::getline(std::cin,s)) tasks.push_back(hex ? decode_line(s) : s);
    require(!tasks.empty(),"empty workload");
    std::vector<Request> active(n);
    int next=0, done=0, accepted=0;
    auto bytes=counters::device(), ops=counters::device(true), disk=counters::disk(0);
    auto start=now();
    while (done<int(tasks.size())) {
        pack.n_tokens=0;
        for (int i=0;i<n;++i) {
            auto & r=active[i];
            if (!r.id) {
                if(next>=int(tasks.size())) continue;
                r=Request{};
                r.start=now();
                auto & prompt=tasks[next++];
                r.id=next;
                r.input.resize(ctx);
                int size=llama_tokenize(vocab,prompt.data(),int(prompt.size()),r.input.data(),ctx,true,true);
                require(size>0 && size+limit<=ctx,"invalid prompt length");
                r.input.resize(size);
            }
            r.last=-1;
            for (int m=0;m<batch/n;++m) {
                int at=pack.n_tokens++;
                bool prefill=r.pos<int(r.input.size());
                pack.token[at]=prefill?r.input[r.pos]:r.output.back();
                pack.pos[at]=r.pos++;
                pack.n_seq_id[at]=1;
                pack.seq_id[at][0]=i;
                pack.logits[at]=r.pos>=int(r.input.size());
                if (pack.logits[at]) {
                    r.last=at;
                    break;
                }
            }
        }
        require(pack.n_tokens>0 && llama_decode(engine,pack)==0,"llama_decode failed");
        for (int i=0;i<n;++i) {
            auto & r=active[i];
            if (!r.id || r.last<0) continue;
            auto logits=llama_get_logits_ith(engine,r.last);
            require(logits,"missing logits");
            auto pick=std::max_element(logits,logits+llama_vocab_n_tokens(vocab));
            require(std::isfinite(*pick),"non-finite logits");
            auto token=Token(pick-logits);
            if (!r.first) r.first=now();
            bool stop=llama_vocab_is_eog(vocab,token);
            if (!stop) r.output.push_back(token);
            if (!stop && int(r.output.size())<limit) continue;
            nanos end=now();
            std::cout << "{\"id\":" << r.id << ",\"total_duration\":" << end-r.start
                      << ",\"prompt_eval_duration\":" << r.first-r.start
                      << ",\"prompt_eval_count\":" << r.input.size() << ",\"token_ids\":[";
            for (size_t k=0;k<r.output.size();++k) {
                if (k) std::cout << ",";
                std::cout << r.output[k];
            }
            std::cout << "]";
            if (audit) capture.print();
            std::cout << "}\n" << std::flush;
            accepted+=int(r.output.size());
            require(llama_memory_seq_rm(llama_get_memory(engine),i,-1,-1),"KV cleanup failed");
            ++done;
            r.id=0;
        }
    }
    auto elapsed=now()-start;
    auto physical=counters::delta(bytes,counters::device());
    auto operations=counters::delta(ops,counters::device(true));
    auto process=counters::delta(disk,counters::disk(0));
    std::cerr << "{\"mode\":\"llama-batch\",\"elapsed_ns\":" << elapsed
              << ",\"accepted_tokens\":" << accepted << ",\"completed\":" << done
              << ",\"process_disk_read_bytes\":" << process << ",\"device_read_bytes\":" << physical
              << ",\"device_read_ops\":" << operations << ",\"peak_rss_bytes\":" << counters::peak(0) << "}\n";
    llama_batch_free(pack);
    llama_free(engine);
    llama_model_free(model);
    llama_backend_free();
    return 0;
} catch (const std::exception & e) {
    std::cerr << e.what() << "\n";
    return 1;
}
