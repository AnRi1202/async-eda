// Same transaction engine, with either ordinary register enables or a physical ICG.
module gcd_transaction_sync #(parameter GATE_CLOCK = 0)
    (input clk, rst_n, in_req, out_ack, input [3:0] a,b,
     output in_ack,out_req, output [3:0] result);
    wire step_clk, enable;
    generate
        if (GATE_CLOCK) begin : gated
            sky130_fd_sc_hd__dlclkp_1 icg (.CLK(clk), .GATE(enable), .GCLK(step_clk));
        end else begin
            assign step_clk = clk;
        end
    endgenerate
    gcd_transaction #(.CLOCK_ENABLE(!GATE_CLOCK)) state_machine (
        .clk(step_clk), .rst_n(rst_n), .in_req(in_req), .in_ack(in_ack), .out_req(out_req),
        .out_ack(out_ack), .a(a), .b(b), .result(result), .step_enable(enable));
endmodule
