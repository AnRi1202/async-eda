// One load or one subtractive Euclidean iteration per clock edge.
module gcd4(input clk, rst_n, load, input [3:0] a, b, output reg [3:0] x, y);
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin x <= 0; y <= 0; end
        else if (load) begin x <= a; y <= b; end
        else if (x == 0) x <= y;
        else if (y == 0) y <= x;
        else if (x > y) x <= x - y;
        else if (y > x) y <= y - x;
endmodule
