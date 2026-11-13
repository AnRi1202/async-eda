// 4 段のシフトレジスタ（同期版）。フェーズ 1 の最初の参照設計の入力。
//   r0 <= din, r1 <= r0, r2 <= r1, r3 <= r2, dout = r3
module fifo4 (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [7:0] din,
    output wire [7:0] dout
);
    reg [7:0] r0, r1, r2, r3;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            r0 <= 8'd0; r1 <= 8'd0; r2 <= 8'd0; r3 <= 8'd0;
        end else begin
            r0 <= din; r1 <= r0; r2 <= r1; r3 <= r2;
        end
    assign dout = r3;
endmodule
