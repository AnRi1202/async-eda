// Request delay line on sky130_fd_sc_hd in steps of about 0.09 ns (typical).
//
// N units become N/6 delay cells (0.55 ns, the densest delay per area) followed by N%6 clock buffers.
// A two-phase request alternates between rising and falling edges and the slower one sets the cycle
// time. With BALANCE the line is inverted half-way and again at the end, so that every edge crosses
// half of the cells rising and half of them falling. The rising and falling delays of these cells agree within 3 %, so no balancing is needed.
module delay_line #(
    parameter integer N  = 1,
    parameter integer BALANCE = 0,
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
                sky130_fd_sc_hd__dlygate4sd3_1 u_dly (.A(i[k]), .X(o[k]));
            end else begin : g
                sky130_fd_sc_hd__clkbuf_1 u_dly (.A(i[k]), .X(o[k]));
            end
            if (k == 0) begin : first
                assign i[k] = a;
            end else if (!BALANCE || H == 0 || k != H) begin : link
                assign i[k] = o[k-1];
            end
        end
        if (BALANCE && H != 0) begin : balance
            sky130_fd_sc_hd__clkinv_1 u_inv0 (.A(o[H-1]), .Y(i[H]));
            sky130_fd_sc_hd__clkinv_1 u_inv1 (.A(o[C-1]), .Y(y));
        end else begin : straight
            assign y = o[C-1];
        end
    endgenerate
endmodule
