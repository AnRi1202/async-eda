`timescale 1ns/1ps
module tb_gcd_transaction;
    parameter integer N=256, TSEED=7;
    parameter real PERIOD_NS=5.0;
    parameter integer ARRIVAL_NS=0;
    realtime release_time, window_end;
    reg rst_n, in_req, out_ack;
    reg [3:0] a, b;
    wire in_ack, out_req;
    wire [3:0] result;
    integer sent, received, accepted, produced, f, sender_rng, receiver_rng;
    reg [8*256-1:0] logfile;
    reg [3:0] sampled;
    reg [8*256-1:0] activity_file;
    initial if ($value$plusargs("activity=%s",activity_file)) begin
        $dumpfile(activity_file);
        $dumpvars(2,dut);
    end
    reg phase_seen;
    realtime accepted_at;
    reg [8*256-1:0] latency_file;
    integer latency_fd;
    reg [7:0] operands;
    function [7:0] pair_at(input integer n);
        // Odd stride permutes all 256 pairs, including zeros and equal operands.
        pair_at = n * (2*TSEED+1) + TSEED;
    endfunction
    function [3:0] expected(input [7:0] pair);
        integer x, y, r;
        begin
            x = pair[7:4]; y = pair[3:0];
            while (y != 0) begin r = x % y; x = y; y = r; end
            expected = x;
        end
    endfunction
`ifdef ASYNC
    gcd_transaction_async dut(.rst_n(rst_n), .in_req(in_req), .in_ack(in_ack),
         .out_req(out_req), .out_ack(out_ack), .a(a), .b(b), .result(result));
`ifdef GATE
    reg [8*256-1:0] sdf;
    initial if ($value$plusargs("sdf=%s",sdf)) $sdf_annotate(sdf,dut);
`endif
`else
    reg clk = 0;
    always #(PERIOD_NS/2.0) clk = ~clk;
`ifdef SYNC_GATE
    gcd_transaction_sync dut
`else
    gcd_transaction #(.CLOCK_ENABLE(1)) dut
`endif
        (.clk(clk), .rst_n(rst_n), .in_req(in_req), .in_ack(in_ack),
         .out_req(out_req), .out_ack(out_ack), .a(a), .b(b), .result(result));
`endif
`ifdef SYNC_GATE
    reg [8*256-1:0] sync_sdf;
    initial if ($value$plusargs("sdf=%s",sync_sdf)) $sdf_annotate(sync_sdf,dut);
`endif
    always @(in_ack) if (rst_n === 1'b1) begin
        if (in_ack !== in_req) $fatal(1,"unexpected input acknowledgement");
        accepted_at = $realtime;
        accepted = accepted + 1;
    end
    always @(out_req) if (rst_n === 1'b1) begin
        if (out_req === out_ack) $fatal(1,"unexpected output phase");
        if (latency_fd) $fdisplay(latency_fd,"%0d\t%0.3f",produced,$realtime-accepted_at);
        produced = produced + 1;
    end
    initial begin
        if (!$value$plusargs("log=%s",logfile)) logfile="gcd_transaction.log";
        latency_fd=0;
        if ($value$plusargs("latency=%s",latency_file)) latency_fd=$fopen(latency_file,"w");
        f=$fopen(logfile,"w"); accepted=0; produced=0;
        sender_rng=TSEED; receiver_rng=TSEED+100;
        rst_n=0; in_req=0; out_ack=0; a=0; b=0;
        #20 rst_n=1;
        #10;
        for (sent=0; sent<N; sent=sent+1) begin
            release_time=30 + sent*ARRIVAL_NS;
            if (ARRIVAL_NS && $realtime < release_time) #(release_time-$realtime);
`ifndef ASYNC
            @(posedge clk); #0.1;
`endif
            operands=pair_at(sent);
            {a,b}=operands;
            #(4 + $unsigned($random(sender_rng)) % 5);
`ifndef ASYNC
            @(posedge clk); #0.1;
`endif
            in_req=~in_req;
            wait(in_ack == in_req);
            #1; // The next request can be queued while this result is outstanding.
        end
    end
    initial begin
        @(posedge rst_n);
        for (received=0; received<N; received=received+1) begin
            wait(out_req != out_ack);
            #3;
            sampled=result; phase_seen=out_req;
            if (sampled !== expected(pair_at(received)))
                $fatal(1,"job %d inputs %h: got %h expected %h",received,pair_at(received),sampled,expected(pair_at(received)));
            if (received % 7 == 0) #80;
            else #($unsigned($random(receiver_rng)) % 10);
            if (result !== sampled || out_req !== phase_seen) $fatal(1,"lost pending result");
            $fdisplay(f,"out %h",sampled);
`ifndef ASYNC
            @(posedge clk); #0.1;
`endif
            out_ack=out_req;
        end
        if (ARRIVAL_NS) begin
            window_end=30 + N*ARRIVAL_NS + 100;
            if ($realtime >= window_end) $fatal(1,"workload exceeded observation window");
            #(window_end-$realtime);
        end else #100;
        if (sent!=N || accepted!=N || produced!=N || in_req!==in_ack || out_req!==out_ack)
            $fatal(1,"failed to drain: %d sent, %d accepted, %d produced",sent,accepted,produced);
        $fclose(f); $finish;
    end
    initial #200000 $fatal(1,"transaction timeout");
endmodule
