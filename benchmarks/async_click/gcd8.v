// The external GCD accepts two eight-bit operands.
module gcd8(input clk, rst_n, in_req, out_ack, input [7:0] a,b,
            output in_ack, out_req, output [7:0] result, output step_enable);
    gcd_transaction #(.WIDTH(8)) engine(.*);
endmodule
