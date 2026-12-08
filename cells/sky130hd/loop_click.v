module loop_click #(parameter MATCH = 0)
    (input rst_n, peer, enable, output phase, click);
    wire pending, phase_n;
    generate
        if (MATCH) begin : cmp
            sky130_fd_sc_hd__xnor2_1 u_xin (.A(peer), .B(phase), .Y(pending));
        end else begin : cmp
            sky130_fd_sc_hd__xor2_1 u_xin (.A(peer), .B(phase), .X(pending));
        end
        if (1) begin : g
            sky130_fd_sc_hd__dfrbp_1 u_phase (.CLK(click), .D(phase_n), .RESET_B(rst_n),
                                             .Q(phase), .Q_N(phase_n));
        end
    endgenerate
    sky130_fd_sc_hd__and2_1 u_fire (.A(pending), .B(enable), .X(click));
endmodule
