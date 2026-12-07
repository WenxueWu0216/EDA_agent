// Synchronous FIFO (16 x 32) with occupancy count and almost-full flag.
module fifo #(
    parameter WIDTH = 32,
    parameter DEPTH_LOG2 = 4
) (
    input  wire             clk,
    input  wire             rst_n,
    input  wire             wr_en,
    input  wire [WIDTH-1:0] wr_data,
    input  wire             rd_en,
    output reg  [WIDTH-1:0] rd_data,
    output wire             full,
    output wire             empty,
    output wire             almost_full,
    output reg  [WIDTH-1:0] checksum
);
    localparam DEPTH = 1 << DEPTH_LOG2;

    reg [WIDTH-1:0]    mem [0:DEPTH-1];
    reg [DEPTH_LOG2:0] wptr, rptr;
    wire [DEPTH_LOG2:0] count = wptr - rptr;

    assign full        = count == DEPTH;
    assign empty       = count == 0;
    assign almost_full = count >= DEPTH - 2;

    wire do_wr = wr_en && !full;
    wire do_rd = rd_en && !empty;

    always @(posedge clk) begin
        if (do_wr)
            mem[wptr[DEPTH_LOG2-1:0]] <= wr_data;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wptr     <= 0;
            rptr     <= 0;
            rd_data  <= 0;
            checksum <= 0;
        end else begin
            if (do_wr)
                wptr <= wptr + 1'b1;
            if (do_rd) begin
                rptr     <= rptr + 1'b1;
                rd_data  <= mem[rptr[DEPTH_LOG2-1:0]];
                // Running checksum over everything read out, adds a carry chain on the read path.
                checksum <= checksum + mem[rptr[DEPTH_LOG2-1:0]];
            end
        end
    end
endmodule
