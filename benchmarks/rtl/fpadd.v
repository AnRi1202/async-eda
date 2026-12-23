// Four-stage binary32 adder (truncation, no subnormals, infinities or NaNs).
// Sign and exponent bypass the alignment and normalisation stages.
module fpadd (
    input  wire clk, rst_n,
    input  wire valid_i,
    input  wire [31:0] a_i, b_i,
    output reg  valid_o,
    output reg  [31:0] y_o
);
    reg v1, v2, v3;
    reg [31:0] big1, small1;
    reg [7:0] shift1, exp2, exp3;
    reg sign2, sign3, sub2;
    reg [26:0] mb2, ms2;
    reg [27:0] sum3;
    wire swap = a_i[30:0] < b_i[30:0];
    wire [26:0] mb = {|big1[30:23], big1[22:0], 3'b0};
    wire [26:0] ms = {|small1[30:23], small1[22:0], 3'b0};
    reg [4:0] lead;
    integer i;
    always @* begin
        lead = 27;
        for (i = 0; i < 28; i = i + 1) if (sum3[i]) lead = 27 - i;
    end
    wire [27:0] norm = sum3 << lead;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            {v1, v2, v3, valid_o} <= 0; big1 <= 0; small1 <= 0; shift1 <= 0; exp2 <= 0; exp3 <= 0;
            sign2 <= 0; sign3 <= 0; sub2 <= 0; mb2 <= 0; ms2 <= 0; sum3 <= 0; y_o <= 0;
        end else begin
            v1 <= valid_i; v2 <= v1; v3 <= v2; valid_o <= v3;
            big1 <= swap ? b_i : a_i;
            small1 <= swap ? a_i : b_i;
            shift1 <= swap ? b_i[30:23] - a_i[30:23] : a_i[30:23] - b_i[30:23];
            exp2 <= big1[30:23]; sign2 <= big1[31]; sub2 <= big1[31] ^ small1[31];
            mb2 <= mb; ms2 <= shift1 > 26 ? 27'd0 : ms >> shift1;
            exp3 <= exp2; sign3 <= sign2;
            sum3 <= sub2 ? mb2 - ms2 : mb2 + ms2;
            y_o <= sum3 == 0 ? 32'd0 : {sign3, exp3 + 8'd1 - {3'd0, lead}, norm[26:4]};
        end
endmodule
