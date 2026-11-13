// pipe3 の手書き非同期版（2 相 click ＋遅延線の束データ）。ツールが出すべき形の参照。
//
// 領域分割（手で決めたもの）:
//   R1 = {s1_a, s1_b}  入力チャネル (a, b) を取り込む
//   R2 = {s2}          R1 → R2 の間に加算器（TADD）
//   R3 = {s3}          R2 → R3 の間に XOR（TXOR）
// 要求線 R1→R2, R2→R3 に遅延線 N12, N23 段を入れる。
// 束データの条件: N·TD + TG > TADD（データ FF と phase FF の clk→Q は同じ TCQ で相殺）。
// 既定値は TADD=1.0 に対し N12=12（1.25 ns、約 20% の上乗せ）。
//
// 初期トークン: 全段がリセット値を持つ「満杯」で始める。phase は出力側から 1,0,1。
// 環境は out_ack=0 で始め（R3 の値 0 を最初に受け取る）、in_req は in_ack と同じ値で始める。
`timescale 1ns/1ps
module pipe3_async #(
    parameter integer N12  = 12,
    parameter integer N23  = 4,
    parameter real    TD   = 0.10,
    parameter real    TG   = 0.05,
    parameter real    TCQ  = 0.10,
    parameter real    TADD = 1.00,
    parameter real    TXOR = 0.30
) (
    input  wire       rst_n,
    // 入力チャネル
    input  wire       in_req,
    output wire       in_ack,
    input  wire [7:0] a,
    input  wire [7:0] b,
    // 出力チャネル
    output wire       out_req,
    input  wire       out_ack,
    output wire [7:0] y
);
    wire c1, c2, c3;       // click
    wire p1, p2, p3;       // 各段の phase（= 前段への ack = 次段への req）
    wire r2, r3;           // 遅延線を通った req

    click_ctrl #(.INIT(1'b1), .TG(TG), .TCQ(TCQ)) u_c1 (
        .rst_n(rst_n), .in_req(in_req), .in_ack(in_ack),
        .out_req(p1), .out_ack(p2), .click(c1));
    delay_line #(.N(N12), .TD(TD)) u_d12 (.a(p1), .y(r2));
    click_ctrl #(.INIT(1'b0), .TG(TG), .TCQ(TCQ)) u_c2 (
        .rst_n(rst_n), .in_req(r2), .in_ack(),
        .out_req(p2), .out_ack(p3), .click(c2));
    delay_line #(.N(N23), .TD(TD)) u_d23 (.a(p2), .y(r3));
    click_ctrl #(.INIT(1'b1), .TG(TG), .TCQ(TCQ)) u_c3 (
        .rst_n(rst_n), .in_req(r3), .in_ack(),
        .out_req(p3), .out_ack(out_ack), .click(c3));
    assign out_req = p3;

    // データ側（同期版と同じ FF と組合せ回路。クロックだけ click に替える）
    reg  [7:0] s1_a, s1_b;
    reg  [8:0] s2;
    reg  [7:0] s3;
    wire [8:0] sum;
    wire [7:0] mix;
    assign #(TADD) sum = s1_a + s1_b;
    assign #(TXOR) mix = s2[8:1] ^ s2[7:0];

    always @(posedge c1 or negedge rst_n)
        if (!rst_n) begin s1_a <= 8'd0; s1_b <= 8'd0; end
        else        begin s1_a <= #(TCQ) a; s1_b <= #(TCQ) b; end
    always @(posedge c2 or negedge rst_n)
        if (!rst_n) s2 <= 9'd0; else s2 <= #(TCQ) sum;
    always @(posedge c3 or negedge rst_n)
        if (!rst_n) s3 <= 8'd0; else s3 <= #(TCQ) mix;

    assign y = s3;
endmodule
