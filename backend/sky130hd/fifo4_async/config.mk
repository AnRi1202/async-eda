# ORFS 用。/usr/bin/python3 backend/sky130hd/flow.py fifo4 で回す。パスはコンテナ内（/work）。
export DESIGN_NAME     = fifo4_async
export DESIGN_NICKNAME = fifo4_async
export PLATFORM        = sky130hd

export VERILOG_FILES = /work/cells/sky130hd/click_ctrl.v \
                       /work/cells/sky130hd/delay_line.v \
                       /work/examples/fifo4/fifo4_async.v
export SDC_FILE      = /work/examples/fifo4/fifo4_async.sdc
export PRE_SYNTH_TCL = /work/backend/sky130hd/dont_touch.tcl

# 0.60×1.2 = 0.72 ns ≥ phase clk→Q 0.50 + 0.23·N + XOR 0.13 → ND = 1（既定値のまま）
export VERILOG_TOP_PARAMS = ND 1

export CORE_UTILIZATION = 30
export PLACE_DENSITY    = 0.60
