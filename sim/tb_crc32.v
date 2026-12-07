`timescale 1ns/1ps
module tb;
    reg clk = 0, rst_n = 0, init = 0, valid = 0;
    reg [31:0] data;
    wire [31:0] crc_out;
    crc32 dut(.clk(clk), .rst_n(rst_n), .init(init), .valid(valid), .data(data), .crc_out(crc_out));
    always #5 clk = ~clk;
    initial begin
        // CRC-32 of the ASCII bytes "1234" packed little-endian is 0x9BE3E0A3.
        #12 rst_n = 1;
        @(negedge clk) begin valid = 1; data = 32'h34333231; end
        @(negedge clk) valid = 0;
        #1 $display("crc32 %h %s", crc_out, crc_out == 32'h9BE3E0A3 ? "OK" : "BAD");
        $finish;
    end
endmodule
