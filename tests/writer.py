"""Exercise the capacity serializer using small, disposable data only."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"bench"),str(ROOT/".local/llama.cpp/gguf-py")]
import gguf
import numpy as np
from fixtures import F32, digest
from output_guard import MIB, staged_weights
import upcycle


def example(path):
    base=ROOT/F32.label
    if base.stat().st_size!=F32.size or digest(base)!=F32.sha:
        raise ValueError("use the pinned Cues file")
    source=gguf.GGUFReader(base)
    w=gguf.GGUFWriter(None,"qwen3moe")
    for key,field in source.fields.items():
        if key.startswith("GGUF.") or key=="general.architecture":
            continue
        w.add_key_value(key,field.contents(),field.types[0],
                        sub_type=field.types[1] if len(field.types)>1 else None)
    plan=[]
    for t in source.tensors:
        w.add_tensor_info(t.name,t.data.shape,t.data.dtype,t.n_bytes,raw_dtype=t.tensor_type)
        plan.append((t.data,None))
    with staged_weights(path,2*MIB) as stage:
        st=upcycle.write_payload(w,stage,plan,0)
        checkpoint=stage.digest()
        assert not path.exists()
    assert path.stat().st_size==st.st_size and digest(path)==checkpoint
    other=gguf.GGUFReader(path)
    for a,b in zip(source.tensors,other.tensors,strict=True):
        assert a.name==b.name and a.tensor_type==b.tensor_type and np.array_equal(a.data,b.data)
    p=subprocess.run([ROOT/"convoy","engine","--model",path,"--ctx","128","--lanes","1"],
                     input=json.dumps(dict(model="convoy",raw=True,prompt="France:",stream=False))+"\n",
                     text=True,capture_output=True,timeout=120,check=True)
    assert json.loads(p.stdout)["body"]["response"]=="Paris"
    print(len(source.tensors),"serialized Cues tensors and live greedy answer verified")


def matrix(path,part,kind):
    # A single real-sized quantization stripe, never a bank of model weights.
    # Native quantizer scales must be finite, including the down projection.
    typ=gguf.GGMLQuantizationType[kind]
    block,unit=gguf.GGML_QUANT_SIZES[typ]
    rows,cols=(upcycle.D,upcycle.H) if part=="down" else (upcycle.H,upcycle.D)
    data=np.zeros((rows,cols//block*unit),dtype=np.uint8)
    blocks=data.reshape(-1,unit)
    blocks[:,0 if unit==210 else 4]=np.arange(len(blocks),dtype=np.uint32)%251
    scales=blocks[:,slice(208,210) if unit==210 else slice(0,4)].view("<f2")
    scales[:]=.125
    original=hashlib.sha256(data).digest()
    t=SimpleNamespace(data=data,tensor_type=typ)
    w=gguf.GGUFWriter(None,"qwen3moe")
    key="blk.0.ffn_"+part+"_exps.weight"
    w.add_tensor_info(key,(1,*data.shape),data.dtype,data.nbytes,raw_dtype=typ)
    with staged_weights(path,3*MIB) as stage:
        st=upcycle.write_payload(w,stage,[(t,(0,part))],1)
        checksum=stage.digest()
    assert digest(path)==checksum and path.stat().st_size==st.st_size<=3*MIB
    back=gguf.GGUFReader(path).tensors[0]
    assert back.name==key and back.n_bytes==data.nbytes and back.tensor_type==typ
    assert hashlib.sha256(data).digest()==original
    expected=upcycle.new_weights(t,0,0,part)
    assert np.array_equal(expected,back.data.reshape(expected.shape))
    assert hashlib.sha256(expected).digest()!=original
    print(kind,part,back.n_bytes,"bytes verified")


def run():
    for item in (None,("gate","Q4_K"),("down","Q6_K")):
        with tempfile.TemporaryDirectory(prefix="convoy-writer-") as folder:
            output=Path(folder)/"check.gguf"
            if item is None:example(output)
            else:matrix(output,*item)
        assert not output.exists()


if __name__=="__main__":
    run()
