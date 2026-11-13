// pipe3 のフロー等価テストベンチ。同じ入力列を同期版（既定）と非同期版（-DASYNC）に与え、
// 各レジスタに書かれた値の列を「<名前> <16 進>」の行で +log=<file> に書く。
// 比べるのは async_eda.flowcheck（各列の共通の長さまでが一致すること）。
//
//   iverilog -g2012 [-DASYNC] -Ptb_pipe3.N12=6 ... で遅延線の段数などを変えられる。
//   -DASYNC -DGATE で配線後のゲートネットリストを回す（+sdf=<file> で SDF を当てる）。
//   GATE では内部の名前が無いので、出力トークン列（out）だけを記録する。
`timescale 1ns/1ps
module tb_pipe3;
    parameter integer N     = 64;  // 入力トークン数
    parameter integer SEED  = 1;   // データ列の種（同期・非同期で同じ）
    parameter integer TSEED = 7;   // 環境のハンドシェイク遅延の種（非同期のみ）
    parameter integer N12   = 12;
    parameter integer N23   = 4;
    localparam integer DEPTH = 3;

    reg        rst_n;
    reg  [7:0] a, b;
    wire [7:0] y;
    integer    f, k, sd, st;
    reg [8*256-1:0] logfile;

    initial begin
        if (!$value$plusargs("log=%s", logfile)) logfile = "pipe3.log";
        f  = $fopen(logfile, "w");
        sd = SEED;
        st = TSEED;
    end

`ifdef ASYNC
    reg  in_req, out_ack;
    wire in_ack, out_req;
`ifdef GATE
    pipe3_async dut (
        .rst_n(rst_n), .in_req(in_req), .in_ack(in_ack), .a(a), .b(b),
        .out_req(out_req), .out_ack(out_ack), .y(y));
    reg [8*256-1:0] sdffile;
    initial if ($value$plusargs("sdf=%s", sdffile)) $sdf_annotate(sdffile, dut);
`else
    pipe3_async #(.N12(N12), .N23(N23)) dut (
        .rst_n(rst_n), .in_req(in_req), .in_ack(in_ack), .a(a), .b(b),
        .out_req(out_req), .out_ack(out_ack), .y(y));

    // click の立上りで D 入力（その段が取り込む値）を記録する。
    // 遅延線が短いと、組合せ回路の出力が落ち着く前の値がここに出る。
    always @(posedge dut.c1) begin
        $fdisplay(f, "s1_a %h", a); $fdisplay(f, "s1_b %h", b);
    end
    always @(posedge dut.c2) $fdisplay(f, "s2 %h", dut.sum);
    always @(posedge dut.c3) $fdisplay(f, "s3 %h", dut.mix);
`endif

    // 送り手: データを置いてから req を返す（束データ）
    initial begin
        rst_n = 0; a = 0; b = 0; out_ack = 0;
        // in_ack はリセットから出力バッファを経て確定する（ゲートレベルで約 1.2 ns）。
        // 解除の直前に合わせる
        #10 in_req = in_ack;
        #1 rst_n = 1;
        #5;  // リセット解除が FF に届くまで待つ（recovery。ゲートレベルでは入力バッファの分遅れる）
        log_reset;
        for (k = 0; k < N; k = k + 1) begin
            a = $random(sd); b = $random(sd);
            #0.2 in_req = ~in_req;
            wait (in_ack == in_req);
            #($unsigned($random(st)) % 4);
        end
        #500;
        $fclose(f);
        $finish;
    end

    // 受け手: 出力トークンを受け取り ack を返す
    initial begin
        @(posedge rst_n);
        #5;  // 送り手と同じく recovery を待つ
        forever begin
            wait (out_req != out_ack);
            #($unsigned($random(st)) % 4);
            $fdisplay(f, "out %h", y);
            out_ack = ~out_ack;
        end
    end
`else
    reg clk = 0;
    always #5 clk = ~clk;
    pipe3 dut (.clk(clk), .rst_n(rst_n), .a(a), .b(b), .y(y));

    initial begin
        rst_n = 0; a = 0; b = 0;
        #12 rst_n = 1;
        log_reset;
        $fdisplay(f, "out %h", y);
        for (k = 0; k < N + DEPTH; k = k + 1) begin
            if (k < N) begin a = $random(sd); b = $random(sd); end
            @(posedge clk); #1;
            $fdisplay(f, "s1_a %h", dut.s1_a); $fdisplay(f, "s1_b %h", dut.s1_b);
            $fdisplay(f, "s2 %h", dut.s2);
            $fdisplay(f, "s3 %h", dut.s3);
            $fdisplay(f, "out %h", y);
        end
        $fclose(f);
        $finish;
    end
`endif

    task log_reset;
        begin
`ifndef GATE
            $fdisplay(f, "s1_a %h", dut.s1_a); $fdisplay(f, "s1_b %h", dut.s1_b);
            $fdisplay(f, "s2 %h", dut.s2);
            $fdisplay(f, "s3 %h", dut.s3);
`endif
        end
    endtask
endmodule
