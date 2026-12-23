// Request delay line on gf180mcu_fd_sc_mcu9t5v0 in steps of about 0.18 ns (typical).
//
// N units become N/6 delay cells (1.07 ns, the densest delay per area) followed by N%6 clock buffers.
// A two-phase request alternates between rising and falling edges and the slower one sets the cycle
// time. With BALANCE the line is inverted half-way and again at the end, so that every edge crosses
// half of the cells rising and half of them falling. The delay cell is 30 % slower for falling edges, hence the balancing.
module delay_line #(
    parameter integer N  = 1,
    parameter integer BALANCE = 1,
    parameter         TD = 0
) (
    input  wire a,
    output wire y
);
    localparam integer Q = N / 6, C = Q + N % 6;        // delay cells, all cells
    localparam integer H = (Q > 1) ? (Q + 1) / 2 : 0;   // cells before the inversion
    wire [C-1:0] i, o;
    genvar k;
    generate
        for (k = 0; k < C; k = k + 1) begin : stage
            if (k < Q) begin : g
                gf180mcu_fd_sc_mcu9t5v0__dlyb_2 u_dly (.I(i[k]), .Z(o[k]));
            end else begin : g
                gf180mcu_fd_sc_mcu9t5v0__clkbuf_2 u_dly (.I(i[k]), .Z(o[k]));
            end
            if (k == 0) begin : first
                assign i[k] = a;
            end else if (!BALANCE || H == 0 || k != H) begin : link
                assign i[k] = o[k-1];
            end
        end
        if (BALANCE && H != 0) begin : balance
            gf180mcu_fd_sc_mcu9t5v0__clkinv_2 u_inv0 (.I(o[H-1]), .ZN(i[H]));
            gf180mcu_fd_sc_mcu9t5v0__clkinv_2 u_inv1 (.I(o[C-1]), .ZN(y));
        end else begin : straight
            assign y = o[C-1];
        end
    endgenerate
endmodule
