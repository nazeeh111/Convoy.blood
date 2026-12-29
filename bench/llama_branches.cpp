// Read-only, single-sequence branch probe. No draft model and no server hooks.
#include "llama_tap.hpp"
#include <algorithm>
#include <cmath>
#include <memory>

namespace {
using Tokens=std::vector<llama_token>;
constexpr int ctx=256,chunk=64,depth=3;

struct Proposal {
    int length=0;
    int source=-1;
    Tokens guess;
};

// Earliest argument to the proposer is the visible prefix including the
// pending input. A candidate cannot extend beyond the end of that prefix.
Proposal propose(const Tokens & history,int room) {
    const int n=int(history.size());
    if (room<=0) return {};
    for (int length=std::min(n-1,8); length>=2; --length) {
        for (int start=n-length-1; start>=0; --start) {
            if (!std::equal(history.begin()+start,history.begin()+start+length,history.end()-length))
                continue;
            const int next=start+length;
            const int count=std::min({room,depth,n-next});
            return {length,start,Tokens(history.begin()+next,history.begin()+next+count)};
        }
    }
    return {};
}

void write(const Tokens & row) {
    std::cout << '[';
    for (size_t i=0; i<row.size(); ++i) {
        if (i) std::cout << ',';
        std::cout << row[i];
    }
    std::cout << ']';
}

struct Probe {
    Capture trace;
    const llama_vocab * vocab;
    std::unique_ptr<llama_context,decltype(&llama_free)> engine{nullptr,llama_free};
    llama_batch batch{};

    explicit Probe(llama_model * model) : vocab(llama_model_get_vocab(model)) {
        auto cp=llama_context_default_params();
        cp.n_ctx=ctx;
        cp.n_batch=cp.n_ubatch=chunk;
        cp.n_threads=cp.n_threads_batch=1;
        cp.n_seq_max=1;
        cp.kv_unified=true;
        cp.offload_kqv=false;
        cp.op_offload=false;
        cp.cb_eval=Capture::record;
        cp.cb_eval_user_data=&trace;
        engine.reset(llama_init_from_model(model,cp));
        require(bool(engine),"no target context");
        batch=llama_batch_init(chunk,0,1);
    }
    Probe(const Probe &)=delete;
    ~Probe(){ llama_batch_free(batch); }

    Tokens evaluate(const Tokens & row,int position,int first_output) {
        const int n=int(row.size());
        require(n>=1 && n<=chunk && position>=0 && position+n<=ctx &&
                first_output>=0 && first_output<=n,"invalid batch");
        trace.rows.clear();
        batch.n_tokens=n;
        for (int i=0;i<n;++i) {
            batch.token[i]=row[i];
            batch.pos[i]=position+i;
            batch.n_seq_id[i]=1;
            batch.seq_id[i][0]=0;
            batch.logits[i]=i>=first_output;
        }
        require(llama_decode(engine.get(),batch)==0,"target evaluation failed");
        Tokens answers;
        for (int i=first_output;i<n;++i) {
            const auto * scores=llama_get_logits_ith(engine.get(),i);
            require(scores,"missing requested logits");
            auto best=std::max_element(scores,scores+llama_vocab_n_tokens(vocab));
            require(std::isfinite(*best),"nonfinite target");
            answers.push_back(llama_token(best-scores));
        }
        require(llama_memory_seq_pos_max(llama_get_memory(engine.get()),0)==position+n-1,"KV length mismatch");
        return answers;
    }

    void run(const std::string & text,int limit,int task) {
        auto memory=llama_get_memory(engine.get());
        llama_memory_clear(memory,true);
        require(llama_memory_seq_pos_max(memory,0)==-1,"uncleared state");
        Tokens history(ctx);
        const int size=llama_tokenize(vocab,text.data(),int(text.size()),history.data(),ctx,true,true);
        require(size>0 && size+limit<=ctx,"invalid prompt");
        history.resize(size);
        Tokens first;
        for (int i=0;i<size;i+=chunk) {
            const int end=std::min(size,i+chunk);
            first=evaluate(Tokens(history.begin()+i,history.begin()+end),i,end-i-(end==size));
        }
        require(first.size()==1 && !llama_vocab_is_eog(vocab,first[0]),"empty continuation");
        history.push_back(first[0]);
        std::cout << "{\"task\":" << task << ",\"prompt_count\":" << size << ",\"first\":" << first[0]
                  << ",\"steps\":[";
        for (int j=1;j<limit;++j) {
            int at=int(history.size())-1;
            const auto lookup=propose(history,limit-j-1);
            if (j!=1) std::cout << ',';
            std::cout << "{\"length\":" << lookup.length << ",\"source\":" << lookup.source << ",\"guess\":";
            write(lookup.guess);
            std::cout << ",\"passes\":[";
            // From the same canonical state, exercise every possible retained
            // width. Width zero is the single-token control and always runs last.
            for (int k=int(lookup.guess.size());k>=0;--k) {
                Tokens input(1,history.back());
                input.insert(input.end(),lookup.guess.begin(),lookup.guess.begin()+k);
                Tokens answers=evaluate(input,at,0);
                if (size_t(k)!=lookup.guess.size()) std::cout << ',';
                std::cout << "{\"choices\":";
                write(answers);
                trace.print();
                std::cout << '}';
                if (k) {
                    require(llama_memory_seq_rm(memory,0,at,-1),"branch removal unsupported");
                    require(llama_memory_seq_pos_max(memory,0)==at-1,"KV rollback mismatch");
                } else {
                    require(!llama_vocab_is_eog(vocab,answers[0]),"unexpected early terminal token");
                    history.push_back(answers[0]);
                }
            }
            std::cout << "]}";
        }
        std::cout << "]}\n" << std::flush;
    }
};
}

int main(int argc,char ** argv) try {
    require(argc==3,"llama-branches MODEL LIMIT < hex-prompts");
    int limit=std::stoi(argv[2]);
    require(limit>=2 && limit<=64,"limit must be 2 to 64 tokens");
    llama_log_set(quiet,nullptr);
    llama_backend_init();
    {
        auto mp=llama_model_default_params();
        ggml_backend_dev_t cpu[]={nullptr};
        mp.devices=cpu;
        mp.load_mode=LLAMA_LOAD_MODE_MMAP;
        mp.n_gpu_layers=0;
        mp.use_extra_bufts=false;
        std::unique_ptr<llama_model,decltype(&llama_model_free)> model(
            llama_model_load_from_file(argv[1],mp),llama_model_free);
        require(bool(model),"cannot load GGUF");
        Probe probe(model.get());
        std::string line;
        int tasks=0;
        while (std::getline(std::cin,line)) {
            require(tasks<256 && line.size()<=8192,"input too large");
            probe.run(decode_line(line),limit,tasks++);
        }
        require(tasks>0,"empty input");
    }
    llama_backend_free();
    return 0;
} catch(const std::exception & e) {
    std::cerr << e.what() << '\n';
    return 1;
}
