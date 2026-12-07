// 32-bit ALU with registered operands and result.
module alu32 (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [3:0]  op,
    input  wire [31:0] a,
    input  wire [31:0] b,
    output reg  [31:0] y,
    output reg         zero,
    output reg         carry
);
    reg [3:0]  op_q;
    reg [31:0] a_q, b_q;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            op_q <= 4'd0;
            a_q  <= 32'd0;
            b_q  <= 32'd0;
        end else begin
            op_q <= op;
            a_q  <= a;
            b_q  <= b;
        end
    end

    reg [32:0] res;
    always @(*) begin
        case (op_q)
            4'd0:  res = {1'b0, a_q} + {1'b0, b_q};
            4'd1:  res = {1'b0, a_q} - {1'b0, b_q};
            4'd2:  res = {1'b0, a_q & b_q};
            4'd3:  res = {1'b0, a_q | b_q};
            4'd4:  res = {1'b0, a_q ^ b_q};
            4'd5:  res = {1'b0, a_q << b_q[4:0]};
            4'd6:  res = {1'b0, a_q >> b_q[4:0]};
            4'd7:  res = {1'b0, $signed(a_q) >>> b_q[4:0]};
            4'd8:  res = {32'd0, $signed(a_q) < $signed(b_q)};
            4'd9:  res = {32'd0, a_q < b_q};
            4'd10: res = {1'b0, {16'd0, a_q[15:0]} * {16'd0, b_q[15:0]}};
            4'd11: res = {1'b0, ~(a_q | b_q)};
            default: res = 33'd0;
        endcase
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            y     <= 32'd0;
            zero  <= 1'b0;
            carry <= 1'b0;
        end else begin
            y     <= res[31:0];
            zero  <= (res[31:0] == 32'd0);
            carry <= res[32];
        end
    end
endmodule
