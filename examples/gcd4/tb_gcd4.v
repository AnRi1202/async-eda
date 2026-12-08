`timescale 1ns/1ps
module tb_gcd4;
    parameter integer N = 256, TSEED = 7;
    reg rst_n, load;
    reg [3:0] a, b;
    wire [3:0] x, y;
    reg [8:0] commands [0:4607];
    reg [7:0] states [0:4607];
    integer f, size, job, left, right, u, v, remn, send_idx, recv_idx, seed;
    reg [8*256-1:0] logfile;
    reg ready = 0;
    task append_step(input integer loading);
        begin
            commands[size] = {loading[0], job[7:0]};
            states[size] = {left[3:0], right[3:0]};
            size = size + 1;
        end
    endtask
    initial begin
        if (N < 1 || N > 256) $fatal(1, "expected 1..256 operand pairs");
        if (!$value$plusargs("log=%s", logfile)) logfile = "gcd4.log";
        f = $fopen(logfile, "w");
        seed = TSEED; size = 0;
        for (job = 0; job < N; job = job + 1) begin
            left = job / 16; right = job % 16;
            u = left; v = right;
            while (v != 0) begin remn = u % v; u = v; v = remn; end
            append_step(1);
            while (left != right) begin
                if (left == 0) left = right;
                else if (right == 0) right = left;
                else if (left > right) left = left - right;
                else right = right - left;
                append_step(0);
            end
            if (left != u) $fatal(1, "GCD oracle disagrees for operands %h", job);
            append_step(0); // A converged state must hold.
        end
        ready = 1;
    end
    task sample_state(input [7:0] expected);
        begin
            if ({x,y} !== expected)
                $fatal(1, "state %h, expected %h at %t", {x,y}, expected, $time);
            $fdisplay(f, "out %h", {x,y});
        end
    endtask

`ifdef ASYNC
    reg in_req, out_ack;
    wire in_ack, out_req;
    gcd4_async dut (.rst_n(rst_n), .load(load), .a(a), .b(b), .x(x), .y(y),
                    .in_req(in_req), .in_ack(in_ack), .out_req(out_req), .out_ack(out_ack));
`ifdef GATE
    reg [8*256-1:0] sdffile;
    initial if ($value$plusargs("sdf=%s", sdffile)) $sdf_annotate(sdffile, dut);
`endif
    initial begin
        wait (ready);
        rst_n = 0; out_ack = 0; in_req = 0; {load,a,b} = 0;
        #20 rst_n = 1;
        #8;
        for (send_idx = 0; send_idx < size; send_idx = send_idx + 1) begin
            if ({load,a,b} !== commands[send_idx]) begin
                {load,a,b} = commands[send_idx];
                #8; // Environment setup for the command-to-prepare combinational path.
            end
            in_req = ~in_req;
            wait (in_ack == in_req);
            #0.2;
        end
    end
    initial begin
        @(posedge rst_n); #8;
        for (recv_idx = -2; recv_idx < size; recv_idx = recv_idx + 1) begin
            wait (out_req != out_ack);
            // Output data and request are separate top-level paths.
            #(3 + $unsigned($random(seed)) % 6);
            if (recv_idx < 0) sample_state(0);
            else sample_state(states[recv_idx]);
            out_ack = ~out_ack;
        end
        #40;
        if (out_req !== out_ack || in_req !== in_ack || send_idx != size)
            $fatal(1, "pipeline failed to drain");
        $fclose(f); $finish;
    end
`else
    reg clk = 0;
    always #5 clk = ~clk;
    gcd4 dut (.clk(clk), .rst_n(rst_n), .load(load), .a(a), .b(b), .x(x), .y(y));
    initial begin
        wait (ready);
        rst_n = 0; {load,a,b} = 0;
        repeat (2) begin @(negedge clk); sample_state(0); end
        rst_n = 1;
        for (send_idx = 0; send_idx < size; send_idx = send_idx + 1) begin
            {load,a,b} = commands[send_idx];
            @(posedge clk); #1; sample_state(states[send_idx]);
            @(negedge clk);
        end
        $fclose(f); $finish;
    end
`endif
    initial #200000 $fatal(1, "GCD progress timeout");
endmodule
