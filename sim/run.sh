#!/usr/bin/env bash
# Self-checking RTL simulations of the hand-written benchmark designs (needs Icarus Verilog).
set -euo pipefail
cd "$(dirname "$0")/.."
out=$(mktemp -d)
iverilog -g2005 -o "$out/sorter.vvp" sim/tb_sorter8.v designs/sorter8/sorter8.v
iverilog -g2005 -o "$out/crc.vvp" sim/tb_crc32.v designs/crc32/crc32.v
iverilog -g2005 -o "$out/arith.vvp" sim/tb_arith.v designs/{alu32,mult16,mac16,gcd32}/*.v
iverilog -g2005 -o "$out/ffu.vvp" sim/tb_fifo_fir_uart.v designs/{fifo,fir8,uart}/*.v
for t in sorter crc arith ffu; do vvp -n "$out/$t.vvp" | grep -E "errors=|crc32"; done
