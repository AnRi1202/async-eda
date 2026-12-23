// Three stages in which a value of the first one is used again in the third (examples of the documents).
module skip3 (
    input             clk,
    input             rst_n,
    input      [15:0] a_i,
    input      [15:0] b_i,
    output reg [15:0] y_o
);
    reg [15:0] a, b, p;                            // region A holds a and b, region B holds p, region C holds y_o
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            a <= 0; b <= 0; p <= 0; y_o <= 0;
        end else begin
            a   <= a_i;
            b   <= b_i;
            p   <= a + b;                          // A -> B
            y_o <= p ^ (a * b);                    // B -> C and A -> C: the product skips B
        end
endmodule
