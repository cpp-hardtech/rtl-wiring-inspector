module parameter_leaf #(parameter int WIDTH = 4,
                        parameter logic [3:0] MASK = 4'b10xz,
                        parameter logic [135:0] SIGNATURE = 136'hf123456789abcdef0123456789abcdef0f,
                        parameter type Payload = logic)
                       (input logic [WIDTH-1:0] data);
    localparam int LAST = WIDTH - 1;
    for (genvar i = 0; i < 2; ++i) begin : lane
        localparam int OFFSET = LAST + i;
    end
    if (WIDTH > 4) begin : wide
        localparam int DOUBLE_WIDTH = 2 * WIDTH;
    end
endmodule

module parameter_cfg;
    localparam int BASE_WIDTH = 8;
    localparam string LABEL = "first\nsecond";
    parameter_leaf defaults(.data('0));
    parameter_leaf same_default(.data('0));
    parameter_leaf #(.WIDTH(BASE_WIDTH)) wider(.data('0));
endmodule

module parameter_unused #(parameter int LATENCY = 7);
endmodule
