// 束データの要求線に入れる遅延線。シミュ用の振る舞いモデル（バッファ N 段、各 TD）。
//
// 2 相なので立上り・立下りの遅延は同じにする（決定メモ「遅延線」）。
// 合成・配置配線では標準セルのバッファ鎖に置き換え、dont_touch で守る。
// このモデルの assign # は合成で消えるので、バックエンドへはセル実体版を渡すこと。
`timescale 1ns/1ps
module delay_line #(
    parameter integer N  = 1,
    parameter real    TD = 0.10
) (
    input  wire a,
    output wire y
);
    wire [N:0] t;
    assign t[0] = a;
    genvar i;
    generate
        for (i = 0; i < N; i = i + 1) begin : stage
            assign #(TD) t[i+1] = t[i];
        end
    endgenerate
    assign y = t[N];
endmodule
