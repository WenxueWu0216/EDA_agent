// Bitonic sorting network for eight 8-bit keys (ascending), registered at input and output.
module sorter8 (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [63:0] keys_in,
    output reg  [63:0] keys_out
);
    reg [63:0] keys_q;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) keys_q <= 0;
        else keys_q <= keys_in;
    end

    // st holds the 7 network columns; column s, lane i is st[s*64 + i*8 +: 8].
    wire [7*64-1:0] st;
    assign st[63:0] = keys_q;

    genvar s, i;
    generate
        for (s = 0; s < 6; s = s + 1) begin : g_stage
            // (block size K, compare distance J) per stage of the 8-input bitonic network
            localparam integer K = (s == 0) ? 2 : (s < 3) ? 4 : 8;
            localparam integer J = (s == 0 || s == 2 || s == 5) ? 1 : (s == 3) ? 4 : 2;
            for (i = 0; i < 8; i = i + 1) begin : g_lane
                localparam integer L = i ^ J;
                if (L > i) begin : g_cmp
                    wire [7:0] a = st[s*64 + i*8 +: 8];
                    wire [7:0] b = st[s*64 + L*8 +: 8];
                    wire swap = ((i & K) != 0) ? (a < b) : (a > b);
                    assign st[(s+1)*64 + i*8 +: 8] = swap ? b : a;
                    assign st[(s+1)*64 + L*8 +: 8] = swap ? a : b;
                end
            end
        end
    endgenerate

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) keys_out <= 0;
        else keys_out <= st[6*64 +: 64];
    end
endmodule
