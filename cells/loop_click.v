`timescale 1ns/1ps
// Prepare on matching phases, commit on mismatching phases. Both start at zero.
module loop_click #(parameter MATCH = 0)
    (input rst_n, peer, enable, output reg phase, output click);
    wire pending = MATCH ? (phase == peer) : (phase != peer);
    assign #0.05 click = pending & enable;
    always @(posedge click or negedge rst_n)
        if (!rst_n) phase <= 0; else phase <= #0.1 ~phase;
endmodule
