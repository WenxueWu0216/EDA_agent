// Iterative 32-bit GCD (subtract-and-swap), with valid/ready handshake.
module gcd32 (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    input  wire [31:0] a_in,
    input  wire [31:0] b_in,
    output reg  [31:0] result,
    output reg         done,
    output wire        busy
);
    reg [31:0] a, b;
    reg        running;
    assign busy = running;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            a       <= 0;
            b       <= 0;
            running <= 1'b0;
            result  <= 0;
            done    <= 1'b0;
        end else begin
            done <= 1'b0;
            if (!running) begin
                if (start) begin
                    a       <= a_in;
                    b       <= b_in;
                    running <= 1'b1;
                end
            end else if (b == 0) begin
                result  <= a;
                done    <= 1'b1;
                running <= 1'b0;
            end else if (a < b) begin
                a <= b;
                b <= a;
            end else begin
                a <= a - b;
            end
        end
    end
endmodule
