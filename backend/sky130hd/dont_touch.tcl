# ORFS の PRE_SYNTH_TCL フック: click 制御と遅延線のセルを最適化から守る（決定メモ「SDC」④）。
# 名前は cells/sky130hd/*.v のインスタンス名（平坦化後 u_cK.u_fire, u_dIJ.stage[i].u_dly など）。
# dont_touch は odb に残るので、以後の工程（remove_buffers・repair_*・CTS）でも効く。
# phase FF（*.g.u_phase）は外す: CTS は click の網の FF をクロック木につなぎ替えるが、
# dont_touch のセルはつなぎ替えられず止まる（CTS-0137）。phase FF の CK 遅延は
# 要求経路の min_delay の始点（CLK）に入るので、木に入っても検査は崩れない。
set n 0
foreach pat {*.u_fire *.u_xin *.u_xack *.u_dly} {
    foreach inst [get_cells -quiet $pat] {
        set_dont_touch $inst
        incr n
    }
}
puts "dont_touch: $n instances (click/delay_line)"
