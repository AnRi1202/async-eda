create_clock -period 2.5 -name clk [get_ports clk]
set_propagated_clock [get_clocks clk]
set_input_delay -clock clk 0.10 [get_ports {a[*] b[*] in_req out_ack}]
