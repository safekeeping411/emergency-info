#!/usr/bin/env bash
# embed-start.sh: run by emergency-info-embed.service. Starts the small "meaning" model that the Ask a
# question page uses to sort the passages it found (docs/ai-assistant.md stage B, DEV A1 2026-12-08):
# llama.cpp's llama-server with the bge-small-en-v1.5 embedding model, on localhost only; nginx passes
# POST /embed/v1/embeddings to it. Nothing is written to disk.
#
# Picks the program for this processor: llama-server-avx2 when the processor has AVX2 and FMA (2013 and
# newer), else llama-server-base (any x86-64). Without the programs or the model (a build made with
# build-mint.sh --no-embed) it just exits, and the Ask page keeps its keyword order.
#
#   embed-start.sh           start the server (what the service runs)
#   embed-start.sh --print   print the command it would run, start nothing (tests)
set -euo pipefail
LLAMA="${INFO_PREPPER_LLAMA:-/opt/llama}"
CPUINFO="${INFO_PREPPER_CPUINFO:-/proc/cpuinfo}"
PORT=8081

model="$LLAMA/models/embed.gguf"
if [ ! -s "$model" ] || [ ! -x "$LLAMA/llama-server-base" ]; then
    echo "emergency-info: no meaning model in $LLAMA; the Ask a question page keeps its keyword order"
    exit 0
fi

program="$LLAMA/llama-server-base"
flags=$(grep -m1 '^flags' "$CPUINFO" 2>/dev/null || true)
if [ -x "$LLAMA/llama-server-avx2" ] && grep -qw avx2 <<<"$flags" && grep -qw fma <<<"$flags"; then
    program="$LLAMA/llama-server-avx2"
fi

# Every processor core, at most 4 (DEV 2026-12-13: all cores, half before; the cap of 4 is a [GUESS]:
# one short question at a time gains little past 4, and Kiwix and the browser share the cores).
cores=$(nproc 2>/dev/null || echo 2)
threads=$cores
[ "$threads" -ge 1 ] || threads=1
[ "$threads" -le 4 ] || threads=4

# One question at a time (the page sends the question and its passages in one request); room for about
# 20 passages of 80 words. [GUESS: sizes not yet measured on a laptop]
cmd=("$program" --model "$model" --embeddings --host 127.0.0.1 --port "$PORT"
     --threads "$threads" --ctx-size 8192 --batch-size 8192 --ubatch-size 512 --parallel 1 --no-webui)

if [ "${1:-}" = "--print" ]; then
    printf '%s\n' "${cmd[*]}"
    exit 0
fi
exec "${cmd[@]}"
