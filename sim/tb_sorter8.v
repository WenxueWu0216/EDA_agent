`timescale 1ns/1ps
module tb;
    reg clk = 0, rst_n = 0;
    reg [63:0] keys_in;
    wire [63:0] keys_out;
    sorter8 dut(.clk(clk), .rst_n(rst_n), .keys_in(keys_in), .keys_out(keys_out));
    always #5 clk = ~clk;
    reg [7:0] k [0:7];
    reg [7:0] t;
    reg [63:0] exp;
    integer n, a, b, errors = 0;
    initial begin
        #12 rst_n = 1;
        for (n = 0; n < 2000; n = n + 1) begin
            keys_in = {$random, $random};
            for (a = 0; a < 8; a = a + 1) k[a] = keys_in[a*8 +: 8];
            for (a = 0; a < 8; a = a + 1)
                for (b = 0; b < 7 - a; b = b + 1)
                    if (k[b] > k[b+1]) begin t = k[b]; k[b] = k[b+1]; k[b+1] = t; end
            for (a = 0; a < 8; a = a + 1) exp[a*8 +: 8] = k[a];
            @(posedge clk); @(posedge clk); #1;
            if (keys_out !== exp) begin errors = errors + 1; if (errors < 5) $display("MISMATCH %h -> %h exp %h", keys_in, keys_out, exp); end
        end
        $display("sorter8 errors=%0d", errors); $finish;
    end
endmodule
