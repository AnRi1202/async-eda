// fifo4 の手書き非同期版（2 相 click の 4 段 FIFO、分岐なし）。
// 段間に組合せ回路は無いので、遅延線は配線のばらつき分だけ（既定 ND=1 段）。
// 初期トークン: 全段がリセット値を持つ「満杯」で始める。phase は出力側から 1,0,1,0。
// 環境は out_ack=0 で始め、in_req は in_ack と同じ値で始める。
`timescale 1ns/1ps
module fifo4_async #(
    parameter integer ND  = 1,
    parameter real    TD  = 0.10,
    parameter real    TG  = 0.05,
    parameter real    TCQ = 0.10
) (
    input  wire       rst_n,
    input  wire       in_req,
    output wire       in_ack,
    input  wire [7:0] din,
    output wire       out_req,
    input  wire       out_ack,
    output wire [7:0] dout
);
    wire c0, c1, c2, c3;
    wire p0, p1, p2, p3;
    wire q1, q2, q3;  // 遅延線を通った req

    click_ctrl #(.INIT(1'b0), .TG(TG), .TCQ(TCQ)) u_c0 (
        .rst_n(rst_n), .in_req(in_req), .in_ack(in_ack),
        .out_req(p0), .out_ack(p1), .click(c0));
    delay_line #(.N(ND), .TD(TD)) u_d01 (.a(p0), .y(q1));
    click_ctrl #(.INIT(1'b1), .TG(TG), .TCQ(TCQ)) u_c1 (
        .rst_n(rst_n), .in_req(q1), .in_ack(),
        .out_req(p1), .out_ack(p2), .click(c1));
    delay_line #(.N(ND), .TD(TD)) u_d12 (.a(p1), .y(q2));
    click_ctrl #(.INIT(1'b0), .TG(TG), .TCQ(TCQ)) u_c2 (
        .rst_n(rst_n), .in_req(q2), .in_ack(),
        .out_req(p2), .out_ack(p3), .click(c2));
    delay_line #(.N(ND), .TD(TD)) u_d23 (.a(p2), .y(q3));
    click_ctrl #(.INIT(1'b1), .TG(TG), .TCQ(TCQ)) u_c3 (
        .rst_n(rst_n), .in_req(q3), .in_ack(),
        .out_req(p3), .out_ack(out_ack), .click(c3));
    assign out_req = p3;

    reg [7:0] r0, r1, r2, r3;
    always @(posedge c0 or negedge rst_n) if (!rst_n) r0 <= 8'd0; else r0 <= #(TCQ) din;
    always @(posedge c1 or negedge rst_n) if (!rst_n) r1 <= 8'd0; else r1 <= #(TCQ) r0;
    always @(posedge c2 or negedge rst_n) if (!rst_n) r2 <= 8'd0; else r2 <= #(TCQ) r1;
    always @(posedge c3 or negedge rst_n) if (!rst_n) r3 <= 8'd0; else r3 <= #(TCQ) r2;
    assign dout = r3;
endmodule
