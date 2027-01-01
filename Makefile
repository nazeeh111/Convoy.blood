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

.PHONY: all setup example native blood check test test-release doctor check-feedback evidence explore smoke probe listen replay baseline branches ollama clients js-clients go-clients audit bench compare compare-q4 compare-chat audit-swatch compare-swatch compare-runtime compare-language control-q4 ranges verify-ranges sweep verify-sweep graphs neon-bench neon-check
all: blood

setup:
	"$(PYTHON)" tools/toolchain.py
	"$(PYTHON)" tools/prepare.py

example: examples/cues.gguf

examples/cues.gguf:
	PYTHONPATH="$(LLAMA_DIR)/gguf-py" "$(PYTHON)" tools/train_cues.py

native:
	"$(CMAKE)" -S . -B build/cmake -DCMAKE_BUILD_TYPE=Release $(PLATFORM) -DLLAMA_DIR="$(LLAMA_DIR)"
	"$(CMAKE)" --build build/cmake --target convoy_native convoy_counters -j $(JOBS)
	mkdir -p build/lib src/lib
	cp build/cmake/lib/libconvoy_native.$(SO) build/cmake/lib/libconvoy_counters.$(SO) build/lib/
	cp build/cmake/lib/libconvoy_native.$(SO) src/lib/

blood: native
	"$(PYTHON)" tools/toolchain.py --check "$(BLOOD)"
	cd src && "$(BLOOD)" build convoy.main --release -o ../build/convoy

doctor:
	./convoy doctor --model "$(MODEL)"

test-release:
	"$(PYTHON)" -B -E -S tools/test_release.py --blood "$(BLOOD)"

check-feedback:
	"$(PYTHON)" -B -E -S tests/adaptive.py
	"$(PYTHON)" -B -E -S tests/diagnostics.py
	"$(PYTHON)" -B -E -S tests/feedback_replay.py
	"$(PYTHON)" -B -E -S tests/feedback_decisions.py
	"$(PYTHON)" -B -E -S tests/ready_replay.py
	"$(PYTHON)" -B -E -S tests/route_lab.py
	"$(PYTHON)" -B -E -S tests/decision_examples.py
	"$(PYTHON)" -B -E -S tests/decision_graphs.py
	"$(PYTHON)" -B -E -S tests/audit_input.py
	"$(PYTHON)" -B -E -S tests/ragged.py
	"$(PYTHON)" -B -E -S tests/prompt_replay.py --compiled
	"$(PYTHON)" -B -E -S tests/trace_sources.py
	"$(PYTHON)" -B -E -S tests/selection_replay.py
	"$(PYTHON)" -B -E -S tests/recorded_routes.py
	"$(PYTHON)" -B -E -S tests/pair_proof.py --compiled
	"$(PYTHON)" -B -E -S tests/pair_receipts.py
	"$(PYTHON)" -B -E -S tests/lifetime_paths.py
	"$(PYTHON)" -B -E -S tests/load_limits.py --compiled
	"$(PYTHON)" -B -E -S tests/slot_page.py
	"$(PYTHON)" -B -E -S tests/controller.py
	"$(PYTHON)" -B -E -S tests/deadline.py
	"$(PYTHON)" -B -E -S tests/cache_bound.py
	"$(PYTHON)" -B -E -S tests/wave_optimum.py
	"$(PYTHON)" -B -E -S bench/wave_oracle.py --check results/trace
	"$(PYTHON)" -B -E -S tests/service_model.py
	"$(PYTHON)" -B -E -S tests/mixed_results.py
	"$(PYTHON)" -B -E -S tests/task_delays.py
	"$(PYTHON)" -B -E -S tests/live_feedback.py --check results/graphs/live-feedback.json
	"$(PYTHON)" -B -E -S tests/live_feedback.py --check results/graphs/filtered-feedback.json
	"$(PYTHON)" -B -E -S tests/live_feedback.py --check results/graphs/deadline-feedback.json
	"$(PYTHON)" -B -E -S tests/live_feedback.py --check results/graphs/ready-feedback.json
	"$(PYTHON)" -B -E -S tests/adaptive_churn.py --check results/graphs/adaptive-churn.json
	"$(PYTHON)" -B -E -S tests/adaptive_churn.py --check results/graphs/uncached-churn.json
	"$(PYTHON)" -B -E -S tests/adaptive_churn.py --check results/graphs/ready-adaptive-churn.json
	"$(PYTHON)" -B -E -S tests/adaptive_churn.py --check results/graphs/ready-uncached-churn.json

check:
	cd src && "$(BLOOD)" check && "$(BLOOD)" lint

evidence:
	"$(PYTHON)" -B -E -S tests/offline.py

explore:
	"$(PYTHON)" -B -E -S bench/explore.py --check --out results/explore.html
	"$(PYTHON)" -B -E -S tests/explore.py results/explore.html
	node tests/explore.mjs results/explore.html
	node tests/mixed_view.mjs results/adaptive/first
	node tests/mixed_view.mjs results/adaptive/filtered
	node tests/mixed_view.mjs results/adaptive/deadline
	node tests/mixed_view.mjs results/adaptive/ready
	node tests/slot_page.mjs

test: check example evidence
	cd src && "$(BLOOD)" test --engine vm
	"$(PYTHON)" tests/preflight.py
	"$(PYTHON)" tests/scheduling.py
	"$(PYTHON)" tests/server.py

ifeq ($(MODEL),examples/cues.gguf)
smoke: example
endif

smoke:
	printf '%s\n' '{"model":"convoy","prompt":"France:","raw":true,"stream":false}' | ./convoy engine --model "$(MODEL)" --lanes 1

probe: example
	"$(PYTHON)" -B -E -S bench/probe.py --model examples/cues.gguf --workload cues --agents 16

listen:
	./convoy serve --model "$(MODEL)" --lanes 4

clients:
	"$(PYTHON)" tests/clients.py

go-clients: example
	"$(PYTHON)" tests/go_sdk.py

js-clients: example
	"$(PYTHON)" tools/js_client.py
	"$(PYTHON)" tests/javascript.py

replay:
	"$(PYTHON)" bench/replay.py
	"$(PYTHON)" bench/lookahead.py --out results/trace/lookahead.csv
	"$(PYTHON)" bench/extents.py --out results/trace/extents.csv
	"$(PYTHON)" bench/draft_replay.py --out results/trace/draft-replay.csv
	"$(PYTHON)" bench/sweep_replay.py --out results/trace/sweep.csv
	"$(PYTHON)" bench/sweep_report.py results/trace/sweep.csv --out results/trace/SWEEP.md
	"$(PYTHON)" bench/meeting_bound.py --out results/trace/meetings.csv
	"$(PYTHON)" bench/pair_ceiling.py --out results/trace/pairs.csv
	"$(PYTHON)" bench/meeting_report.py results/trace
	"$(PYTHON)" bench/retention.py
	"$(PYTHON)" bench/retention_report.py
	"$(PYTHON)" bench/retention.py --diagnostic
	"$(PYTHON)" bench/retention_report.py --diagnostic
	"$(PYTHON)" bench/holdout.py
	"$(PYTHON)" bench/holdout_report.py
	"$(PYTHON)" bench/shadow.py --out results/trace/shadow.csv
	"$(PYTHON)" bench/shadow_report.py results/trace
	"$(PYTHON)" bench/shadow_figure.py results/trace/shadow.svg

baseline:
	"$(PYTHON)" bench/build_server.py --source "$(LLAMA_DIR)" -j $(JOBS)

branches:
	"$(PYTHON)" bench/build_server.py --source "$(LLAMA_DIR)" --reuse --branches-only

ollama:
	"$(PYTHON)" bench/build_ollama.py

audit: example
	"$(PYTHON)" tests/parity.py
	"$(PYTHON)" tests/conversations.py
	"$(PYTHON)" tests/sharing.py --live
	"$(PYTHON)" tests/churn.py
	"$(PYTHON)" tests/prefill.py
	"$(PYTHON)" tests/templates.py

bench: example
	"$(PYTHON)" bench/measure.py build/runs/tuning.jsonl --with-ollama --calibrate --repeats 2 $(BENCH_GUARD)
	"$(PYTHON)" bench/measure.py build/runs/main.jsonl --with-ollama --tuning build/runs/tuning.jsonl --repeats 2 $(BENCH_GUARD)
	"$(PYTHON)" bench/report.py build/runs/main.jsonl --tuning build/runs/tuning.jsonl --out build/runs
	"$(PYTHON)" bench/chart.py build/runs

SWATCH_RECORD ?= results/swatch/recall.json
SWATCH_OUTPUT ?= build/runs/swatch
SWATCH_ENV := OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1

audit-swatch:
	mkdir -p build/runs
	$(SWATCH_ENV) "$(PYTHON)" tests/recall.py --out build/runs/swatch-local.json $(BENCH_GUARD)

compare-swatch:
	"$(PYTHON)" -B -E -S tests/recall.py --check "$(SWATCH_RECORD)"
	"$(PYTHON)" -B -E -S tests/swatch_plan.py
	$(SWATCH_ENV) "$(PYTHON)" bench/swatch_runs.py "$(SWATCH_OUTPUT)" --record "$(SWATCH_RECORD)" $(BENCH_GUARD)
	"$(PYTHON)" -B -E -S bench/swatch_report.py "$(SWATCH_OUTPUT)" --record "$(SWATCH_RECORD)"
	"$(PYTHON)" -B -E -S bench/effect_plot.py "$(SWATCH_OUTPUT)" --base

LANGUAGE_OUTPUT ?= build/runs/language
LANGUAGE_FLAGS ?=

compare-language:
	PYTHONPATH="$(LLAMA_DIR)/gguf-py" $(SWATCH_ENV) "$(PYTHON)" -B bench/text_study.py "$(LANGUAGE_OUTPUT)" $(BENCH_GUARD) $(LANGUAGE_FLAGS)

RUNTIME_OUTPUT ?= build/runs/runtime

compare-runtime:
	"$(PYTHON)" -B -E -S tests/runtime_plan.py
	$(SWATCH_ENV) "$(PYTHON)" bench/runtime_matrix.py "$(RUNTIME_OUTPUT)" $(BENCH_GUARD)
	"$(PYTHON)" -B -E -S bench/runtime_report.py "$(RUNTIME_OUTPUT)"
	"$(PYTHON)" -B -E -S bench/consumer_bounds.py "$(RUNTIME_OUTPUT)" --kernel
	"$(PYTHON)" -B -E -S bench/effect_plot.py "$(RUNTIME_OUTPUT)"

compare: RUN_DIR := build/runs/guarded
compare-q4: RUN_DIR := build/runs/q4
compare-q4: FORMAT_FLAG := --experts-q4
compare-chat: RUN_DIR := build/runs/chat
compare-chat: FORMAT_FLAG := --chat
compare compare-q4 compare-chat: example
	"$(PYTHON)" bench/measure.py $(RUN_DIR)/tuning.jsonl $(FORMAT_FLAG) --with-ollama --range-tuning --calibrate --repeats 2 $(BENCH_GUARD)
	"$(PYTHON)" bench/measure.py $(RUN_DIR)/main.jsonl $(FORMAT_FLAG) --with-ollama --range-tuning --tuning $(RUN_DIR)/tuning.jsonl --repeats 4 $(BENCH_GUARD)
	"$(PYTHON)" bench/report.py $(RUN_DIR)/main.jsonl --tuning $(RUN_DIR)/tuning.jsonl --out $(RUN_DIR)
	"$(PYTHON)" bench/chart.py $(RUN_DIR)
	"$(PYTHON)" bench/sensitivity.py $(RUN_DIR)
	"$(PYTHON)" bench/calibration.py $(RUN_DIR)

verify-ranges: example
	$(CXX) -std=c++17 -O1 -Wall -Wextra -Werror tests/range_io.cpp -o build/range-test
	build/range-test
	"$(PYTHON)" tests/span_parity.py
	"$(PYTHON)" tests/quantized.py
	"$(PYTHON)" tests/clients.py --read-span 4
	"$(PYTHON)" tools/js_client.py
	"$(PYTHON)" tests/javascript.py --read-span 4

control-q4: example
	"$(PYTHON)" bench/q4_control.py build/runs/q4-control $(BENCH_GUARD)
	"$(PYTHON)" bench/control_report.py build/runs/q4-control

neon-bench:
	"$(PYTHON)" bench/neon.py build/runs/neon --measure $(BENCH_GUARD)
	"$(PYTHON)" -B -E -S tests/neon.py build/runs/neon

neon-check: example
	"$(PYTHON)" -B -E -S tests/neon.py --live
	"$(PYTHON)" tests/architectures.py --f32-neon $(BENCH_GUARD)

graphs: example
	"$(PYTHON)" tests/writer.py
	"$(PYTHON)" tests/architectures.py $(BENCH_GUARD)

verify-sweep: example
	"$(PYTHON)" tests/span_parity.py --cache-layout planes --sweep-turns 32
	"$(PYTHON)" tests/quantized.py --cache-layout planes --sweep-turns 32
	"$(PYTHON)" tests/conversations.py --cache-layout planes --read-span 4 --sweep-turns 32
	"$(PYTHON)" tests/sharing.py --live --sweep-turns 32
	"$(PYTHON)" tests/clients.py --cache-layout planes --read-span 4 --sweep-turns 32
	"$(PYTHON)" tools/js_client.py
	"$(PYTHON)" tests/javascript.py --cache-layout planes --read-span 4 --sweep-turns 32

sweep: example
	"$(PYTHON)" bench/layouts.py build/runs/orders/disk --sweep-turns 32 --uncached $(BENCH_GUARD)
	"$(PYTHON)" bench/layouts.py build/runs/orders/cache --sweep-turns 32 --agents 1 4 8 12 16 $(BENCH_GUARD)

ranges: example
	"$(PYTHON)" bench/ranges.py build/runs/disk --uncached $(BENCH_GUARD)
	"$(PYTHON)" bench/range_report.py build/runs/disk
	"$(PYTHON)" bench/ranges.py build/runs/cache --agents 1 4 8 16 $(BENCH_GUARD)
	"$(PYTHON)" bench/range_report.py build/runs/cache
