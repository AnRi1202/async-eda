// 2 相 click 制御の合成・配置配線用（sky130_fd_sc_hd のセルを直接置く）。
// ポートとパラメータは ../click_ctrl.v（シミュ用）と同じにして、差し替えるだけで使えるようにする。
//
//   fire = (in_req XOR phase) AND (out_ack XNOR phase)
// Sparsø 図 9.4(a) の AND-OR と同じ論理（in_req≠phase かつ out_ack=phase）。
// phase が反転すると XOR と XNOR の出力がそろって 1→0 になるので、AND の出力は単調に落ちる。
//
// インスタンス名は SDC から指す（u_xin, u_xack, u_fire, g.u_phase）。変えるときは SDC も直す。
// TG・TCQ はシミュ用モデルとの互換のためだけにある（ここでは使わない）。
module click_ctrl #(
    parameter INIT = 1'b0,
    parameter TG   = 0,
    parameter TCQ  = 0
) (
    input  wire rst_n,
    input  wire in_req,
    output wire in_ack,
    output wire out_req,
    input  wire out_ack,
    output wire click
);
    wire phase, phase_n, x_in, x_ack;

    sky130_fd_sc_hd__xor2_1  u_xin  (.A(in_req),  .B(phase), .X(x_in));
    sky130_fd_sc_hd__xnor2_1 u_xack (.A(out_ack), .B(phase), .Y(x_ack));
    sky130_fd_sc_hd__and2_1  u_fire (.A(x_in),    .B(x_ack), .X(click));

    // phase のトグル FF。リセット後の値で FF の種類を替える（名前は両方 g.u_phase）
    generate
        if (INIT) begin : g
            sky130_fd_sc_hd__dfsbp_1 u_phase (.CLK(click), .D(phase_n), .SET_B(rst_n),
                                              .Q(phase), .Q_N(phase_n));
        end else begin : g
            sky130_fd_sc_hd__dfrbp_1 u_phase (.CLK(click), .D(phase_n), .RESET_B(rst_n),
                                              .Q(phase), .Q_N(phase_n));
        end
    endgenerate

    assign in_ack  = phase;
    assign out_req = phase;
endmodule
