// Synchronous transaction engine. A free-running clock advances the state when
// step_enable is high. The ICG implementation supplies only enabled edges.
module gcd_transaction #(parameter CLOCK_ENABLE = 1, WIDTH = 4) (input clk, rst_n, in_req, out_ack, input [WIDTH-1:0] a, b,
                       output reg in_ack, out_req, output reg [WIDTH-1:0] result,
                       output step_enable);
    reg [WIDTH-1:0] x, y;
    reg busy;
    assign step_enable = busy || ((in_req != in_ack) && (out_req == out_ack));
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            busy <= 0; x <= 0; y <= 0; in_ack <= 0; out_req <= 0; result <= 0;
        end else if (CLOCK_ENABLE && !step_enable) begin
            // Hold all state on an idle edge of the free-running reference clock.
        end else if (!busy) begin
            x <= a; y <= b; in_ack <= ~in_ack; busy <= 1;
        end else if (x == y) begin
            result <= x; out_req <= ~out_req; busy <= 0;
        end else if (x == 0) x <= y;
        else if (y == 0) y <= x;
        else if (x > y) x <= x - y;
        else y <= y - x;
    end
endmodule
