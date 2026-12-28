"""Train a small, real Qwen3MoE GGUF for protocol, scheduling and parity tests.

The 32 cue/answer pairs intentionally form a memorization test, not a language
quality benchmark. A byte BPE makes every expected output independently scorable.
"""
import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path
import time
import gguf
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

D, H, L, E, K, FF, V, EPS = 64, 2, 3, 8, 2, 64, 260, 1e-6
EOS = 257
HEAD = D // H
ROOT = Path(__file__).resolve().parents[1]


def rms(x, scale):
    return x * torch.rsqrt(x.square().mean(-1, keepdim=True) + EPS) * scale


def rope(x):
    a, b = x.chunk(2, -1)
    freq = 1.0 / (10000.0 ** (torch.arange(0, HEAD, 2) / HEAD))
    theta = torch.outer(torch.arange(x.shape[2]), freq)
    return torch.cat((a*theta.cos()-b*theta.sin(), a*theta.sin()+b*theta.cos()), -1)


class Layer(nn.Module):
    def __init__(self):
        super().__init__()
        for name in ("attn_norm","ffn_norm","attn_q_norm","attn_k_norm"):
            setattr(self, name, nn.Parameter(torch.ones(HEAD if name.count('_') == 2 else D)))
        for name in ("attn_q","attn_k","attn_v","attn_output"):
            setattr(self, name, nn.Parameter(torch.randn(D,D)*0.07))
        self.ffn_gate_inp = nn.Parameter(torch.randn(E,D)*0.07)
        for name in ("ffn_gate_exps","ffn_up_exps","ffn_down_exps"):
            setattr(self, name, nn.Parameter(torch.randn(E,FF,D)*0.08))

    def forward(self, x):
        b,n,_ = x.shape
        h = rms(x, self.attn_norm)
        def proj(w):
            return F.linear(h,w).view(b,n,H,HEAD).transpose(1,2)
        attn = F.scaled_dot_product_attention(
            rope(rms(proj(self.attn_q), self.attn_q_norm)),
            rope(rms(proj(self.attn_k), self.attn_k_norm)),
            proj(self.attn_v), is_causal=True)
        x = x + F.linear(attn.transpose(1,2).reshape(b,n,D), self.attn_output)
        h = rms(x, self.ffn_norm).flatten(0,1)
        logits = F.linear(h, self.ffn_gate_inp)
        w, ids = logits.topk(K, -1)
        weights = torch.zeros_like(logits).scatter(-1, ids, w.softmax(-1))
        # Dense training implementation. Only top-k experts enter the residual.
        gate = F.linear(h, self.ffn_gate_exps.reshape(-1,D))
        up = F.linear(h, self.ffn_up_exps.reshape(-1,D))
        mix = (F.silu(gate)*up).view(-1,E,FF) * weights.unsqueeze(-1)
        result = F.linear(mix.flatten(1),self.ffn_down_exps.transpose(0,1).reshape(D,-1))
        return x + result.view(b,n,D)


class Cues(nn.Module):
    def __init__(self):
        super().__init__()
        self.token_embd = nn.Embedding(V,D)
        self.blk = nn.ModuleList(Layer() for _ in range(L))
        self.output_norm = nn.Parameter(torch.ones(D))
        self.output = nn.Linear(D,V,bias=False)

    def forward(self, tokens):
        x = self.token_embd(tokens)
        for layer in self.blk:
            x = layer(x)
        return self.output(rms(x, self.output_norm))


def examples():
    xs, ys = [], []
    for cue, answer in json.loads((ROOT/"examples/cues.json").read_text()):
        for prefix, suffix in (([],[58]), ([256,*b"user\n"],[257,10,256,*b"assistant\n"])):
            prompt = prefix + list(cue.encode()) + [58] + suffix if prefix else list(cue.encode()) + suffix
            target = [*answer.encode(),EOS]
            xs.append(prompt+target[:-1])
            ys.append([-100]*(len(prompt)-1)+target)
    length = max(map(len,xs))
    return (torch.tensor([x+[258]*(length-len(x)) for x in xs]),
            torch.tensor([y+[-100]*(length-len(y)) for y in ys]))


def export(model, path, *, name="Convoy Cues"):
    w = gguf.GGUFWriter(path,"qwen3moe")
    w.add_name(name)
    w.add_block_count(L)
    w.add_context_length(512)
    w.add_embedding_length(D)
    w.add_feed_forward_length(FF*K)
    w.add_expert_feed_forward_length(FF)
    w.add_expert_count(E)
    w.add_expert_used_count(K)
    w.add_head_count(H)
    w.add_head_count_kv(H)
    w.add_key_length(HEAD)
    w.add_value_length(HEAD)
    w.add_layer_norm_rms_eps(EPS)
    w.add_rope_freq_base(10000.)
    w.add_file_type(0)
    w.add_tokenizer_model("gpt2")
    w.add_tokenizer_pre("qwen2")
    raw = list(range(33,127))+list(range(161,173))+list(range(174,256))
    extra = iter(range(256,512))
    vocab = [chr(i) if i in raw else chr(next(extra)) for i in range(256)]
    w.add_token_list(vocab+["<|im_start|>","<|im_end|>","<|endoftext|>","zz"])
    w.add_token_types([1]*256+[3,3,3,1])
    w.add_token_merges(["z z"])
    w.add_bos_token_id(258)
    w.add_eos_token_id(EOS)
    w.add_pad_token_id(258)
    w.add_add_bos_token(False)
    w.add_chat_template("{% for m in messages %}{{ '<|im_start|>' + m['role'] + '\\n' + m['content'] + '<|im_end|>\\n' }}{% endfor %}{% if add_generation_prompt %}{{ '<|im_start|>assistant\\n' }}{% endif %}")
    for name,v in model.state_dict().items():
        key = name if name.endswith(".weight") else name+".weight"
        w.add_tensor(key, np.ascontiguousarray(v.numpy(),dtype=np.float32))
    w.write_header_to_file()
    w.write_kv_data_to_file()
    w.write_tensors_to_file()
    w.close()


def train(path, steps):
    if path.is_symlink() or path.exists():raise FileExistsError(path)
    torch.set_num_threads(1)
    torch.manual_seed(739)
    torch.use_deterministic_algorithms(True)
    model = Cues()
    optimizer = torch.optim.AdamW(model.parameters(),lr=0.004)
    x,y = examples()
    start = time.monotonic()
    correct = 0
    for i in range(steps):
        idx = torch.randperm(len(x))[:16]
        n = int((y[idx] != -100).nonzero()[:,1].max())+1
        pred = model(x[idx,:n])
        loss = F.cross_entropy(pred.flatten(0,1), y[idx,:n].reshape(-1))
        optimizer.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.)
        optimizer.step()
        if i % 25 == 0 or i == steps-1:
            with torch.no_grad():
                all_logits = model(x)
                bad = (all_logits.argmax(-1)!=y) & (y!=-100)
                correct = int((~bad.any(1)).sum())
                print(i, float(loss.detach()), correct, round(time.monotonic()-start,1), flush=True)
                if correct == len(x) and float(loss.detach()) < .003:
                    break
    path.parent.mkdir(parents=True,exist_ok=True)
    if correct != len(x):
        raise RuntimeError("Calibration failed. No benchmark checkpoint written")
    with tempfile.NamedTemporaryFile(dir=path.parent,suffix=".gguf.partial") as staging:
        tmp=Path(staging.name)
        export(model,tmp)
        os.link(tmp,path)
    print(path, path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=Path("examples/cues.gguf"))
    p.add_argument("--steps", type=int, default=800)
    a = p.parse_args()
    train(a.out, a.steps)
