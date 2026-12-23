// Eight-tap direct-form FIR filter with programmable coefficients.
// The delay line feeds the multipliers while valid and the coefficient registers
// bypass several stages, so the register graph has unbalanced reconvergence.
module fir8 (
    input  wire        clk, rst_n,
    input  wire        valid_i, load_i,
    input  wire [2:0]  addr_i,
    input  wire signed [9:0]  data_i,
    output reg         valid_o,
    output reg  signed [22:0] data_o
);
    reg signed [9:0] x [0:7], c [0:7];
    reg signed [19:0] p [0:7];
    reg signed [20:0] s1 [0:3];
    reg signed [21:0] s2 [0:1];
    reg [3:0] v;
    integer i;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            for (i = 0; i < 8; i = i + 1) begin x[i] <= 0; c[i] <= i + 1; p[i] <= 0; end
            for (i = 0; i < 4; i = i + 1) s1[i] <= 0;
            for (i = 0; i < 2; i = i + 1) s2[i] <= 0;
            v <= 0; valid_o <= 0; data_o <= 0;
        end else begin
            if (load_i) c[addr_i] <= data_i;
            else if (valid_i) begin
                x[0] <= data_i;
                for (i = 1; i < 8; i = i + 1) x[i] <= x[i-1];
            end
            for (i = 0; i < 8; i = i + 1) p[i] <= x[i] * c[i];
            for (i = 0; i < 4; i = i + 1) s1[i] <= p[2*i] + p[2*i+1];
            for (i = 0; i < 2; i = i + 1) s2[i] <= s1[2*i] + s1[2*i+1];
            data_o <= s2[0] + s2[1];
            {valid_o, v} <= {v, valid_i & ~load_i};
        end
endmodule
