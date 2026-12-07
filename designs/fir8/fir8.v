// 8-tap direct-form FIR filter, 12-bit signed samples and programmable 12-bit coefficients.
module fir8 (
    input  wire               clk,
    input  wire               rst_n,
    input  wire               coef_we,
    input  wire [2:0]         coef_addr,
    input  wire signed [11:0] coef_in,
    input  wire               in_valid,
    input  wire signed [11:0] x_in,
    output reg  signed [26:0] y_out,
    output reg                out_valid
);
    reg signed [11:0] coef [0:7];
    reg signed [11:0] taps [0:7];
    integer i;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            for (i = 0; i < 8; i = i + 1) begin
                coef[i] <= 0;
                taps[i] <= 0;
            end
        end else begin
            if (coef_we)
                coef[coef_addr] <= coef_in;
            if (in_valid) begin
                taps[0] <= x_in;
                for (i = 1; i < 8; i = i + 1)
                    taps[i] <= taps[i-1];
            end
        end
    end

    reg signed [26:0] acc;
    always @(*) begin
        acc = 0;
        for (i = 0; i < 8; i = i + 1)
            acc = acc + taps[i] * coef[i];
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            y_out     <= 0;
            out_valid <= 1'b0;
        end else begin
            y_out     <= acc;
            out_valid <= in_valid;
        end
    end
endmodule
