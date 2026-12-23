# ORFS PRE_SYNTH_TCL hook: protect comparators, AND trees and delay lines.
# Phase registers stay free so that CTS can place them in their click tree.
set n 0
foreach pat {*.u_fire *.u_cmp *.u_and *.u_dly *.u_inv0 *.u_inv1} {
    foreach inst [get_cells -quiet $pat] { set_dont_touch $inst; incr n }
}
puts "dont_touch: $n control cells"
