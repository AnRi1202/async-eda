# ORFS（OpenROAD-flow-scripts）用。/usr/bin/python3 backend/sky130hd/flow.py pipe3 で回す。
# パスはコンテナ内（リポジトリは /work）。
export DESIGN_NAME     = pipe3_async
export DESIGN_NICKNAME = pipe3_async
export PLATFORM        = sky130hd

export VERILOG_FILES = /work/cells/sky130hd/click_ctrl.v \
                       /work/cells/sky130hd/delay_line.v \
                       /work/examples/pipe3/pipe3_async.v
export SDC_FILE      = /work/examples/pipe3/pipe3_async.sdc
# 遅延線の段数（clkdlybuf4s25_1 は 1 段 0.23 ns）。手で決めた値（フェーズ 3 で [4] が決める）:
#   R1→R2: 3.20×1.2 = 3.84 ns ≥ phase clk→Q 0.50 + 0.23·N + XOR 0.13 → N12 = 15
#   R2→R3: 0.80×1.2 = 0.96 ns                                       → N23 = 2
export VERILOG_TOP_PARAMS = N12 15 N23 2
export PRE_SYNTH_TCL = /work/backend/sky130hd/dont_touch.tcl

export CORE_UTILIZATION = 30
export PLACE_DENSITY    = 0.60
