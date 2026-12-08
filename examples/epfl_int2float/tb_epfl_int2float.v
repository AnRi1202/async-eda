`timescale 1ns/1ps
module tb_epfl_int2float;
    parameter N = 2048, TSEED = 7;
    reg rst_n;
    reg [10:0] b;
    wire [6:0] y;
    integer f, i, j, rng;
    string logfile;
    function [10:0] operand(input integer index);
        operand = index * (2*TSEED+1) + TSEED;
    endfunction
    initial begin
        if (!$value$plusargs("log=%s", logfile)) $fatal(1, "missing +log");
        f = $fopen(logfile, "w");
        if (!f) $fatal(1, "cannot open output log");
        rng = TSEED;
    end
`ifdef ASYNC
    reg in_req, out_ack;
    wire in_ack, out_req;
    epfl_int2float_async dut(.*);
    string sdf_file;
    initial if ($value$plusargs("sdf=%s", sdf_file)) $sdf_annotate(sdf_file, dut);
    initial begin
        rst_n=0; b=0; in_req=0; out_ack=0;
        #20 in_req=in_ack;
        #5 rst_n=1;
        #15;
        for (i=0; i<N; i=i+1) begin
            b=operand(i);
            #8 in_req=~in_req;
            wait(in_req==in_ack);
            #5;
        end
    end
    initial begin
        @(posedge rst_n); #10;
        for (j=0; j<N+2; j=j+1) begin
            wait(out_req!=out_ack);
            #(5+$unsigned($random(rng))%19);
            $fdisplay(f,"out %02h",y);
            out_ack=out_req;
            #1;
        end
        #100;
        if (i!=N || in_req!==in_ack || out_req!==out_ack) $fatal(1,"pipeline did not drain");
        $fclose(f); $finish;
    end
`else
    reg clk=0;
    always #5 clk=~clk;
    epfl_int2float dut(.*);
    initial begin
        rst_n=0; b=0; #12 rst_n=1;
        $fdisplay(f,"out %02h",y);
        for (i=0; i<N+1; i=i+1) begin
            if (i<N) b=operand(i);
            @(posedge clk); #1; $fdisplay(f,"out %02h",y);
        end
        $fclose(f); $finish;
    end
`endif
    initial #500000 $fatal(1, "transaction timeout");
endmodule
