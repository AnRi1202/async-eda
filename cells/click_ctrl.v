// 2 相 click 制御（1 段分）。シミュ用の振る舞いモデル（遅延は # で与える）。
//
// 構造は Sparsø 2020 図 9.4(a)（src: sparso-2020-intro-async-circuit-design.txt:9188-9199）:
//   fire  = (in_req ≠ phase) ∧ (out_ack = phase)
//         = in_req·¬out_ack·¬phase + ¬in_req·out_ack·phase   … AND-OR 2 個
//   click = fire の立上りで phase をトグルし、同じ click で段のデータ FF も取り込む
//   in_ack = out_req = phase
// 組合せループは無く、全経路が FF で始まり FF で終わる（同 :9180-9182）。
//
// INIT … リセット後の phase。束データの段が初期トークン（リセット値）を持つように、
//        隣り合う段で交互の値にする（「満杯」で始める）。決め方は決定メモ「初期トークン」参照。
`timescale 1ns/1ps
module click_ctrl #(
    parameter      INIT = 1'b0,
    parameter real TG   = 0.05,  // AND-OR ゲートの遅延
    parameter real TCQ  = 0.10   // phase FF の clk→Q
) (
    input  wire rst_n,
    input  wire in_req,
    output wire in_ack,
    output wire out_req,
    input  wire out_ack,
    output wire click
);
    reg phase;
    wire fire = (in_req & ~out_ack & ~phase) | (~in_req & out_ack & phase);
    assign #(TG) click = fire;

    always @(posedge click or negedge rst_n)
        if (!rst_n) phase <= INIT;
        else        phase <= #(TCQ) ~phase;

    assign in_ack  = phase;
    assign out_req = phase;
endmodule
