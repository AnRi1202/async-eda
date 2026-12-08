`timescale 1ns/1ps
module tb_pipe4;
    parameter N = 64, SEED = 1, TSEED = 7;
    localparam DEPTH = 4;
    reg rst_n;
    reg [7:0] a, b;
    wire [7:0] y;
    integer f, k, sd, st;
    reg [8*256-1:0] logfile;
    initial begin
        if (!$value$plusargs("log=%s", logfile)) logfile = "pipe4.log";
        f = $fopen(logfile, "w");
        sd = SEED;
        st = TSEED;
    end
    task send_data;
        begin
            a = $random(sd);
            b = $random(sd);
        end
    endtask

`ifdef ASYNC
    reg in_req, out_ack;
    wire in_ack, out_req;
    pipe4_async dut (.rst_n(rst_n), .a(a), .b(b), .y(y),
                     .in_req(in_req), .in_ack(in_ack), .out_req(out_req), .out_ack(out_ack));
    reg [8*256-1:0] sdffile;
    initial if ($value$plusargs("sdf=%s", sdffile)) $sdf_annotate(sdffile, dut);
    initial begin
        rst_n = 0; a = 0; b = 0; out_ack = 0;
        #10 in_req = in_ack;
        #1 rst_n = 1;
        #5;
        for (k = 0; k < N; k = k + 1) begin
            send_data;
            #0.2 in_req = ~in_req;
            wait (in_ack == in_req);
            #($unsigned($random(st)) % 4);
        end
    end
    initial begin
        @(posedge rst_n); #5;
        repeat (N + DEPTH) begin
            wait (out_req != out_ack);
            #($unsigned($random(st)) % 4);
            $fdisplay(f, "out %h", y);
            out_ack = ~out_ack;
        end
        #100;
        if (out_req !== out_ack) $fatal(1, "unexpected extra token");
        $fclose(f); $finish;
    end
    initial #10000 $fatal(1, "pipeline timeout");
`else
    reg clk = 0;
    always #5 clk = ~clk;
    pipe4 dut (.clk(clk), .rst_n(rst_n), .a(a), .b(b), .y(y));
    initial begin
        rst_n = 0; a = 0; b = 0;
        #12 rst_n = 1;
        $fdisplay(f, "out %h", y);
        for (k = 0; k < N + DEPTH - 1; k = k + 1) begin
            if (k < N) send_data;
            @(posedge clk); #1;
            $fdisplay(f, "out %h", y);
        end
        $fclose(f); $finish;
    end
`endif
endmodule
