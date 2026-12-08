`timescale 1ns/1ps
module candidate_tb;
    parameter SEED = 7, FIB_COUNT = 128;
    reg rst_n=1, start=0, f_ack=0, g_req=0, g_ack_out=0;
    reg [15:0] ab=0;
    wire f_req, g_ack_in, g_req_out;
    wire [7:0] g_result;
    wire [15:0] f_result;
    reg gcd_done=0, fib_done=0;
`ifdef ASYNC
    gcd8_async gcd(
`else
    reg clk=0;
    always #5 clk=~clk;
    gcd8 gcd(.clk(clk),
`endif
        .rst_n(rst_n), .a(ab[15:8]), .b(ab[7:0]), .in_req(g_req), .in_ack(g_ack_in),
        .out_req(g_req_out), .out_ack(g_ack_out), .result(g_result));
`ifdef ASYNC
    fib16_async fib(
`else
    fib16 fib(.clk(clk),
`endif
        .rst_n(rst_n), .start(start), .out_req(f_req), .out_ack(f_ack), .result(f_result));

    initial begin #1 rst_n=0; #99 rst_n=1; #100 start=1; end
    initial begin : gcd_driver
        integer input_file, output_file, word, idx;
        reg [7:0] held;
        reg phase;
        input_file=$fopen("operands.txt","r");
        output_file=$fopen("candidate_gcd.txt","w");
        if (!input_file || !output_file) $fatal(1,"cannot open GCD files");
        idx=0;
        wait(start);
        while ($fscanf(input_file,"%d",word)==1) begin
            ab=word; #20; g_req=~g_req;
            wait(g_ack_in==g_req);
            wait(g_req_out!=g_ack_out);
            #5; held=g_result; phase=g_req_out;
            #(5+(idx*SEED)%87);
            if ((^held)===1'bx || held!==g_result || phase!==g_req_out) $fatal(1,"invalid pending GCD result");
            $fdisplay(output_file,"%0d",held);
            g_ack_out=phase; #30;
            if (g_req!==g_ack_in || g_req_out!==g_ack_out) $fatal(1,"unexpected GCD transaction");
            idx=idx+1;
        end
        $fclose(input_file); $fclose(output_file); gcd_done=1;
    end
    initial begin : fib_driver
        integer output_file, i;
        reg [15:0] held;
        reg phase;
        output_file=$fopen("candidate_fib.txt","w");
        if (!output_file) $fatal(1,"cannot open Fibonacci output");
        wait(start);
        for(i=0;i<FIB_COUNT;i=i+1) begin
            wait(f_req!=f_ack);
            #5; held=f_result; phase=f_req;
            #(5+(i*SEED)%87);
            if ((^held)===1'bx || held!==f_result || phase!==f_req) $fatal(1,"invalid pending Fibonacci result");
            $fdisplay(output_file,"%0d",held);
            f_ack=phase; #1;
        end
        $fclose(output_file); fib_done=1;
    end
    initial begin wait(gcd_done && fib_done); $finish; end
    initial #250000000 $fatal(1,"benchmark timeout");
endmodule
