// Combinational bitonic sorter for eight 8-bit keys, registered at input and output.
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

    reg [7:0] v [0:7];
    reg [7:0] t;
    integer i, j, k, l;

    always @(*) begin
        for (i = 0; i < 8; i = i + 1)
            v[i] = keys_q[i*8 +: 8];
        for (k = 2; k <= 8; k = k * 2) begin
            for (j = k / 2; j > 0; j = j / 2) begin
                for (i = 0; i < 8; i = i + 1) begin
                    l = i ^ j;
                    if (l > i) begin
                        if ((((i & k) == 0) && (v[i] > v[l])) || (((i & k) != 0) && (v[i] < v[l]))) begin
                            t    = v[i];
                            v[i] = v[l];
                            v[l] = t;
                        end
                    end
                end
            end
        end
    end

    integer m;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            keys_out <= 0;
        else
            for (m = 0; m < 8; m = m + 1)
                keys_out[m*8 +: 8] <= v[m];
    end
endmodule
