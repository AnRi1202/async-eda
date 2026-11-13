// 遅延線の合成・配置配線用（sky130_fd_sc_hd__clkdlybuf4s25_1 を N 段）。
// クロック用の遅延バッファを使うのは、立上り・立下りの遅延がそろっているため（2 相の要求線向け）。
// ポートとパラメータは ../delay_line.v（シミュ用）と同じ。TD はここでは使わない。
// インスタンス名は stage[i].u_dly。SDC で dont_touch にする。
module delay_line #(
    parameter integer N  = 1,
    parameter         TD = 0
) (
    input  wire a,
    output wire y
);
    wire [N:0] t;
    assign t[0] = a;
    genvar i;
    generate
        for (i = 0; i < N; i = i + 1) begin : stage
            sky130_fd_sc_hd__clkdlybuf4s25_1 u_dly (.A(t[i]), .X(t[i+1]));
        end
    endgenerate
    assign y = t[N];
endmodule
