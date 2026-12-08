// Four-stage arithmetic pipeline: capture, add, xor adjacent slices, increment.
module pipe4(input clk, rst_n, input [7:0] a, b, output reg [7:0] y);
    reg [7:0] left, right;
    reg [8:0] sum;
    reg [7:0] mix;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            left <= 0;
            right <= 0;
            sum <= 0;
            mix <= 0;
            y <= 0;
        end else begin
            left <= a;
            right <= b;
            sum <= left + right;
            mix <= sum[8:1] ^ sum[7:0];
            y <= mix + 8'd1;
        end
endmodule
