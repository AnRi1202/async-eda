// fifo4 のフロー等価テストベンチ（tb_pipe3.v と同じ記録形式）。-DASYNC で非同期版。
// -DASYNC -DGATE で配線後のゲートネットリスト（+sdf=<file> で SDF）。GATE では out だけ記録する。
`timescale 1ns/1ps
module tb_fifo4;
    parameter integer N     = 64;
    parameter integer SEED  = 1;
    parameter integer TSEED = 7;
    parameter integer ND    = 1;
    localparam integer DEPTH = 4;

    reg        rst_n;
    reg  [7:0] din;
    wire [7:0] dout;
    integer    f, k, sd, st;
    reg [8*256-1:0] logfile;

    initial begin
        if (!$value$plusargs("log=%s", logfile)) logfile = "fifo4.log";
        f  = $fopen(logfile, "w");
        sd = SEED;
        st = TSEED;
    end

`ifdef ASYNC
    reg  in_req, out_ack;
    wire in_ack, out_req;
`ifdef GATE
    fifo4_async dut (
        .rst_n(rst_n), .in_req(in_req), .in_ack(in_ack), .din(din),
        .out_req(out_req), .out_ack(out_ack), .dout(dout));
    reg [8*256-1:0] sdffile;
    initial if ($value$plusargs("sdf=%s", sdffile)) $sdf_annotate(sdffile, dut);
`else
    fifo4_async #(.ND(ND)) dut (
        .rst_n(rst_n), .in_req(in_req), .in_ack(in_ack), .din(din),
        .out_req(out_req), .out_ack(out_ack), .dout(dout));

    // click の立上りで D 入力（その段が取り込む値）を記録する。
    // 取り込み後に Q を読むと、論理の無い段では次の click と重なって取りこぼす。
    always @(posedge dut.c0) $fdisplay(f, "r0 %h", din);
    always @(posedge dut.c1) $fdisplay(f, "r1 %h", dut.r0);
    always @(posedge dut.c2) $fdisplay(f, "r2 %h", dut.r1);
    always @(posedge dut.c3) $fdisplay(f, "r3 %h", dut.r2);
`endif

    initial begin
        rst_n = 0; din = 0; out_ack = 0;
        // in_ack はリセットから出力バッファを経て確定する（ゲートレベルで約 1.2 ns）。
        // 解除の直前に合わせる
        #10 in_req = in_ack;
        #1 rst_n = 1;
        #5;  // リセット解除が FF に届くまで待つ（recovery。ゲートレベルでは入力バッファの分遅れる）
        log_all;
        for (k = 0; k < N; k = k + 1) begin
            din = $random(sd);
            #0.2 in_req = ~in_req;
            wait (in_ack == in_req);
            #($unsigned($random(st)) % 4);
        end
        #500;
        $fclose(f);
        $finish;
    end

    initial begin
        @(posedge rst_n);
        #5;  // 送り手と同じく recovery を待つ
        forever begin
            wait (out_req != out_ack);
            #($unsigned($random(st)) % 4);
            $fdisplay(f, "out %h", dout);
            out_ack = ~out_ack;
        end
    end
`else
    reg clk = 0;
    always #5 clk = ~clk;
    fifo4 dut (.clk(clk), .rst_n(rst_n), .din(din), .dout(dout));

    initial begin
        rst_n = 0; din = 0;
        #12 rst_n = 1;
        log_all;
        $fdisplay(f, "out %h", dout);
        for (k = 0; k < N + DEPTH; k = k + 1) begin
            if (k < N) din = $random(sd);
            @(posedge clk); #1;
            log_all;
            $fdisplay(f, "out %h", dout);
        end
        $fclose(f);
        $finish;
    end
`endif

    task log_all;
        begin
`ifndef GATE
            $fdisplay(f, "r0 %h", dut.r0); $fdisplay(f, "r1 %h", dut.r1);
            $fdisplay(f, "r2 %h", dut.r2); $fdisplay(f, "r3 %h", dut.r3);
`endif
        end
    endtask
endmodule
