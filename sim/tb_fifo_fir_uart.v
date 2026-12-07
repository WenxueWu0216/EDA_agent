`timescale 1ns/1ps
module tb;
    reg clk = 0, rst_n = 0;
    always #5 clk = ~clk;
    integer errors = 0, n, i;

    // FIFO against a queue model
    reg wr_en = 0, rd_en = 0; reg [31:0] wr_data;
    wire [31:0] rd_data, checksum; wire full, empty, almost_full;
    fifo f(.clk(clk), .rst_n(rst_n), .wr_en(wr_en), .wr_data(wr_data), .rd_en(rd_en), .rd_data(rd_data),
           .full(full), .empty(empty), .almost_full(almost_full), .checksum(checksum));
    reg [31:0] q [0:15]; integer head = 0, cnt = 0; reg [31:0] sum = 0, expect_rd; reg did_rd;

    // FIR against a direct-form model
    reg coef_we = 0, in_valid = 0; reg [2:0] coef_addr; reg signed [11:0] coef_in, x_in;
    wire signed [26:0] y_out; wire out_valid;
    fir8 fir(.clk(clk), .rst_n(rst_n), .coef_we(coef_we), .coef_addr(coef_addr), .coef_in(coef_in),
             .in_valid(in_valid), .x_in(x_in), .y_out(y_out), .out_valid(out_valid));
    reg signed [11:0] c [0:7]; reg signed [11:0] tp [0:7]; reg signed [26:0] acc;

    // UART loopback
    wire line; reg tx_start = 0; reg [7:0] tx_data; wire tx_busy, rx_valid, rx_error; wire [7:0] rx_data;
    uart u(.clk(clk), .rst_n(rst_n), .baud_div(16'd3), .tx_start(tx_start), .tx_data(tx_data), .tx(line),
           .tx_busy(tx_busy), .rx(line), .rx_data(rx_data), .rx_valid(rx_valid), .rx_error(rx_error));

    initial begin
        #12 rst_n = 1;
        for (n = 0; n < 4000; n = n + 1) begin
            @(negedge clk);
            wr_en = $random; rd_en = $random; wr_data = $random;
            did_rd = rd_en && cnt > 0;
            if (did_rd) begin expect_rd = q[head]; sum = sum + q[head]; end
            if (full !== (cnt == 16) || empty !== (cnt == 0) || almost_full !== (cnt >= 14)) begin
                errors = errors + 1; $display("FIFO flags cnt=%0d", cnt); end
            @(posedge clk); #1;
            if (wr_en && cnt < 16) begin q[(head + cnt) % 16] = wr_data; cnt = cnt + 1; end
            if (did_rd) begin head = (head + 1) % 16; cnt = cnt - 1;
                if (rd_data !== expect_rd || checksum !== sum) begin errors = errors + 1; $display("FIFO data %h exp %h", rd_data, expect_rd); end
            end
        end
        $display("fifo done errors=%0d", errors);

        for (i = 0; i < 8; i = i + 1) begin
            @(negedge clk); coef_we = 1; coef_addr = i; coef_in = $random; c[i] = coef_in; tp[i] = 0;
        end
        @(negedge clk); coef_we = 0;
        for (n = 0; n < 2000; n = n + 1) begin
            @(negedge clk); in_valid = $random; x_in = $random;
            acc = 0; for (i = 0; i < 8; i = i + 1) acc = acc + tp[i] * c[i];
            @(posedge clk); #1;
            if (y_out !== acc || out_valid !== in_valid) begin errors = errors + 1; if (errors < 5) $display("FIR %0d exp %0d", y_out, acc); end
            if (in_valid) begin for (i = 7; i > 0; i = i - 1) tp[i] = tp[i-1]; tp[0] = x_in; end
        end
        $display("fir done errors=%0d", errors);

        for (n = 0; n < 20; n = n + 1) begin
            @(negedge clk); tx_data = $random; tx_start = 1;
            @(negedge clk); tx_start = 0;
            @(posedge rx_valid); #1;
            if (rx_data !== tx_data || rx_error) begin errors = errors + 1; $display("UART %h exp %h err %b", rx_data, tx_data, rx_error); end
            wait (!tx_busy);
        end
        $display("fifo/fir/uart errors=%0d", errors); $finish;
    end
endmodule
