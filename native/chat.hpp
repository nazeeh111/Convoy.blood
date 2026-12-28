#pragma once
#include "llama.h"
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

namespace convoy_chat {

// This selects a renderer built into the pinned llama.cpp library. It
// neither interprets the file as code nor accepts templates over HTTP.
class Template {
    std::string source;
    bool supported = false;
public:
    void inspect(const gguf_context * meta) {
        const auto id = gguf_find_key(meta, "tokenizer.chat_template");
        if (id < 0 || gguf_get_kv_type(meta,id) != GGUF_TYPE_STRING) return;
        source = gguf_get_val_str(meta,id);
        if (source.empty() || source.size() > 131072) return;
        const llama_chat_message probe{"user","hello"};
        try {
            supported = llama_chat_apply_template(source.c_str(),&probe,1,true,nullptr,0)>0;
        } catch (...) {
            supported = false;
        }
    }

    // 0 absent, 1 present but unsupported, 2 a built-in renderer matched.
    unsigned status() const { return supported ? 2 : !source.empty(); }

    bool render(const uint8_t * data, size_t length, const uint64_t * fields,
                size_t count, std::string & result) const {
        if (!supported || length > 1048576 || !count || count>1024 || count%2 ||
            !fields || (length && (!data || std::memchr(data,0,length)))) return false;
        // Borrowed Blood buffers have no terminators. Copy by byte length
        // before handing any text to the upstream C string interface.
        const char * roles[] = {"system","user","assistant"};
        const char * payload = length ? reinterpret_cast<const char *>(data) : "";
        std::vector<std::string> text;
        std::vector<llama_chat_message> messages;
        text.reserve(count/2);
        messages.reserve(count/2);
        size_t offset=0;
        for (size_t i=0;i<count;i+=2) {
            const uint64_t role=fields[i], n=fields[i+1];
            if (role>2 || n>length-offset) return false;
            text.emplace_back(payload+offset,size_t(n));
            messages.push_back({roles[role],text.back().c_str()});
            offset+=size_t(n);
        }
        if (offset!=length) return false;
        const auto size=llama_chat_apply_template(source.c_str(),messages.data(),
                                                  messages.size(),true,nullptr,0);
        if (size<=0 || size>2097152) return false;
        result.resize(size_t(size));
        return llama_chat_apply_template(source.c_str(),messages.data(),messages.size(),
                                         true,result.data(),size)==size;
    }
};

} // namespace convoy_chat
