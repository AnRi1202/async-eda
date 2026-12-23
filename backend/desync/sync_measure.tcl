# Post-route timing and area of the synchronous reference.
foreach lib $::env(LIB) { read_liberty $lib }
read_db $::env(ODB)
read_sdc $::env(SDC)
read_spef $::env(SPEF)
set out $::env(OUT)
set f [open $out/summary.tsv w]
set area 0.0; set cells 0; set block [ord::get_db_block]
set dbu [expr {double([$block getDbUnitsPerMicron])}]
foreach inst [$block getInsts] {
    set m [$inst getMaster]
    if {[string match "CORE*" [$m getType]] && ![string match "CORE_SPACER" [$m getType]] && ![string match "CORE_WELLTAP" [$m getType]]} {
        set area [expr {$area + [$m getWidth] / $dbu * [$m getHeight] / $dbu}]; incr cells
    }
}
puts $f "area_um2\t$area\ncells\t$cells"
foreach side {max min} { puts $f "wns_$side\t[expr {[sta::worst_slack_cmd $side] * 1e9}]" }
close $f
write_sdf -include_typ $out/final.sdf
write_verilog $out/final.v
