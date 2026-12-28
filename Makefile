SHELL := /bin/sh
PYTHON ?= python3
CMAKE ?= cmake
JOBS ?= 2
BLOOD ?= $(CURDIR)/.local/toolchain/blood
LLAMA_DIR ?= $(CURDIR)/.local/llama.cpp
MODEL ?= examples/cues.gguf
ifeq ($(shell uname -s),Darwin)
SO := dylib
PLATFORM := -DCMAKE_OSX_DEPLOYMENT_TARGET=15.0
else
SO := so
endif
export LD_LIBRARY_PATH := $(CURDIR)/build/lib:$(LD_LIBRARY_PATH)
export DYLD_LIBRARY_PATH := $(CURDIR)/build/lib:$(DYLD_LIBRARY_PATH)
export PYTHONDONTWRITEBYTECODE := 1

BENCH_GUARD ?= --reserve-gib 40 $(if $(filter Darwin,$(shell uname -s)),--min-free-percent 16)

.PHONY: all setup example native blood check test smoke listen replay baseline ollama clients js-clients go-clients audit bench compare compare-q4 control-q4 ranges verify-ranges sweep verify-sweep graphs
all: blood

setup:
	$(PYTHON) tools/toolchain.py
	$(PYTHON) tools/prepare.py

example: examples/cues.gguf

examples/cues.gguf:
	PYTHONPATH="$(LLAMA_DIR)/gguf-py" $(PYTHON) tools/train_cues.py

native:
	$(CMAKE) -S . -B build/cmake -DCMAKE_BUILD_TYPE=Release $(PLATFORM) -DLLAMA_DIR="$(LLAMA_DIR)"
	$(CMAKE) --build build/cmake --target convoy_native convoy_counters -j $(JOBS)
	mkdir -p build/lib src/lib
	cp build/cmake/lib/libconvoy_native.$(SO) build/cmake/lib/libconvoy_counters.$(SO) build/lib/
	cp build/cmake/lib/libconvoy_native.$(SO) src/lib/

blood: native
	$(PYTHON) tools/toolchain.py --check "$(BLOOD)"
	cd src && "$(BLOOD)" build convoy.main --release -o ../build/convoy

check:
	cd src && "$(BLOOD)" check && "$(BLOOD)" lint

test: check example
	cd src && "$(BLOOD)" test --engine vm
	$(PYTHON) tests/preflight.py
	$(PYTHON) tests/scheduling.py
	$(PYTHON) tests/server.py
	$(PYTHON) tests/replay.py
	$(PYTHON) tests/lookahead.py
	$(PYTHON) tests/draft_replay.py
	$(PYTHON) tests/extents.py
	$(PYTHON) tests/range_results.py
	$(PYTHON) tests/layout_results.py
	$(PYTHON) tests/order_results.py
	$(PYTHON) tests/storage.py
	$(PYTHON) tests/capacity.py
	$(PYTHON) tests/capacity_runner.py
	$(PYTHON) tests/evidence.py
	$(PYTHON) bench/sensitivity.py results/paired --check
	$(PYTHON) tests/benchmark.py
	$(PYTHON) tests/graph_evidence.py
	$(PYTHON) tests/control_results.py
	$(PYTHON) tests/sweep_replay.py
	$(PYTHON) bench/sweep_report.py results/trace/sweep.csv --out results/trace/SWEEP.md
	$(PYTHON) tests/sharing.py --check results/sharing/reads.json
	$(PYTHON) bench/witness.py results/sharing/reads.json --fetch 75 --out results/sharing/load75.svg

ifeq ($(MODEL),examples/cues.gguf)
smoke: example
endif

smoke:
	printf '%s\n' '{"model":"convoy","prompt":"France:","raw":true,"stream":false}' | ./convoy engine --model "$(MODEL)" --lanes 1

listen:
	./convoy serve --model "$(MODEL)" --lanes 4

clients:
	$(PYTHON) tests/clients.py

go-clients: example
	$(PYTHON) tests/go_sdk.py

js-clients: example
	$(PYTHON) tools/js_client.py
	$(PYTHON) tests/javascript.py

replay:
	$(PYTHON) bench/replay.py
	$(PYTHON) bench/lookahead.py --out results/trace/lookahead.csv
	$(PYTHON) bench/extents.py --out results/trace/extents.csv
	$(PYTHON) bench/draft_replay.py --out results/trace/draft-replay.csv
	$(PYTHON) bench/sweep_replay.py --out results/trace/sweep.csv
	$(PYTHON) bench/sweep_report.py results/trace/sweep.csv --out results/trace/SWEEP.md

baseline:
	$(PYTHON) bench/build_server.py --source "$(LLAMA_DIR)" -j $(JOBS)

ollama:
	$(PYTHON) bench/build_ollama.py

audit: example
	$(PYTHON) tests/parity.py
	$(PYTHON) tests/conversations.py
	$(PYTHON) tests/sharing.py --live

bench: example
	$(PYTHON) bench/measure.py build/runs/tuning.jsonl --with-ollama --calibrate --repeats 2
	$(PYTHON) bench/measure.py build/runs/main.jsonl --with-ollama --tuning build/runs/tuning.jsonl --repeats 2
	$(PYTHON) bench/report.py build/runs/main.jsonl --tuning build/runs/tuning.jsonl --out build/runs
	$(PYTHON) bench/chart.py build/runs

compare: RUN_DIR := build/runs/guarded
compare-q4: RUN_DIR := build/runs/q4
compare-q4: FORMAT_FLAG := --experts-q4
compare compare-q4: example
	$(PYTHON) bench/measure.py $(RUN_DIR)/tuning.jsonl $(FORMAT_FLAG) --with-ollama --range-tuning --calibrate --repeats 2 $(BENCH_GUARD)
	$(PYTHON) bench/measure.py $(RUN_DIR)/main.jsonl $(FORMAT_FLAG) --with-ollama --range-tuning --tuning $(RUN_DIR)/tuning.jsonl --repeats 4 $(BENCH_GUARD)
	$(PYTHON) bench/report.py $(RUN_DIR)/main.jsonl --tuning $(RUN_DIR)/tuning.jsonl --out $(RUN_DIR)
	$(PYTHON) bench/chart.py $(RUN_DIR)
	$(PYTHON) bench/sensitivity.py $(RUN_DIR)

verify-ranges: example
	$(CXX) -std=c++17 -O1 -Wall -Wextra -Werror tests/range_io.cpp -o build/range-test
	build/range-test
	$(PYTHON) tests/span_parity.py
	$(PYTHON) tests/quantized.py
	$(PYTHON) tests/clients.py --read-span 4
	$(PYTHON) tools/js_client.py
	$(PYTHON) tests/javascript.py --read-span 4

control-q4: example
	$(PYTHON) bench/q4_control.py build/runs/q4-control $(BENCH_GUARD)
	$(PYTHON) bench/control_report.py build/runs/q4-control

graphs: example
	$(PYTHON) tests/architectures.py $(BENCH_GUARD)

verify-sweep: example
	$(PYTHON) tests/span_parity.py --cache-layout planes --sweep-turns 32
	$(PYTHON) tests/quantized.py --cache-layout planes --sweep-turns 32
	$(PYTHON) tests/conversations.py --cache-layout planes --read-span 4 --sweep-turns 32
	$(PYTHON) tests/sharing.py --live --sweep-turns 32
	$(PYTHON) tests/clients.py --cache-layout planes --read-span 4 --sweep-turns 32
	$(PYTHON) tools/js_client.py
	$(PYTHON) tests/javascript.py --cache-layout planes --read-span 4 --sweep-turns 32

sweep: example
	$(PYTHON) bench/layouts.py build/runs/orders/disk --sweep-turns 32 --uncached $(BENCH_GUARD)
	$(PYTHON) bench/layouts.py build/runs/orders/cache --sweep-turns 32 --agents 1 4 8 12 16 $(BENCH_GUARD)

ranges: example
	$(PYTHON) bench/ranges.py build/runs/disk --uncached
	$(PYTHON) bench/range_report.py build/runs/disk
	$(PYTHON) bench/ranges.py build/runs/cache --agents 1 4 8 16
	$(PYTHON) bench/range_report.py build/runs/cache
