# Measure a routed (or synthesised) design with OpenSTA for the marked-graph checker.
#   LIB, ODB, SPEF (optional), SDC, PLAN (query list written by flow.py), OUT
# All arrival times count from the rising click output of the launching node.
foreach lib $::env(LIB) { read_liberty $lib }
read_db $::env(ODB)
set out $::env(OUT)
if {[info exists ::env(NETLIST)]} { write_verilog $out/final.v }

# Controllers form structural loops (click -> phase -> comparator -> click). The timer cuts
# each loop at an edge of its own choice, whatever set_disable_timing says, and the delay of
# that edge is lost: request paths vanish and SDF entries become zero. Split every click gate
# in this session instead. u_fire (u_tree) keeps the input pins and their wires; u_root (u_troot) drives the
# click net with the same cell. flow.py makes the matching change in the SPEF.
set block [ord::get_db_block]
set net [odb::dbNet_create $block aeda_root]
set port [odb::dbBTerm_create $net aeda_root]
$port setIoType INPUT
foreach root [$block getInsts] {
    set name [$root getName]
    if {![string match "u_ctl_*u_fire" $name] && ![string match "u_ctl_*u_tree" $name]} { continue }
    $root setDoNotTouch 0
    $root rename [string map {u_fire u_root u_tree u_troot} $name]
    set probe [odb::dbInst_create $block [$root getMaster] $name]
    foreach it [$root getITerms] {
        set pin [[$it getMTerm] getName]
        if {[$it isInputSignal]} {
            set n [$it getNet]
            $it disconnect
            $it connect $net
            [$probe findITerm $pin] connect $n
        }
    }
}
read_sdc $::env(SDC)
if {[info exists ::env(SPEF)]} {
    read_spef $::env(SPEF)
} elseif {[info exists ::env(PLACED)]} {
    source $::env(PLACED)
    estimate_parasitics -placement
}
source $::env(PLAN)
with_output_to_variable disabled { report_disabled_edges }
if {[regexp -line {^.*loop$} $disabled hit]} { error "timing loop outside the click gates: $hit" }
set T $::env(PERIOD)

proc arrival {pe} { return [get_property [lindex [get_property $pe points] end] arrival] }
set f [open $out/data.tsv w]
puts $f "src\tdst\trequired\thold_need\tarrival"
foreach d $deps {
    lassign $d i j from to
    # setup slack = T + capture latency - setup - arrival, so T - slack is the separation needed.
    set req ""; set arr ""
    foreach pe [find_timing_paths {*}$from {*}$to -path_delay max -group_path_count 1] {
        set v [expr {$T - [get_property $pe slack]}]
        if {$req eq "" || $v > $req} { set req $v; set arr [arrival $pe] }
    }
    set hold ""
    foreach pe [find_timing_paths {*}$from {*}$to -path_delay min -group_path_count 1] {
        set v [expr {-[get_property $pe slack]}]
        if {$hold eq "" || $v > $hold} { set hold $v }
    }
    puts $f "$i\t$j\t$req\t$hold\t$arr"
}
close $f
read_sdc $::env(SDC).arcs
with_output_to_variable disabled { report_disabled_edges }
if {[regexp -line {^.*loop$} $disabled hit]} { error "timing loop outside the click gates: $hit" }
set f [open $out/arcs.tsv w]
puts $f "index\tmin\tmax"
foreach a $arcs {
    lassign $a index path
    set lo ""; set hi ""
    foreach pe [find_timing_paths {*}$path -path_delay min -group_path_count 1] {
        set v [arrival $pe]; if {$lo eq "" || $v < $lo} { set lo $v }
    }
    foreach pe [find_timing_paths {*}$path -path_delay max -group_path_count 1] {
        set v [arrival $pe]; if {$hi eq "" || $v > $hi} { set hi $v }
    }
    puts $f "$index\t$lo\t$hi"
}
close $f
set f [open $out/summary.tsv w]
set area 0.0; set ctl 0.0; set dly 0.0; set cells 0; set block [ord::get_db_block]
set dbu [expr {double([$block getDbUnitsPerMicron])}]
foreach inst [$block getInsts] {
    set m [$inst getMaster]
    if {[string match "*u_root" [$inst getName]]} { continue }
    if {[string match "CORE*" [$m getType]] && ![string match "CORE_SPACER" [$m getType]] && ![string match "CORE_WELLTAP" [$m getType]]} {
        set a [expr {[$m getWidth] / $dbu * [$m getHeight] / $dbu}]
        set area [expr {$area + $a}]; incr cells
        set n [$inst getName]
        if {[regexp {u_dly_} $n]} { set dly [expr {$dly + $a}] } elseif {[regexp {u_ctl_} $n]} { set ctl [expr {$ctl + $a}] }
    }
}
puts $f "area_um2\t$area\ncontrol_um2\t$ctl\ndelay_um2\t$dly\ncells\t$cells"
foreach side {max min} { puts $f "wns_$side\t[expr {[sta::worst_slack_cmd $side] * 1e9}]" }
close $f
write_sdf -include_typ $out/cut.sdf
