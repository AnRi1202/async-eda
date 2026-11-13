# ORFS の配線後（6_final.odb＋SPEF）を OpenSTA で解析し、領域対ごとの束データの余裕を出す。
#   環境変数: RESULTS（ORFS の results/.../base）, OUT（出力ディレクトリ）,
#             PAIRS（"i:j:D_ij" をカンマ区切り。D_ij は SDC の set_max_delay の予算と同じ値）
read_liberty $::env(LIB)
read_db   $::env(RESULTS)/6_final.odb
read_sdc  $::env(RESULTS)/6_final.sdc
read_spef $::env(RESULTS)/6_final.spef
set out $::env(OUT)
file mkdir $out

# path end には arrival が無いので、経路の最後の点の arrival を使う
proc end_arrival {pe} {
    return [get_property [lindex [get_property $pe points] end] arrival]
}
proc min_arrival {args} {
    set best ""
    foreach pe [find_timing_paths {*}$args -path_delay min -group_path_count 1] {
        set a [end_arrival $pe]
        if {$best eq "" || $a < $best} { set best $a }
    }
    return $best
}

# 時刻の原点はどれも上流の click 出力（u_ci.u_fire/X）の立上り。
#   data   = launch 側 CK 遅延 + clk→Q + 組合せ回路（データ経路の最大到着）
#   cap    = capture 側 CK 遅延 − setup（= required − D_ij。set_max_delay の required から逆算）
#   req    = phase の CK 遅延 + clk→Q + 遅延線 + XOR（u_cj.u_fire/A への最小到着、立上り・立下り別）
#   条件   req + cap ≥ data（AND の遅延は足さない＝厳しい側）
#   margin = (req + cap) / data − 1
set f [open $out/bundling.tsv w]
puts $f "pair\tdata_max\tcap_minus_setup\treq_min_rise\treq_min_fall\tslack\tmargin"
foreach item [split $::env(PAIRS) ,] {
    lassign [split $item :] i j D
    set dp [find_timing_paths -from [get_clocks ck$i] -to [get_clocks ck$j] -path_delay max -group_path_count 1]
    set data [end_arrival $dp]
    # setup の slack = required − arrival
    set cap  [expr {$data + [get_property $dp slack] - $D}]
    set from [get_pins u_c$i.g.u_phase/CLK]
    set to   [get_pins u_c$j.u_fire/A]
    set rr [min_arrival -from $from -rise_to $to]
    set rf [min_arrival -from $from -fall_to $to]
    set req [expr {min($rr, $rf)}]
    puts $f [format "%s->%s\t%.3f\t%.3f\t%.3f\t%.3f\t%.3f\t%.1f%%" $i $j $data $cap $rr $rf \
        [expr {$req + $cap - $data}] [expr {100.0 * (($req + $cap) / $data - 1)}]]
}
close $f

report_checks -path_delay max -group_path_count 3 -format full_clock_expanded > $out/post_route_sta.rpt
report_checks -path_delay min -group_path_count 3 -format full_clock_expanded >> $out/post_route_sta.rpt
# min 側（hold と要求経路の set_min_delay）は report_check_types -violators や
# report_tns の既定（max 側）には出ないので、両側を明示して要約に書く
report_check_types -violators >> $out/post_route_sta.rpt
foreach side {max min} {
    report_tns -$side >> $out/post_route_sta.rpt
    report_worst_slack -$side >> $out/post_route_sta.rpt
}
set f [open $out/sta_summary.tsv w]
puts $f "side\tworst_slack_ns"
foreach side {max min} {
    puts $f [format "%s\t%.3f" $side [expr {[sta::worst_slack_cmd $side] * 1e9}]]
}
close $f
# typ を書かないと (min::max) になり、iverilog（既定で typ を使う）では遅延 0 になる
write_sdf -include_typ $out/final.sdf
write_verilog $out/final.v
