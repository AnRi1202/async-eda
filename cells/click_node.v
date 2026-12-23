`timescale 1ns/1ps
// Two-phase click controller for one node of the control network (simulation model).
//
//   term[i] = (peer[i] == phase)   EQ[i] = 1   wait for a token of the predecessor
//           = (peer[i] != phase)   EQ[i] = 0   wait until the successor took the last token
//   click   = AND of all terms (and of en when E > 0)
//
// Every phase resets to 0 and toggles once per click. Each term, once true, stays
// true until this node fires, so click rises once per firing.
module click_node #(
    parameter integer N = 1, E = 0,
    parameter [N-1:0] EQ = 0,
    parameter real TG = 0.10, TCQ = 0.10
) (
    input  wire rst_n,
    input  wire [N-1:0] peer,
    input  wire [(E > 0 ? E : 1)-1:0] en,
    output reg  phase,
    output wire click
);
    wire [N-1:0] term = peer ^ {N{phase}} ^ EQ;
    wire fire = (&term) & (E > 0 ? &en : 1'b1);
    assign #(TG) click = fire;
    always @(posedge click or negedge rst_n)
        if (!rst_n) phase <= 1'b0;
        else        phase <= #(TCQ) ~phase;
endmodule
