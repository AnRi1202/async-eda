`timescale 1ns/1ps
module tb_gcd_transaction_reset;
    reg rst_n, in_req, out_ack;
    reg [3:0] a,b;
    wire in_ack,out_req;
    wire [3:0] result;
    reg [8*256-1:0] logfile, sdffile;
    integer f;
    gcd_transaction_async dut(.rst_n(rst_n), .in_req(in_req), .in_ack(in_ack),
        .out_req(out_req), .out_ack(out_ack), .a(a), .b(b), .result(result));
`ifdef GATE
    initial if ($value$plusargs("sdf=%s",sdffile)) $sdf_annotate(sdffile,dut);
`endif
    task restart;
        begin
            rst_n=0; in_req=0; out_ack=0; a=0; b=0;
            #20;
            if ({in_ack,out_req,result} !== 0) $fatal(1,"reset did not clear channels");
            rst_n=1;
            #10;
            if ({in_ack,out_req,result} !== 0) $fatal(1,"stale transaction after reset");
        end
    endtask
    task submit(input [3:0] x,y);
        begin
            a=x; b=y; #5; in_req=~in_req;
            wait (in_ack==in_req);
        end
    endtask
    task check_result(input [3:0] value);
        begin
            wait (out_req!=out_ack); #3;
            if (result !== value) $fatal(1,"result %d expected %d",result,value);
        end
    endtask
    initial begin
        if (!$value$plusargs("log=%s",logfile)) logfile="gcd_reset.log";
        f=$fopen(logfile,"w");
        restart;
        submit(15,1); #1; restart; // Interrupt a long subtraction.
        submit(12,9); check_result(3);
        a=15; b=10; #5; in_req=~in_req; #15; // Queue another pair with the result held.
        if (in_ack===in_req || out_req===out_ack || result!==3)
            $fatal(1,"queued request bypassed backpressure");
        restart;
        submit(0,7); check_result(7); out_ack=out_req;
        #60;
        if (in_req!==in_ack || out_req!==out_ack) $fatal(1,"unexpected trailing token");
        $fdisplay(f,"out %h",result); $fclose(f); $finish;
    end
    initial #10000 $fatal(1,"reset test timeout");
endmodule
