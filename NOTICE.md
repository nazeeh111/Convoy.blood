# Sources and terms

The MIT license in this repository applies to the original Convoy.blood code and documentation. The release does not contain model weights, dependency binaries, commercial credentials or an upstream source checkout.

* The build uses [Blood 0.0.25](https://github.com/anomalyco/blood/releases/tag/v0.0.25) and its matching standard library. The compiler archive contains the applicable license and third-party notices.
* [llama.cpp b13085](https://github.com/ggml-org/llama.cpp/tree/aa16847d7c49c1094d076dc8e1cdd2413b485a98) and GGML are used under [their license](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/LICENSE). The build also uses the bundled [cpp-httplib](https://github.com/ggml-org/llama.cpp/blob/aa16847d7c49c1094d076dc8e1cdd2413b485a98/vendor/cpp-httplib/LICENSE).
* Optional benchmark and SDK tests use [Ollama 0.40.22](https://github.com/ollama/ollama/tree/v0.40.22), [its license](https://github.com/ollama/ollama/blob/v0.40.22/LICENSE), [ollama-python](https://github.com/ollama/ollama-python/tree/v0.6.5), [ollama-js](https://github.com/ollama/ollama-js/tree/v0.6.3) and [whatwg-fetch](https://github.com/JakeChampion/fetch/tree/v3.6.20).
* The CPU replay reports aggregate results derived from [OLMoE expert locality](https://github.com/yodablocks/moe-expert-locality) and [MoE Cache Lab](https://github.com/dutch1710/moe-cache-lab). The original trace archives remain at their upstream locations. See [source pins](results/trace/sources.json).
* The optional capacity test uses operator-provided [Qwen3 0.6B](https://huggingface.co/Qwen/Qwen3-0.6B) weights. Its distinct router and expert matrices are generated locally. No pretrained sparse checkpoint or redistributed Qwen weights are implied.
