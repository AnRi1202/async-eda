# ORFS PRE_SYNTH_TCL hook: protect comparators, AND trees and delay lines.
# Phase registers stay free so that CTS can place them in their click tree.
set n 0
foreach pat {*.u_fire *.u_cmp *.u_and *.u_dly *.u_inv0 *.u_inv1} {
    foreach inst [get_cells -quiet $pat] {
        # rst_n is a wide net: OpenROAD must be able to buffer in front of all of its loads (RSZ-3006).
        if {[string match "u_dly_go*stage?0?*" [get_full_name $inst]]} { continue }
        set_dont_touch $inst
        incr n
    }
}
puts "dont_touch: $n control cells"
