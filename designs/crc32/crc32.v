// CRC-32 (IEEE 802.3, reflected) processing a full 32-bit word per cycle.
module crc32 (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        init,
    input  wire        valid,
    input  wire [31:0] data,
    output wire [31:0] crc_out
);
    reg [31:0] crc;

    function [31:0] crc_word;
        input [31:0] c;
        input [31:0] d;
        integer k;
        reg [31:0] r;
        begin
            r = c;
            for (k = 0; k < 32; k = k + 1)
                r = (r[0] ^ d[k]) ? ((r >> 1) ^ 32'hEDB88320) : (r >> 1);
            crc_word = r;
        end
    endfunction

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            crc <= 32'hFFFFFFFF;
        else if (init)
            crc <= 32'hFFFFFFFF;
        else if (valid)
            crc <= crc_word(crc, data);
    end

    assign crc_out = ~crc;
endmodule
