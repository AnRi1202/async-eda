// Request delay line on gf180mcu_fd_sc_mcu9t5v0 (N delay buffers). See ../delay_line.v.
module delay_line #(
    parameter integer N  = 1,
    parameter         TD = 0
) (
    input  wire a,
    output wire y
);
    wire [N:0] t;
    assign t[0] = a;
    genvar i;
    generate
        for (i = 0; i < N; i = i + 1) begin : stage
            gf180mcu_fd_sc_mcu9t5v0__dlya_2 u_dly (.I(t[i]), .Z(t[i+1]));
        end
    endgenerate
    assign y = t[N];
endmodule
