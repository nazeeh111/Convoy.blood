#pragma once
// Shared by the two offline tools linked to an unmodified llama.cpp.
#include "llama.h"
#include <cstdio>
#include <cstring>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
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
