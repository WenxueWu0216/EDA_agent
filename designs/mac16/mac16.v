// 16x16 multiply-accumulate with a 40-bit accumulator and saturation on readout.
module mac16 (
    input  wire               clk,
    input  wire               rst_n,
    input  wire               clear,
    input  wire               en,
    input  wire signed [15:0] a,
    input  wire signed [15:0] b,
    output reg  signed [31:0] acc_sat,
    output reg                overflow
);
    reg signed [15:0] a_q, b_q;
    reg               en_q;
    reg signed [39:0] acc;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            a_q  <= 0;
            b_q  <= 0;
            en_q <= 1'b0;
        end else begin
            a_q  <= a;
            b_q  <= b;
            en_q <= en;
        end
    end

    wire signed [39:0] next_acc = acc + a_q * b_q;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            acc <= 0;
        else if (clear)
            acc <= 0;
        else if (en_q)
            acc <= next_acc;
    end

    wire pos_ovf = !acc[39] && (acc[38:31] != 8'h00);
    wire neg_ovf =  acc[39] && (acc[38:31] != 8'hFF);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            acc_sat  <= 0;
            overflow <= 1'b0;
        end else begin
            acc_sat  <= pos_ovf ? 32'sh7FFFFFFF : neg_ovf ? -32'sh80000000 : acc[31:0];
            overflow <= pos_ovf | neg_ovf;
        end
    end
endmodule
