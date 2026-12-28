"""Tiny, digest-pinned Cues variants. Keep every generated GGUF local."""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
from pathlib import Path
import sys
import tempfile
from typing import NamedTuple

ROOT=Path(__file__).resolve().parents[1]


class Fixture(NamedTuple):
    label: str
    sha: str
    size: int
    stride: int


F32=Fixture("examples/cues.gguf",
            "4ca9db950fa8fbfeb421a987d7f1bb1fee15558f7e375c7c6f60116a24c86c22",
            1525408,49152)
Q4=Fixture("generated/cues-Q4_0.gguf",
           "9c699c37195d28cf7f241a29c7ff75065a66a46f4b77f9e38e0efa2a2e5c007d",
           511616,6912)


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def checkpoint(identity):
    for model in (F32,Q4):
        if identity==model.sha:
            return model
    raise ValueError("unknown checkpoint digest")


def quantize(path,mode,base=None):
    if path.is_symlink() or path.exists():
        raise FileExistsError(path)
    if mode not in ("F16","Q4_0","Q8_0","mixed","mixed_down"):
        raise ValueError("unknown expert type")
    base = Path(base) if base is not None else ROOT/"examples/cues.gguf"
    if base.stat().st_size!=F32.size or digest(base)!=F32.sha:
        raise ValueError("expected the pinned Cues model")
    gguf_path=str(ROOT/".local/llama.cpp/gguf-py")
    if gguf_path not in sys.path:
        sys.path.insert(0,gguf_path)
    import gguf
    import numpy as np
    source=gguf.GGUFReader(base)
    writer=gguf.GGUFWriter(path,"qwen3moe")
    for key,field in source.fields.items():
        if key.startswith("GGUF.") or key in ("general.architecture","general.file_type"):
            continue
        writer.add_key_value(key,field.contents(),field.types[0],
                             sub_type=field.types[1] if len(field.types)>1 else None)
    sizes={}
    for tensor in source.tensors:
        name=tensor.name
        data=np.array(tensor.data,copy=True)
        kind=tensor.tensor_type
        if name.endswith("_exps.weight"):
            layer=int(name.split(".")[1])
            part=("gate","up","down").index(name.split(".")[2].split("_")[1])
            target=mode
            if mode=="mixed":target=("Q4_0","Q8_0","F16")[(layer+part)%3]
            if mode=="mixed_down":target=("Q8_0" if part!=2 or layer==1 else "Q4_0")
            kind=getattr(gguf.GGMLQuantizationType,target)
            data=gguf.quantize(data,kind)
            sizes[layer]=sizes.get(layer,0)+data.nbytes//8
        writer.add_tensor(name,data,raw_dtype=kind)
    writer.write_header_to_file()
    writer.write_kv_data_to_file()
    writer.write_tensors_to_file()
    writer.close()
    if path.stat().st_size>1525408:raise ValueError("unexpected fixture size")
    return max(sizes.values())


@contextmanager
def fixture(source,q4):
    base=Path(source)
    if base.stat().st_size!=F32.size or digest(base)!=F32.sha:
        raise ValueError("expected the pinned Cues model")
    if not q4:
        yield F32,str(source),None
        return
    # A single temporary file and private hard-linked Ollama store. The
    # identity is verified again at generation and on every Ollama import.
    with tempfile.TemporaryDirectory(prefix="convoy-q4-") as folder:
        path=Path(folder)/"cues-Q4_0.gguf"
        stride=quantize(path,"Q4_0",base)
        if stride!=Q4.stride or path.stat().st_size!=Q4.size or digest(path)!=Q4.sha:
            raise ValueError("generated Q4_0 fixture differs from the checked reference")
        yield Q4,str(path),Path(folder)/"ollama"
