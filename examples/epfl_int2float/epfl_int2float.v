// Two register boundaries around the unmodified EPFL combinational benchmark.
module epfl_int2float(input clk, rst_n, input [10:0] b, output reg [6:0] y);
    reg [10:0] arg;
    wire [3:0] m;
    wire [2:0] e;
    top core(arg[0], arg[1], arg[2], arg[3], arg[4], arg[5],
             arg[6], arg[7], arg[8], arg[9], arg[10],
             m[0], m[1], m[2], m[3], e[0], e[1], e[2]);
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin arg <= 0; y <= 0; end
        else begin arg <= b; y <= {e, m}; end
endmodule
