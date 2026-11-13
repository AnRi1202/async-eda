# 合成後ネットリストを OpenSTA（openroad 内蔵）で解析する。
#   openroad -exit backend/sky130hd/sta.tcl  （環境変数 NETLIST, TOP, SDC, LIB）
foreach lef $::env(LEFS) { read_lef $lef }
read_liberty $::env(LIB)
read_verilog $::env(NETLIST)
link_design  $::env(TOP)
read_sdc     $::env(SDC)

puts "==== check_setup"
check_setup -verbose -unconstrained_endpoints -loops -generated_clocks
puts "==== clocks"
report_clock_properties
puts "==== setup"
report_checks -path_delay max -group_path_count 5 -format full_clock_expanded -fields {slew cap}
puts "==== hold / min"
report_checks -path_delay min -group_path_count 5 -format full_clock_expanded
puts "==== violators"
report_check_types -violators -max_delay -min_delay
report_tns
report_wns
