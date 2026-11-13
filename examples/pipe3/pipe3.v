// 3 段の小さな同期パイプライン（ローダのテスト用）
//   s1: 入力を取り込む（a, b を別々のレジスタに）
//   s2: s1_a + s1_b（9 ビット）
//   s3: s2 の上位 8 ビットと下位 8 ビットの XOR
// 期待する FF 間の依存:
//   a -> s1_a, b -> s1_b, s1_a -> s2, s1_b -> s2, s2 -> s3, s3 -> y
module pipe3 (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [7:0] a,
    input  wire [7:0] b,
    output wire [7:0] y
);
    reg [7:0] s1_a, s1_b;
    reg [8:0] s2;
    reg [7:0] s3;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            s1_a <= 8'd0;
            s1_b <= 8'd0;
            s2   <= 9'd0;
            s3   <= 8'd0;
        end else begin
            s1_a <= a;
            s1_b <= b;
            s2   <= s1_a + s1_b;
            s3   <= s2[8:1] ^ s2[7:0];
        end
    end

    assign y = s3;
endmodule
