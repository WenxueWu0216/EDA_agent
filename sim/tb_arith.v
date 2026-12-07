`timescale 1ns/1ps
module tb;
    reg clk = 0, rst_n = 0;
    always #5 clk = ~clk;
    // ALU
    reg [3:0] op; reg [31:0] a, b; wire [31:0] y; wire zero, carry;
    alu32 alu(.clk(clk), .rst_n(rst_n), .op(op), .a(a), .b(b), .y(y), .zero(zero), .carry(carry));
    // multiplier
    reg sg; reg [15:0] ma, mb; wire [31:0] p;
    mult16 mul(.clk(clk), .rst_n(rst_n), .is_signed(sg), .a(ma), .b(mb), .p(p));
    // MAC
    reg clear, en; reg signed [15:0] xa, xb; wire signed [31:0] acc; wire ovf;
    mac16 mac(.clk(clk), .rst_n(rst_n), .clear(clear), .en(en), .a(xa), .b(xb), .acc_sat(acc), .overflow(ovf));
    // GCD
    reg start; reg [31:0] ga, gb; wire [31:0] g; wire done, busy;
    gcd32 gcd(.clk(clk), .rst_n(rst_n), .start(start), .a_in(ga), .b_in(gb), .result(g), .done(done), .busy(busy));

    function [32:0] alu_ref(input [3:0] o, input [31:0] x, input [31:0] z);
        case (o)
            0: alu_ref = {1'b0, x} + {1'b0, z};
            1: alu_ref = {1'b0, x} - {1'b0, z};
            2: alu_ref = x & z;
            3: alu_ref = x | z;
            4: alu_ref = x ^ z;
            5: alu_ref = {1'b0, (x << z[4:0])};
            6: alu_ref = x >> z[4:0];
            7: alu_ref = {1'b0, $signed(x) >>> z[4:0]};
            8: alu_ref = $signed(x) < $signed(z);
            9: alu_ref = x < z;
            10: alu_ref = {1'b0, {16'd0, x[15:0]} * {16'd0, z[15:0]}};
            11: alu_ref = {1'b0, ~(x | z)};
            default: alu_ref = 0;
        endcase
    endfunction
    function [31:0] gcd_ref(input [31:0] x, input [31:0] z);
        reg [31:0] t;
        begin
            while (z != 0) begin t = x % z; x = z; z = t; end
            gcd_ref = x;
        end
    endfunction

    integer n, errors = 0;
    reg [32:0] r;
    reg signed [63:0] macc;
    reg signed [31:0] sat;
    reg [31:0] pexp;
    initial begin
        clear = 0; en = 0; start = 0;
        #12 rst_n = 1;
        for (n = 0; n < 3000; n = n + 1) begin
            @(negedge clk); op = $random % 12; a = $random; b = $random;
            @(negedge clk); @(negedge clk);
            r = alu_ref(op, a, b);
            if (y !== r[31:0] || carry !== r[32] || zero !== (r[31:0] == 0)) begin errors = errors + 1; if (errors < 5) $display("ALU op=%0d %h %h -> %h exp %h", op, a, b, y, r); end
        end
        for (n = 0; n < 3000; n = n + 1) begin
            @(negedge clk); sg = $random; ma = $random; mb = $random;
            @(negedge clk); @(negedge clk);
            if (sg) pexp = $signed(ma) * $signed(mb); else pexp = ma * mb;
            if (p !== pexp) begin errors = errors + 1; if (errors < 5) $display("MUL %b %h %h -> %h", sg, ma, mb, p); end
        end
        // MAC: accumulate random products, compare saturated output
        @(negedge clk); clear = 1; @(negedge clk); clear = 0; macc = 0;
        for (n = 0; n < 500; n = n + 1) begin
            xa = (n < 300) ? $random : 16'sh7fff; xb = (n < 300) ? $random : 16'sh7fff; en = 1;
            @(negedge clk); en = 0;
            macc = macc + xa * xb;
            if (macc > 64'sh7fffffffff) macc = macc - (64'sd1 << 40);
            if (macc < -(64'sd1 <<< 39)) macc = macc + (64'sd1 << 40);
            @(negedge clk); @(negedge clk);
            sat = (macc > 64'sh7fffffff) ? 32'sh7fffffff : (macc < -64'sh80000000) ? -32'sh80000000 : macc[31:0];
            if (acc !== sat || ovf !== (macc > 64'sh7fffffff || macc < -64'sh80000000)) begin errors = errors + 1; if (errors < 5) $display("MAC n=%0d acc=%0d exp %0d", n, acc, sat); end
        end
        for (n = 0; n < 200; n = n + 1) begin
            @(negedge clk); ga = $random & 32'hffff; gb = $random & 32'hfff; start = 1;
            @(negedge clk); start = 0;
            wait (done); @(negedge clk);
            if (g !== gcd_ref(ga, gb)) begin errors = errors + 1; if (errors < 5) $display("GCD %0d %0d -> %0d", ga, gb, g); end
        end
        $display("arith errors=%0d", errors); $finish;
    end
endmodule
