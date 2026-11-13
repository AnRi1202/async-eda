# fifo4_async の手書き SDC（フェーズ 1）。考え方と書き方は examples/pipe3/pipe3_async.sdc と同じ。
# 段間に組合せ回路が無いので、データ経路は clk→Q と配線だけ（合成直後の見積もり 0.45 ns＋setup）。

set MARGIN 0.20
set D      0.60   ;# 各段間のデータ予算（ns）
set PERIOD 10.0

# ① click 出力ごとの擬似クロック
foreach k {0 1 2 3} {
    create_clock -name ck$k -period $PERIOD [get_pins u_c$k.u_fire/X]
}
set_propagated_clock [all_clocks]

foreach {i j} {0 1 1 2 2 3} {
    # ②' データ予算
    set_max_delay $D -from [get_clocks ck$i] -to [get_clocks ck$j]
    # ② 要求経路の下限（上流 phase FF の CLK → 下流 fire の入力 A。STA-1551 の警告は出るが検査される）
    set_min_delay [expr {$D * (1 + $MARGIN)}] \
        -from [get_pins u_c$i.g.u_phase/CLK] -to [get_pins u_c$j.u_fire/A]
}
