// The reset token is 1, followed by 1, 2, 3, ... modulo 2^16.
module fib16(input clk, rst_n, start, out_ack,
             output reg out_req, output reg [15:0] result, output step_enable);
    reg [15:0] next_value;
    assign step_enable = start && out_req == out_ack;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin result <= 1; next_value <= 1; out_req <= 1; end
        else if (step_enable) begin
            result <= next_value;
            next_value <= result + next_value;
            out_req <= ~out_req;
        end
endmodule
