// click_node on gf180mcu_fd_sc_mcu9t5v0. See ../click_node.v for the function.
// The click gate exists twice: u_fire clocks the phase flip-flop, u_tree the registers of the region.
// An acknowledge then does not wait for the insertion delay of the click tree.
// The backend refers to u_fire and u_tree (clock roots), g.u_phase, *.u_cmp and *.u_and by name.
module click_node #(
    parameter integer N = 1, E = 0,
    parameter [N-1:0] EQ = 0,
    parameter TG = 0, TCQ = 0
) (
    input  wire rst_n,
    input  wire [N-1:0] peer,
    input  wire [(E > 0 ? E : 1)-1:0] en,
    output wire phase,
    output wire click
);
    localparam integer L = (N + E > 1) ? N + E : 2;
    wire phase_n, fire;
    // Heap-shaped AND tree: leaves t[L..2L-1], root t[1].
    wire [2*L-1:0] t;
    genvar i;
    generate
        for (i = 0; i < N; i = i + 1) begin : c
            if (EQ[i]) begin : e
                gf180mcu_fd_sc_mcu9t5v0__xnor2_2 u_cmp (.A1(peer[i]), .A2(phase), .ZN(t[L+i]));
            end else begin : e
                gf180mcu_fd_sc_mcu9t5v0__xor2_2  u_cmp (.A1(peer[i]), .A2(phase), .Z(t[L+i]));
            end
        end
        for (i = 0; i < E; i = i + 1) begin : q
            assign t[L+N+i] = en[i];
        end
        if (N + E == 1) begin : one
            assign t[3] = t[2];
        end
        for (i = 2; i < L; i = i + 1) begin : a
            gf180mcu_fd_sc_mcu9t5v0__and2_2 u_and (.A1(t[2*i]), .A2(t[2*i+1]), .Z(t[i]));
        end
        if (1) begin : g
            gf180mcu_fd_sc_mcu9t5v0__inv_2 u_inv (.I(phase), .ZN(phase_n));
            gf180mcu_fd_sc_mcu9t5v0__dffrnq_2 u_phase (.CLK(fire), .D(phase_n), .RN(rst_n), .Q(phase));
        end
    endgenerate
    gf180mcu_fd_sc_mcu9t5v0__and2_2 u_fire (.A1(t[2]), .A2(t[3]), .Z(fire));
    gf180mcu_fd_sc_mcu9t5v0__and2_2 u_tree (.A1(t[2]), .A2(t[3]), .Z(click));
endmodule
