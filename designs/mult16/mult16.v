// 16x16 signed/unsigned multiplier with registered inputs and outputs.
module mult16 (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        is_signed,
    input  wire [15:0] a,
    input  wire [15:0] b,
    output reg  [31:0] p
);
    reg [15:0] a_q, b_q;
    reg        s_q;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            a_q <= 0;
            b_q <= 0;
            s_q <= 0;
        end else begin
            a_q <= a;
            b_q <= b;
            s_q <= is_signed;
        end
    end

    wire signed [16:0] sa = {s_q & a_q[15], a_q};
    wire signed [16:0] sb = {s_q & b_q[15], b_q};
    wire signed [33:0] prod = sa * sb;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            p <= 0;
        else
            p <= prod[31:0];
    end
endmodule
