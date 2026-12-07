// UART transmitter + receiver with a programmable baud divider and 16x oversampling.
module uart (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [15:0] baud_div,
    input  wire        tx_start,
    input  wire [7:0]  tx_data,
    output reg         tx,
    output wire        tx_busy,
    input  wire        rx,
    output reg  [7:0]  rx_data,
    output reg         rx_valid,
    output reg         rx_error
);
    // Oversampling tick generator.
    reg [15:0] tick_cnt;
    wire tick = (tick_cnt == baud_div);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) tick_cnt <= 0;
        else if (tick) tick_cnt <= 0;
        else tick_cnt <= tick_cnt + 1'b1;
    end

    // Transmitter: start bit, 8 data bits, parity, stop bit.
    reg [3:0]  tx_os;
    reg [3:0]  tx_bit;
    reg [10:0] tx_shift;
    reg        tx_active;
    assign tx_busy = tx_active;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tx        <= 1'b1;
            tx_os     <= 0;
            tx_bit    <= 0;
            tx_shift  <= 11'h7ff;
            tx_active <= 1'b0;
        end else if (!tx_active) begin
            tx <= 1'b1;
            if (tx_start) begin
                tx_shift  <= {1'b1, ^tx_data, tx_data, 1'b0};
                tx_active <= 1'b1;
                tx_os     <= 0;
                tx_bit    <= 0;
            end
        end else if (tick) begin
            tx <= tx_shift[0];
            if (tx_os == 4'd15) begin
                tx_os    <= 0;
                tx_shift <= {1'b1, tx_shift[10:1]};
                if (tx_bit == 4'd10)
                    tx_active <= 1'b0;
                else
                    tx_bit <= tx_bit + 1'b1;
            end else begin
                tx_os <= tx_os + 1'b1;
            end
        end
    end

    // Receiver with a 2-flop synchronizer and majority vote over three mid-bit samples.
    reg [1:0] rx_sync;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) rx_sync <= 2'b11;
        else rx_sync <= {rx_sync[0], rx};
    end
    wire rx_s = rx_sync[1];

    reg [3:0] rx_os;
    reg [3:0] rx_bit;
    reg [9:0] rx_shift;
    reg [2:0] votes;
    reg       rx_active;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rx_os     <= 0;
            rx_bit    <= 0;
            rx_shift  <= 0;
            votes     <= 0;
            rx_active <= 1'b0;
            rx_data   <= 0;
            rx_valid  <= 1'b0;
            rx_error  <= 1'b0;
        end else begin
            rx_valid <= 1'b0;
            if (!rx_active) begin
                if (!rx_s) begin
                    rx_active <= 1'b1;
                    rx_os     <= 0;
                    rx_bit    <= 0;
                end
            end else if (tick) begin
                if (rx_os >= 4'd6 && rx_os <= 4'd8)
                    votes <= {votes[1:0], rx_s};
                if (rx_os == 4'd15) begin
                    rx_os    <= 0;
                    rx_shift <= {(votes[0] & votes[1]) | (votes[1] & votes[2]) | (votes[0] & votes[2]), rx_shift[9:1]};
                    if (rx_bit == 4'd10) begin
                        rx_active <= 1'b0;
                        rx_data   <= rx_shift[8:1];
                        rx_valid  <= 1'b1;
                        rx_error  <= (^rx_shift[9:1]) | rx_shift[0];
                    end else begin
                        rx_bit <= rx_bit + 1'b1;
                    end
                end else begin
                    rx_os <= rx_os + 1'b1;
                end
            end
        end
    end
endmodule
