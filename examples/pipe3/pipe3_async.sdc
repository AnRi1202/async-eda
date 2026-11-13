# pipe3_async の手書き SDC（フェーズ 1）。cells/sky130hd のセルで合成し平坦化したネットリスト用。
#
# 方針は決定メモ「SDC」①〜④。考え方:
#   領域 i→j のデータ予算を D_ij とし、
#     データ経路（R_i の FF → 組合せ回路 → R_j の FF）  ≤ D_ij            … ②'
#     要求経路（u_ci の phase → 遅延線 → u_cj の click）≥ D_ij·(1+MARGIN) … ②
#   を両方守れば束データの条件が D_ij を介して成り立つ（Stevens 2009 の形。
#   src: stevens-2009-rt-sdc-async09.txt:296-298）。
#   [4] 遅延合わせは D_ij を STA の実測に寄せ、遅延線の段数を決め直す。
#
# 名前: 平坦化後の click は u_cK.u_fire（AND）, u_cK.g.u_phase（phase FF）、
#       遅延線は u_dIJ.stage[i].u_dly（cells/sky130hd/*.v）。データ FF は自動名なのでクロックで指す。

set MARGIN 0.20
# 予算は sky130hd tt_025C_1v80 で合成直後に OpenSTA で測った値に少し足したもの
# （加算器 3.00+setup 0.09 ns、XOR 0.59+0.08 ns。build/sky130hd/pipe3/sta_syn.rpt）
set D12    3.20   ;# s1_a+s1_b の加算器の予算（ns）
set D23    0.80   ;# s2 の XOR の予算（ns）
set PERIOD 10.0   ;# 擬似クロックの周期。setup/hold の枠組みを作るためだけの値

# ① click 出力ごとの擬似クロック（全部同じ周期・同じ位相）
foreach k {1 2 3} {
    create_clock -name ck$k -period $PERIOD [get_pins u_c$k.u_fire/X]
}
set_propagated_clock [all_clocks]

# ②' データ予算: 領域間の setup を擬似クロックの周期でなく D_ij で縛る
set_max_delay $D12 -from [get_clocks ck1] -to [get_clocks ck2]
set_max_delay $D23 -from [get_clocks ck2] -to [get_clocks ck3]

# ② 要求経路の下限（2 相なので立上り・立下りの両方。min_delay は両方に掛かる）
#    始点は上流の phase FF の CLK（Q は OpenSTA が始点と認めない: STA-1554）。
#    終点は下流 fire の入力 A（出力 X はクロック定義点なので終点にならない: STA-1551）。
#    A も「有効な終点でない」と STA-1551 の警告が出るが、OpenSTA は internal path endpoint
#    として検査する（path group "path delay"）。AND の遅延の分だけ厳しい側に倒れる。
set_min_delay [expr {$D12 * (1 + $MARGIN)}] \
    -from [get_pins u_c1.g.u_phase/CLK] -to [get_pins u_c2.u_fire/A]
set_min_delay [expr {$D23 * (1 + $MARGIN)}] \
    -from [get_pins u_c2.g.u_phase/CLK] -to [get_pins u_c3.u_fire/A]

# hold: 擬似クロックは同じ周期・同じ位相なので、ck1→ck2 の hold は同時刻の端で検査される。
#       実物では R2 の取り込みの後、ack（u_c2 の phase → u_c1 の XNOR → fire）を経てから
#       R1 が次の値を出すので、この検査は ack 経路の遅延の分だけ厳しい側に倒れる。

# 同じ段の中の帰還（phase → XOR/XNOR → AND → phase）と、段をまたぐ ack・req は
# データとして検査しない。クロックの定義点（u_cK.u_fire/X）で切れる。

# ④ 制御と遅延線を最適化から守る（src: stevens-2009-rt-sdc-async09.txt:288）は SDC に書かず、
#    backend/sky130hd/dont_touch.tcl（ORFS の PRE_SYNTH_TCL）で付ける。
#    ORFS の合成段は SDC を Yosys 側でも読むので、OpenROAD 固有のコマンドを置かない。

# 環境との境界（in_req/a/b, out_req/out_ack/y）は縛らない。
# 送り手は a/b を置いてから in_req を返す、と環境側の約束にしている（tb_pipe3.v）。
