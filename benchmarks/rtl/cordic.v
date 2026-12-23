// Unrolled 12-stage rotation-mode CORDIC, one register rank per iteration.
// A tag travels with the data and the mode input reaches every stage directly.
module cordic (
    input  wire clk, rst_n,
    input  wire hold_i,
    input  wire [3:0] tag_i,
    input  wire signed [13:0] x_i, y_i, z_i,
    output wire [3:0] tag_o,
    output wire signed [15:0] x_o, y_o
);
    localparam S = 12;
    reg signed [15:0] x [0:S], y [0:S];
    reg signed [13:0] z [0:S];
    reg [3:0] tag [0:S];
    function signed [13:0] angle(input integer i);
        case (i)
            0: angle = 2048; 1: angle = 1209; 2: angle = 639; 3: angle = 324; 4: angle = 163; 5: angle = 81;
            6: angle = 41; 7: angle = 20; 8: angle = 10; 9: angle = 5; 10: angle = 3; default: angle = 1;
        endcase
    endfunction
    integer i;
    always @(posedge clk or negedge rst_n)
        if (!rst_n)
            for (i = 0; i <= S; i = i + 1) begin x[i] <= 0; y[i] <= 0; z[i] <= 0; tag[i] <= 0; end
        else if (!hold_i) begin
            x[0] <= x_i; y[0] <= y_i; z[0] <= z_i; tag[0] <= tag_i;
            for (i = 0; i < S; i = i + 1) begin
                x[i+1] <= z[i][13] ? x[i] + (y[i] >>> i) : x[i] - (y[i] >>> i);
                y[i+1] <= z[i][13] ? y[i] - (x[i] >>> i) : y[i] + (x[i] >>> i);
                z[i+1] <= z[i][13] ? z[i] + angle(i) : z[i] - angle(i);
                tag[i+1] <= tag[i];
            end
        end
    assign x_o = x[S];
    assign y_o = y[S];
    assign tag_o = tag[S];
endmodule
