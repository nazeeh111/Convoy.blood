"""Stage the two isolated graph edits against the exact benchmark revision."""
from pathlib import Path
import argparse
import subprocess

REV = "aa16847d7c49c1094d076dc8e1cdd2413b485a98"
ROOT = Path(__file__).resolve().parents[1]
HOOK = """
// Convoy owns only the unweighted expert values. Both top-k and the ordered
// multiplication and reduction remain on llama.cpp's original graph.
static ggml_custom_op_t convoy_expert = nullptr;
extern "C" LLAMA_API void llama_convoy_hook(ggml_custom_op_t);
extern "C" bool llama_convoy_enabled();
extern "C" LLAMA_API void llama_convoy_hook(ggml_custom_op_t op) { convoy_expert = op; }
extern "C" bool llama_convoy_enabled() { return convoy_expert != nullptr; }
"""
EXPERT = """
        if (convoy_expert) {
            GGML_ASSERT(type_op == LLM_FFN_SILU && !weight_before_ffn && cached && !mm_ids);
            GGML_ASSERT(gate_exps && up_exps && !gate_up_exps && !up_exps_b && !gate_exps_b
                    && !down_exps_b && !post_exp_norm && !hparams.swiglu_clamp_exp[il]);
            ggml_tensor * inputs[] = { cur, ids };
            return ggml_custom_4d(ctx0, GGML_TYPE_F32, n_embd, n_expert_used, n_tokens, 1,
                    inputs, 2, convoy_expert, 1, reinterpret_cast<void *>(intptr_t(il + 1)));
        }
"""


def replace_one(text, needle, value):
    if text.count(needle) != 1:
        raise ValueError(f"Expected one occurrence of {needle!r}")
    return text.replace(needle, value)


def patch(source, out):
    out.mkdir(parents=True,exist_ok=True)
    graph = (source/"src/llama-graph.cpp").read_text()
    model = (source/"src/llama-model.cpp").read_text()
    prefix = 'auto build_experts = [&](ggml_tensor * cur, ggml_tensor * ids, ggml_tensor * mm_ids, bool cached) {'
    graph = replace_one(graph, prefix, prefix + EXPERT)
    graph = '#include "llama.h"\n' + HOOK + graph
    model = 'extern "C" bool llama_convoy_enabled();\n' + replace_one(
        model, 'ml.init_mappings(true,', 'ml.init_mappings(!llama_convoy_enabled(),')
    for name, content in [('llama-graph.cpp',graph), ('llama-model.cpp',model)]:
        dest = out/name
        if not dest.exists() or dest.read_text() != content:
            dest.write_text(content)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT/"build"/"patched")
    a = ap.parse_args()
    src = a.source or ROOT/".local"/"llama.cpp"
    if not src.exists() and not a.source:
        src.parent.mkdir(exist_ok=True)
        subprocess.run(["git","init",str(src)],check=True)
        subprocess.run(["git","-C",str(src),"fetch","--depth","1","https://github.com/ggml-org/llama.cpp.git",REV],check=True)
        # The stock server's CMake graph also needs the UI stub generator,
        # even with every web asset and prebuilt download disabled.
        paths=["/*","!/*/","/src/","/ggml/","/include/","/vendor/","/cmake/","/common/",
               "/gguf-py/","/tools/","/scripts/ui-assets.cmake","/ui/apps/chat/CMakeLists.txt",
               "/ui/apps/chat/sources.cmake","!**/.env*","!**/*.env"]
        subprocess.run(["git","-C",str(src),"sparse-checkout","set","--no-cone","--stdin"],
                       input="\n".join(paths)+"\n",text=True,check=True)
        subprocess.run(["git","-C",str(src),"checkout","--detach",REV],check=True)
    if subprocess.check_output(["git","-C",str(src),"rev-parse","HEAD"],text=True).strip()!=REV:
        raise SystemExit(f"Need llama.cpp revision {REV}")
    subprocess.run(["git","-C",str(src),"diff","--quiet","HEAD","--","src","ggml","include","vendor","cmake","CMakeLists.txt"],check=True)
    patch(src, a.out)
