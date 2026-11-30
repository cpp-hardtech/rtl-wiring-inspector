import contextlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

from utilities import fuzzy_compare_strings

FANOUT_SV = """\
module m(input logic a, output logic x, output logic y);
  assign x = a;
  assign y = a;
endmodule
"""

FANIN_SV = """\
module m(input logic a, input logic b, output logic y);
  assign y = a + b;
endmodule
"""

SENS_SV = """\
module m(input logic clk, input logic rst_n,
         input logic d, output logic q);
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) q <= 1'b0;
    else q <= d;
endmodule
"""

CONST_SV = """\
module m(input logic a, output logic [3:0] y,
         output logic w);
  assign y = 4'hA;
  assign w = a;
endmodule
"""

SPLIT_CONSTANTS_SV = """\
module ties(output wire [1:0] y);
  assign y[0] = 1'b0;
  assign y[1] = 1'b1;
endmodule
module mixed(input wire signal, output wire [1:0] y);
  assign y[0] = 1'b0;
  assign y[1] = signal;
endmodule
module top(input wire signal, output wire lo, hi, mix_lo, mix_hi);
  ties u_ties(.y({hi,lo}));
  mixed u_mixed(.signal, .y({mix_hi,mix_lo}));
endmodule
"""

CONST_STATE_SV = """\
module m(input logic clk, input logic [3:0] d,
         output logic [3:0] mux_value, output logic [4:0] packed_value);
  logic [3:0] q;
  always_ff @(posedge clk) q <= d;
  assign mux_value = q[0] ? q : 4'd3;
  assign packed_value = {q, 1'b1};
endmodule
"""

EXPAND_OPS_SV = """\
module m(input logic [7:0] a, input logic [7:0] b, input logic [7:0] c,
         output logic [7:0] y);
  assign y = (a & b) | c;
endmodule
"""

DOT_SCOPE_SV = """\
module m(input logic a, input logic b, output logic x, output logic y);
  assign x = a;
  assign y = b;
endmodule
"""

COMBINATIONAL_PATHS_SV = """\
module m(input logic clk, a, output logic b, c);
  always_ff @(posedge clk) b <= a;
  assign c = a;
endmodule
"""

SENS_SIMPLE_SV = """\
module m(input logic clk, input logic d, output logic q);
  always_ff @(posedge clk) q <= d;
endmodule
"""

CONST_SIMPLE_SV = """\
module m(output logic [3:0] y);
  assign y = 4'hA;
endmodule
"""

DRIVERS_SV = """\
module m(input logic [3:0] a, input logic [3:0] b, output logic [3:0] y);
  assign y[1:0] = a[1:0];
  assign y[3:2] = b[1:0];
endmodule
"""

# Two instances of the same submodule (cpu and cpu2) so scope-boundary tests
# can distinguish top.cpu from top.cpu2.
FILTER_SV = """\
module sub(input logic clk, input logic d, output logic q);
  logic r;
  always_ff @(posedge clk) r <= d;
  assign q = r;
endmodule
module top(input logic clk, input logic d,
           output logic q1, output logic q2);
  sub cpu(.clk, .d, .q(q1));
  sub cpu2(.clk, .d, .q(q2));
endmodule
"""


DRIVERS_PORT_READ_SV = """\
module m(input logic [3:0] a, output logic [3:0] y, output logic z);
  assign y = a;
  assign z = y[0];
endmodule
"""

DRIVERS_REG_READ_SV = """\
module m(input logic clk, input logic d, output logic q, output logic y);
  logic r;
  always_ff @(posedge clk) r <= d;
  assign q = r;
  assign y = r;
endmodule
"""

SPLIT_PORT_SV = """\
module sub(input logic [1:0] x, output logic [1:0] y);
  assign y[0] = 1'b0;
  assign y[1] = x[1];
endmodule
module top(input logic a, b, output logic c, d);
  sub u(.x({b, a}), .y({d, c}));
endmodule
"""

SPLIT_PATHS_SV = """\
module m(input wire [1:0] a, input wire b,
         output wire [1:0] y, output wire z);
  assign y[0] = a[0];
  assign y[1] = a[1];
  assign z = b;
endmodule
"""

# One register written in two halves yields two split State nodes with the
# same name and location.
SPLIT_REGISTER_SV = """\
module top(input logic clk, input logic [3:0] a, input logic [3:0] b,
           output logic [3:0] x0, output logic [3:0] y0);
  logic [7:0] r0;
  always_ff @(posedge clk) r0[3:0] <= a;
  always_ff @(posedge clk) r0[7:4] <= b;
  assign x0 = r0[3:0];
  assign y0 = r0[7:4];
endmodule
"""

# One register assigned per bit in a single block splits into two State nodes.
SPLIT_STATE_SV = """\
module top(input logic clk, input logic a, input logic b,
           output logic [1:0] q, output logic y);
  always_ff @(posedge clk) begin
    q[0] <= a;
    q[1] <= b;
  end
  assign y = q[1];
endmodule
"""

# A submodule output port and its internal State share the name top.u.q; the
# port fans out to a register clocked by clk2.
SENSITIVITY_SPLIT_SV = """\
module sub(input logic clk1, input logic d, output logic q);
  always_ff @(posedge clk1) q <= d;
endmodule
module top(input logic clk1, input logic clk2, input logic d,
           output logic r);
  logic q;
  sub u(.clk1(clk1), .d(d), .q(q));
  always_ff @(posedge clk2) r <= q;
endmodule
"""

PRIORITY_SV = """\
module m(input logic a, input logic b, output logic x, output logic y);
  assign x = a;
  assign y = b;
endmodule
"""

INOUT_SV = """\
module bbx(inout wire [3:0] p);
  assign p = 4'h0;
endmodule
module top(inout wire [3:0] io, output logic [3:0] q);
  bbx u (.p(io));
  assign q = io;
endmodule
"""

BLACKBOX_SV = """\
module sub(input logic a, output logic y);
  logic t;
  assign t = ~a;
  assign y = t;
endmodule
module top(input logic i, output logic o);
  sub u(.a(i), .y(o));
endmodule
"""

# No procedural or continuous blocks: the build defers zero blocks.
ZERO_DEFERRED_SV = """\
module leaf(input logic a, output logic b);
endmodule
module top(input logic a);
  leaf u(.a(a));
endmodule
"""

class DriverTests(unittest.TestCase):
    executable = ...

    def run_tool(self, *args, source=None, check=True):
        """Invoke rtl-wiring-inspector with the given arguments.

        If source is given, write it to a temporary .sv file and pass its
        path as the first argument. Assert a zero exit status unless
        check is False. Return the CompletedProcess.
        """
        with contextlib.ExitStack() as stack:
            if source is not None:
                sv = tempfile.NamedTemporaryFile(suffix=".sv", mode="w", delete=False)
                stack.callback(os.unlink, sv.name)
                sv.write(source)
                sv.close()
                args = (sv.name, *args)
            result = subprocess.run(
                [self.executable, *args], capture_output=True, text=True
            )
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def assert_fails(self, *args):
        """Assert the tool exits non-zero for the given arguments."""
        self.assertNotEqual(self.run_tool(*args, check=False).returncode, 0)

    @staticmethod
    @contextlib.contextmanager
    def temp_path(suffix):
        """Yield a temporary file path, removed on exit."""
        f = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
        f.close()
        try:
            yield f.name
        finally:
            os.unlink(f.name)

    @staticmethod
    def _canonical_netlist(netlist):
        """
        Renumber node IDs by position so that two netlists compare equal
        regardless of how IDs happened to be allocated.
        """
        ordinals = {}
        for ordinal, node in enumerate(netlist["nodes"]):
            ordinals[node["id"]] = ordinal
            node["id"] = ordinal
        for edge in netlist["edges"]:
            edge["source"] = ordinals[edge["source"]]
            edge["target"] = ordinals[edge["target"]]
        return netlist

    @staticmethod
    def _parse_stats(output):
        """Extract and parse the JSON stats line from a captured stream."""
        for line in output.splitlines():
            line = line.strip()
            if line.startswith("{") and "time_seconds" in line:
                return json.loads(line)
        return None

    def test_help(self):
        self.assertIn("USAGE:", self.run_tool("--help").stdout)

    def test_version(self):
        self.assertIn("rtl-wiring-inspector version", self.run_tool("--version").stdout)

    def test_rca_path(self):
        r = self.run_tool(
            "rca.sv", "--from", "rca.i_op0", "--to", "rca.o_sum", "--no-colours"
        )
        # The exact path found depends on node ordering, which is
        # non-deterministic with parallel DFA execution. Verify that a valid
        # path was found by checking the start, end, and key intermediate
        # elements.
        self.assertIn("note: input port i_op0", r.stdout)
        self.assertIn("note: output port o_sum", r.stdout)
        self.assertIn("note: assignment", r.stdout)
        self.assertIn("rca.sum_q", r.stdout)
        self.assertIn("rca.o_sum", r.stdout)

    def test_procedural_read_crosses_driver_ranges(self):
        source = """\
module top(input logic [3:0] upper_i, lower_i,
           output logic [3:0] crossing_o, upper_o);
  logic [7:0] data;
  always_comb begin
    data[7:4] = upper_i;
    data[3:0] = lower_i;
    crossing_o = data[5:2];
    upper_o = data[7:4];
  end
endmodule
"""
        for flags in ((), ("--no-resolve-assign-bits",)):
            for origin, target, bits in (
                ("upper_i", "crossing_o", "[5:4]"),
                ("lower_i", "crossing_o", "[3:2]"),
                ("upper_i", "upper_o", "[7:4]"),
            ):
                with self.subTest(flags=flags, origin=origin, target=target):
                    result = self.run_tool(
                        "--from",
                        f"top.{origin}",
                        "--to",
                        f"top.{target}",
                        "--no-colours",
                        *flags,
                        source=source,
                    )
                    self.assertIn(f"note: value top.data{bits}", result.stdout)

            result = self.run_tool(
                "--from",
                "top.lower_i",
                "--to",
                "top.upper_o",
                *flags,
                source=source,
                check=False,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("no path between top.lower_i and top.upper_o", result.stderr)

    def test_rca_registers(self):
        r = self.run_tool("rca.sv", "--report-registers")
        self.assertTrue(
            fuzzy_compare_strings(
                """
Name       Location
rca.sum_q  rca.sv:12:23
rca.co_q   rca.sv:13:23
""",
                r.stdout,
            )
        )

    def test_comb_loop(self):
        r = self.run_tool("comb-loop.sv", "--comb-loops", "--no-colours")
        self.assertTrue(
            fuzzy_compare_strings(
                """
Combinational loop detected:

comb-loop.sv:3:16: note: input port x
module t(input x, output y);
               ^
comb-loop.sv:3:16: note: value m.t.x[0]
module t(input x, output y);
               ^
comb-loop.sv:4:10: note: assignment
  assign y = x;
         ^
comb-loop.sv:3:26: note: value m.t.y[0]
module t(input x, output y);
                         ^
comb-loop.sv:3:26: note: output port y
module t(input x, output y);
                         ^
comb-loop.sv:8:11: note: value m.b[0]
  wire a, b;
          ^
comb-loop.sv:10:10: note: assignment
  assign a = b;
         ^
comb-loop.sv:8:8: note: value m.a[0]
  wire a, b;
       ^
comb-loop.sv:3:16: note: input port x
module t(input x, output y);
               ^
""",
                r.stdout,
            )
        )

    def test_no_comb_loop(self):
        r = self.run_tool("rca.sv", "--comb-loops", "--no-colours")
        self.assertIn("No combinational loops detected in the design.", r.stdout)

    def test_save_netlist(self):
        with self.temp_path(".json") as netlist:
            self.run_tool("rca.sv", "--save-netlist", netlist)
            with open(netlist) as f:
                data = json.load(f)
        self.assertEqual(data["version"], 4)
        self.assertIn("fileTable", data)
        self.assertIn("nodes", data)
        self.assertIn("edges", data)
        self.assertGreater(len(data["nodes"]), 0)
        self.assertGreater(len(data["edges"]), 0)

    def test_load_netlist_path(self):
        with self.temp_path(".json") as netlist:
            self.run_tool("rca.sv", "--save-netlist", netlist)
            r = self.run_tool(
                "--load-netlist", netlist, "--from", "rca.i_op0", "--to", "rca.o_sum"
            )
        self.assertIn("input port i_op0", r.stdout)
        self.assertIn("output port o_sum", r.stdout)

    def test_load_netlist_comb_loops(self):
        with self.temp_path(".json") as netlist:
            self.run_tool("comb-loop.sv", "--save-netlist", netlist)
            r = self.run_tool("--load-netlist", netlist, "--comb-loops")
        self.assertIn("Combinational loop detected:", r.stdout)
        notes = [line for line in r.stdout.splitlines() if ": note: " in line]
        self.assertIn("note: value m.a[0]", notes[-2])
        self.assertEqual(notes[0], notes[-1])

    def test_load_netlist_registers(self):
        with self.temp_path(".json") as netlist:
            self.run_tool("rca.sv", "--save-netlist", netlist)
            r = self.run_tool("--load-netlist", netlist, "--report-registers")
        self.assertIn("rca.sum_q", r.stdout)
        self.assertIn("rca.co_q", r.stdout)

    def test_save_after_load_round_trip(self):
        """Reloading a saved netlist and saving it again reproduces it."""
        with self.temp_path(".json") as first, self.temp_path(".json") as second:
            self.run_tool("rca.sv", "--save-netlist", first)
            self.run_tool("--load-netlist", first, "--save-netlist", second)
            with open(first) as f:
                original = self._canonical_netlist(json.load(f))
            with open(second) as f:
                reloaded = self._canonical_netlist(json.load(f))
        self.assertEqual(original, reloaded)

    def test_stats_json_full_build(self):
        r = self.run_tool("rca.sv", "--report-registers", "--stats-json")
        stats = self._parse_stats(r.stderr)
        self.assertIsNotNone(stats)
        times = stats["time_seconds"]
        for phase in ("parsing", "elaboration", "analysis", "netlist"):
            self.assertIsInstance(times[phase], float)
            self.assertGreater(times[phase], 0)
        self.assertIsInstance(stats["peak_rss_bytes"], int)
        self.assertGreater(stats["peak_rss_bytes"], 0)
        self.assertEqual(stats["graph_source"], "built")
        # Register output should still be present, and stdout must stay free
        # of statistics.
        self.assertIn("rca.sum_q", r.stdout)
        self.assertIsNone(self._parse_stats(r.stdout))

    def test_explicitly_disabled_statistics_are_not_emitted(self):
        for flags, human, machine in (
            (("--stats=false", "--stats-json=false"), False, False),
            (("--stats=false", "--stats-json"), False, True),
            (("--stats", "--stats-json=false"), True, False),
        ):
            with self.subTest(flags=flags):
                r = self.run_tool("rca.sv", "--find", "rca.i_*", *flags)
                self.assertIn("rca.i_op0", r.stdout)
                self.assertEqual("Phase Timing" in r.stderr, human)
                self.assertEqual(self._parse_stats(r.stderr) is not None, machine)

    def test_explicitly_disabled_reports_do_not_preempt_path(self):
        r = self.run_tool(
            "rca.sv",
            "--report-registers=false",
            "--comb-loops=false",
            "--from",
            "rca.i_op0",
            "--to",
            "rca.o_sum",
            "--format",
            "json",
        )
        steps = json.loads(r.stdout)
        self.assertTrue(steps, r.stdout)
        self.assertEqual(steps[0].get("path"), "rca.i_op0")
        self.assertEqual(steps[-1].get("path"), "rca.o_sum")

    def test_explicitly_disabled_flags_do_not_select_an_action(self):
        for flag in ("--report-registers", "--comb-loops", "--stats", "--stats-json"):
            with self.subTest(flag=flag):
                r = self.run_tool("rca.sv", f"{flag}=false", check=False)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertEqual(r.stdout, "")
                self.assertIn("no action specified", r.stderr)

    def test_stats_json_not_present_without_flag(self):
        """Stats JSON is not emitted when --stats-json is not specified."""
        r = self.run_tool("rca.sv", "--report-registers")
        self.assertIsNone(self._parse_stats(r.stdout))
        self.assertIsNone(self._parse_stats(r.stderr))

    def test_find_wildcard(self):
        r = self.run_tool("rca.sv", "--find", "rca.i_*")
        for name in ("rca.i_clk", "rca.i_rst", "rca.i_op0", "rca.i_op1"):
            self.assertIn(name, r.stdout)
        self.assertNotIn("rca.o_sum", r.stdout)

    def test_find_wildcard_no_match(self):
        # A pattern with no matches is not an error.
        self.run_tool("rca.sv", "--find", "nonexistent.*")

    def test_find_regex(self):
        r = self.run_tool("rca.sv", "--find-regex", r"rca\.o_.*")
        self.assertIn("rca.o_sum", r.stdout)
        self.assertIn("rca.o_co", r.stdout)
        self.assertNotIn("rca.i_clk", r.stdout)

    def test_fan_out(self):
        r = self.run_tool("--fan-out", "m.a", source=FANOUT_SV)
        self.assertIn("m.x", r.stdout)
        self.assertIn("m.y", r.stdout)

    def test_fan_in(self):
        r = self.run_tool("--fan-in", "m.y", source=FANIN_SV)
        self.assertIn("m.a", r.stdout)
        self.assertIn("m.b", r.stdout)

    def test_fan_out_nonexistent(self):
        self.assert_fails("rca.sv", "--fan-out", "rca.nonexistent")

    def test_fan_in_nonexistent(self):
        self.assert_fails("rca.sv", "--fan-in", "rca.nonexistent")

    def _write_sv(self, source):
        """Write source to a temp .sv file, returning its path; unlinked on
        test teardown."""
        sv = tempfile.NamedTemporaryFile(suffix=".sv", mode="w", delete=False)
        sv.write(source)
        sv.close()
        self.addCleanup(os.unlink, sv.name)
        return sv.name

    def test_from_alone_aliases_fan_out(self):
        # A lone --from reports the fan-out cone, exactly like --fan-out. Reuse
        # one file so the location column matches; compare as line sets to stay
        # robust to row ordering.
        path = self._write_sv(FANOUT_SV)
        from_out = self.run_tool(path, "--from", "m.a").stdout
        fan_out = self.run_tool(path, "--fan-out", "m.a").stdout
        self.assertEqual(set(from_out.splitlines()), set(fan_out.splitlines()))

    def test_to_alone_aliases_fan_in(self):
        # A lone --to reports the fan-in cone, exactly like --fan-in.
        path = self._write_sv(FANIN_SV)
        to_out = self.run_tool(path, "--to", "m.y").stdout
        fan_in = self.run_tool(path, "--fan-in", "m.y").stdout
        self.assertEqual(set(to_out.splitlines()), set(fan_in.splitlines()))

    def test_from_alone_nonexistent(self):
        self.assert_fails("rca.sv", "--from", "rca.nonexistent")

    def test_scope_restricts_to_subtree(self):
        # --scope keeps only nodes within the subtree, segment-aware so
        # top.cpu excludes the sibling top.cpu2.
        r = self.run_tool("--report-registers", "--scope", "top.cpu", source=FILTER_SV)
        self.assertIn("top.cpu.r", r.stdout)
        self.assertNotIn("top.cpu2.r", r.stdout)

    def test_scope_includes_array_elements(self):
        cases = {
            "top.u_arr": {"top.u_arr[0].i", "top.u_arr[1].i"},
            "top.u_arr[0]": {"top.u_arr[0].i"},
            "top.gen": {"top.gen[0].u_loop.i", "top.gen[1].u_loop.i"},
        }
        for scope, names in cases.items():
            with self.subTest(scope=scope):
                r = self.run_tool(
                    "../report/hierarchy.sv",
                    "--find",
                    "top.**.i",
                    "--scope",
                    scope,
                    "--format",
                    "json",
                )
                self.assertEqual(
                    {entry["name"] for entry in json.loads(r.stdout)}, names
                )

    def test_name_glob_filter(self):
        r = self.run_tool("--report-registers", "--name", "**.cpu2.*", source=FILTER_SV)
        self.assertIn("top.cpu2.r", r.stdout)
        self.assertNotIn("top.cpu.r", r.stdout)

    def test_scope_and_name_combine(self):
        # Both filters apply: a node must be in-scope AND match the name.
        r = self.run_tool(
            "--report-registers",
            "--scope",
            "top.cpu2",
            "--name",
            "**.r",
            source=FILTER_SV,
        )
        self.assertIn("top.cpu2.r", r.stdout)
        self.assertNotIn("top.cpu.r", r.stdout)

    def test_scope_no_match_is_empty(self):
        # A scope matching nothing yields an empty table and exits zero.
        r = self.run_tool(
            "--report-registers", "--scope", "top.nonexistent", source=FILTER_SV
        )
        self.assertNotIn("top.cpu.r", r.stdout)
        self.assertNotIn("top.cpu2.r", r.stdout)

    def test_scope_filters_fan_out(self):
        # The filters also apply to the cone commands.
        r = self.run_tool(
            "--fan-out", "top.cpu.r", "--scope", "top.cpu", source=FILTER_SV
        )
        self.assertNotIn("top.cpu2", r.stdout)

    def test_sensitivity(self):
        r = self.run_tool("--sensitivity", "m.q", source=SENS_SV)
        self.assertIn("m.clk", r.stdout)
        self.assertIn("PosEdge", r.stdout)
        self.assertIn("m.rst_n", r.stdout)
        self.assertIn("NegEdge", r.stdout)

    def test_sensitivity_nonexistent(self):
        self.assert_fails("rca.sv", "--sensitivity", "rca.nonexistent")

    def test_constant_drivers(self):
        # A tied-off output reports its constant value.
        r = self.run_tool("--constant-drivers", "m.y", source=CONST_SV)
        self.assertIn("4'b1010", r.stdout)
        # An output driven by an input is not constant-driven.
        r = self.run_tool("--constant-drivers", "m.w", source=CONST_SV)
        self.assertNotIn("'b", r.stdout)

    def test_constant_drivers_nonexistent(self):
        self.assert_fails("rca.sv", "--constant-drivers", "rca.nonexistent")

    def test_constant_drivers_include_all_split_port_slices(self):
        result = self.run_tool(
            "--constant-drivers",
            "top.u_ties.y",
            "--format",
            "json",
            source=SPLIT_CONSTANTS_SV,
        )
        self.assertCountEqual(
            [entry["value"] for entry in json.loads(result.stdout)],
            ["1'b0", "1'b1"],
        )

    def test_constant_drivers_reject_partly_constant_split_port(self):
        result = self.run_tool(
            "--constant-drivers",
            "top.u_mixed.y",
            "--format",
            "json",
            source=SPLIT_CONSTANTS_SV,
        )
        self.assertEqual(json.loads(result.stdout), [])

    def test_constant_drivers_with_register_input(self):
        for name in ("m.mux_value", "m.packed_value"):
            with self.subTest(name=name):
                result = self.run_tool(
                    "--constant-drivers", name, "--format", "json", source=CONST_STATE_SV
                )
                self.assertEqual(json.loads(result.stdout), [])

    def test_expand_operations_in_path(self):
        r = self.run_tool(
            "--expand-operations",
            "--from",
            "m.a",
            "--to",
            "m.y",
            "--no-colours",
            source=EXPAND_OPS_SV,
        )
        self.assertIn("note: operation & (BitwiseAnd, unsigned 8-bit)", r.stdout)
        self.assertIn("note: operation | (BitwiseOr, unsigned 8-bit)", r.stdout)

    def test_operations_absent_without_flag(self):
        r = self.run_tool(
            "--from", "m.a", "--to", "m.y", "--no-colours", source=EXPAND_OPS_SV
        )
        self.assertNotIn("note: operation", r.stdout)
        self.assertIn("note: assignment", r.stdout)

    def test_find_format_json(self):
        r = self.run_tool("rca.sv", "--find", "rca.o_sum", "--format", "json")
        data = json.loads(r.stdout)
        self.assertTrue(any(entry["name"] == "rca.o_sum" for entry in data))
        self.assertIn("location", data[0])

    def test_report_registers_format_json(self):
        r = self.run_tool("rca.sv", "--report-registers", "--format", "json")
        data = json.loads(r.stdout)
        self.assertEqual({entry["name"] for entry in data}, {"rca.sum_q", "rca.co_q"})

    def test_sensitivity_format_json(self):
        r = self.run_tool(
            "--sensitivity", "m.q", "--format", "json", source=SENS_SIMPLE_SV
        )
        data = json.loads(r.stdout)
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["name"], "m.clk")
        self.assertEqual(data[0]["edge"], "PosEdge")

    def test_constant_drivers_format_json(self):
        r = self.run_tool(
            "--constant-drivers", "m.y", "--format", "json", source=CONST_SIMPLE_SV
        )
        data = json.loads(r.stdout)
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["value"], "4'b1010")

    def test_format_output_file(self):
        with self.temp_path(".json") as outfile:
            self.run_tool(
                "rca.sv", "--report-registers", "--format", "json", "-o", outfile
            )
            with open(outfile) as f:
                data = json.load(f)
        self.assertEqual({entry["name"] for entry in data}, {"rca.sum_q", "rca.co_q"})

    def test_format_invalid(self):
        r = self.run_tool(
            "rca.sv", "--find", "rca.o_sum", "--format", "yaml", check=False
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unknown --format value", r.stderr)

    def test_drivers(self):
        # Each contiguous slice of the signal is reported with its driver.
        r = self.run_tool("--drivers", "m.y", source=DRIVERS_SV)
        self.assertIn("[1:0]", r.stdout)
        self.assertIn("[3:2]", r.stdout)
        self.assertIn("assignment", r.stdout)

    def test_drivers_bit_range(self):
        # A bit-range suffix narrows and clips the reported ranges.
        r = self.run_tool("--drivers", "m.y[2]", source=DRIVERS_SV)
        self.assertIn("[2]", r.stdout)
        self.assertNotIn("[1:0]", r.stdout)

    def test_drivers_format_json(self):
        r = self.run_tool("--drivers", "m.y", "--format", "json", source=DRIVERS_SV)
        data = json.loads(r.stdout)
        self.assertEqual({entry["bits"] for entry in data}, {"[1:0]", "[3:2]"})
        self.assertTrue(all(entry["driver"] == "assignment" for entry in data))

    def test_drivers_nonexistent(self):
        self.assert_fails("rca.sv", "--drivers", "rca.nonexistent")

    def test_netlist_dot_full(self):
        # Without a scope selector the whole graph is rendered.
        r = self.run_tool("--netlist-dot", "-", source=DOT_SCOPE_SV)
        self.assertIn("digraph", r.stdout)
        for name in ("port a", "port b", "port x", "port y"):
            self.assertIn(name, r.stdout)

    def test_netlist_dot_scoped_fan_out(self):
        # Scoping to a fan-out cone excludes the independent b -> y cone.
        r = self.run_tool("--netlist-dot", "-", "--fan-out", "m.a", source=DOT_SCOPE_SV)
        self.assertIn("port a", r.stdout)
        self.assertIn("port x", r.stdout)
        self.assertNotIn("port b", r.stdout)
        self.assertNotIn("port y", r.stdout)

    def test_netlist_dot_scoped_fan_in(self):
        r = self.run_tool("--netlist-dot", "-", "--fan-in", "m.x", source=DOT_SCOPE_SV)
        self.assertIn("port a", r.stdout)
        self.assertIn("port x", r.stdout)
        self.assertNotIn("port y", r.stdout)

    def test_netlist_dot_scoped_path(self):
        r = self.run_tool(
            "--netlist-dot", "-", "--from", "m.a", "--to", "m.x", source=DOT_SCOPE_SV
        )
        self.assertIn("port a", r.stdout)
        self.assertIn("port x", r.stdout)
        self.assertNotIn("port y", r.stdout)

    def test_netlist_dot_scoped_no_path(self):
        r = self.run_tool(
            "--netlist-dot",
            "-",
            "--from",
            "m.a",
            "--to",
            "m.y",
            source=DOT_SCOPE_SV,
            check=False,
        )
        self.assertNotEqual(r.returncode, 0)

    def test_netlist_dot_scoped_from_alone(self):
        # A lone --from scopes the DOT output to the reachable fan-out cone.
        r = self.run_tool("--netlist-dot", "-", "--from", "m.a", source=DOT_SCOPE_SV)
        self.assertIn("port a", r.stdout)
        self.assertIn("port x", r.stdout)
        self.assertNotIn("port b", r.stdout)
        self.assertNotIn("port y", r.stdout)

    def test_netlist_dot_scoped_to_alone(self):
        # A lone --to scopes the DOT output to the reachable fan-in cone.
        r = self.run_tool("--netlist-dot", "-", "--to", "m.x", source=DOT_SCOPE_SV)
        self.assertIn("port a", r.stdout)
        self.assertIn("port x", r.stdout)
        self.assertNotIn("port y", r.stdout)


    def test_drivers_read_edge_is_not_a_driver(self):
        # Reading an output port annotates the edge with the port name, but
        # that edge is not a driver of the port itself.
        r = self.run_tool("--drivers", "m.y", source=DRIVERS_PORT_READ_SV)
        self.assertIn("[3:0]", r.stdout)
        self.assertIn("assignment", r.stdout)
        self.assertNotIn("output port m.y", r.stdout)
        rows = [line for line in r.stdout.splitlines()[1:] if line.strip()]
        self.assertEqual(len(rows), 1)

    def test_drivers_register_read_edge_is_not_a_driver(self):
        # A register read by other logic must not be reported as its own
        # driver.
        r = self.run_tool("--drivers", "m.r", source=DRIVERS_REG_READ_SV)
        self.assertIn("assignment", r.stdout)
        self.assertNotIn("register m.r", r.stdout)

    def test_drivers_register_json_has_no_self_row(self):
        r = self.run_tool(
            "--drivers", "m.r", "--format", "json", source=DRIVERS_REG_READ_SV
        )
        data = json.loads(r.stdout)
        self.assertTrue(data)
        self.assertTrue(all(entry["driver"] != "register m.r" for entry in data))

    def test_drivers_internal_signal(self):
        # An internal wire/reg has no node of its own but its drivers are
        # recorded on the annotated edges.
        r = self.run_tool("rca.sv", "--drivers", "rca.carry")
        self.assertIn("assignment", r.stdout)
        self.assertIn("[0]", r.stdout)
        self.assertIn("[7]", r.stdout)

    def test_drivers_internal_signal_bit_range(self):
        r = self.run_tool("rca.sv", "--drivers", "rca.carry[3]")
        self.assertIn("[3]", r.stdout)
        self.assertNotIn("[0]", r.stdout)

    def test_split_port_path(self):
        # The two split nodes of x have to be tried as path starts.
        r = self.run_tool(
            "--from", "top.u.x", "--to", "top.u.y", "--no-colours",
            source=SPLIT_PORT_SV,
        )
        self.assertIn("input port x", r.stdout)
        self.assertIn("output port y", r.stdout)

    def test_split_port_fan_out_union(self):
        r = self.run_tool("--fan-out", "top.u.x", source=SPLIT_PORT_SV)
        self.assertIn("top.d", r.stdout)
        self.assertNotIn("top.c", r.stdout)

    def test_split_port_fan_in_union(self):
        r = self.run_tool("--fan-in", "top.u.y", source=SPLIT_PORT_SV)
        self.assertIn("top.b", r.stdout)
        self.assertNotIn("top.a", r.stdout)

    def test_split_port_cones_accept_bit_ranges(self):
        def names(design, selector, spec):
            report = self.run_tool(*design, "--format", "json", selector, spec)
            return {row["name"] for row in json.loads(report.stdout)}

        path = self._write_sv(SPLIT_PORT_SV)
        with self.temp_path(".json") as netlist:
            self.run_tool(path, "--save-netlist", netlist)
            for design in ((path,), ("--load-netlist", netlist)):
                for option, alias, root, other_end in (
                    ("--fan-out", "--from", "top.u.x", "top.d"),
                    ("--fan-in", "--to", "top.u.y", "top.b"),
                ):
                    with self.subTest(design=design, option=option):
                        selected = names(design, option, root + "[1]")
                        self.assertIn(other_end, selected)
                        self.assertNotIn(other_end, names(design, option, root + "[0]"))
                        self.assertEqual(selected, names(design, alias, root + "[1]"))
                        self.assertEqual(
                            names(design, option, root + "[1:0]"),
                            names(design, option, root),
                        )

    def test_split_port_cone_bit_range_dot(self):
        path = self._write_sv(SPLIT_PORT_SV)
        query = (path, "--netlist-dot", "-", "--fan-out")
        bit_one = self.run_tool(*query, "top.u.x[1]").stdout
        bit_zero = self.run_tool(*query, "top.u.x[0]").stdout
        self.assertIn("port d", bit_one)
        self.assertNotIn("port d", bit_zero)

        missing = self.run_tool(path, "--fan-in", "top.u.y[2]", check=False)
        self.assertEqual(missing.returncode, 1)
        self.assertIn("could not find node: top.u.y[2]", missing.stderr)

    def test_split_port_cones_are_not_duplicated(self):
        # A split signal contributes once per name, not once per node.
        r = self.run_tool("--fan-out", "top.u.x", source=SPLIT_PORT_SV)
        rows = [line for line in r.stdout.splitlines()[1:] if line.strip()]
        self.assertEqual(len(rows), len(set(rows)))

    def test_split_register_path_is_stable_across_threads(self):
        for threads in ("1", "2", "8"):
            r = self.run_tool(
                "-j", threads, "--from", "top.r0", "--to", "top.y0",
                "--no-colours", source=SPLIT_REGISTER_SV,
            )
            self.assertIn("top.y0", r.stdout)

    def test_find_dedupes_split_nodes(self):
        r = self.run_tool("--find", "top.u.x*", source=SPLIT_PORT_SV)
        rows = [line for line in r.stdout.splitlines()[1:] if line.strip()]
        self.assertEqual(len(rows), 1)
        self.assertIn("top.u.x", rows[0])

    def test_find_json_dedupes_split_nodes(self):
        r = self.run_tool(
            "--find", "top.u.x*", "--format", "json", source=SPLIT_PORT_SV
        )
        data = json.loads(r.stdout)
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["name"], "top.u.x")

    def test_report_registers_dedupes_split_state(self):
        r = self.run_tool("--report-registers", source=SPLIT_STATE_SV)
        rows = [line for line in r.stdout.splitlines()[1:] if line.strip()]
        self.assertEqual(len(rows), 1)
        self.assertIn("top.q", rows[0])

    def test_sensitivity_prefers_state_over_same_named_port(self):
        # top.u.q is both the submodule output port and the register State.
        # Only the register's own clock edge belongs to the answer; the port
        # fans out into the top-level register clocked by clk2.
        r = self.run_tool(
            "--sensitivity", "top.u.q", source=SENSITIVITY_SPLIT_SV
        )
        self.assertIn("top.u.clk1", r.stdout)
        self.assertNotIn("top.clk2", r.stdout)

    def test_from_with_explicit_fan_in(self):
        # An explicit --fan-in wins over aliasing --from to a fan-out.
        path = self._write_sv(PRIORITY_SV)
        expected = self.run_tool(path, "--fan-in", "m.y").stdout
        r = self.run_tool(path, "--from", "m.a", "--fan-in", "m.y")
        self.assertEqual(set(r.stdout.splitlines()), set(expected.splitlines()))
        self.assertNotIn("m.x", r.stdout)

    def test_to_with_explicit_fan_out(self):
        path = self._write_sv(PRIORITY_SV)
        expected = self.run_tool(path, "--fan-out", "m.a").stdout
        r = self.run_tool(path, "--to", "m.y", "--fan-out", "m.a")
        self.assertEqual(set(r.stdout.splitlines()), set(expected.splitlines()))

    def test_save_netlist_write_failure(self):
        path = "/nonexistent-dir-xyz/out.json"
        r = self.run_tool("rca.sv", "--save-netlist", path, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("could not write file", r.stderr)
        self.assertIn(path, r.stderr)
        self.assertNotIn("basic_ios", r.stderr)

    def test_output_write_failure(self):
        path = "/nonexistent-dir-xyz/out.txt"
        r = self.run_tool(
            "rca.sv", "--report-registers", "-o", path, check=False
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("could not write file", r.stderr)
        self.assertIn(path, r.stderr)
        self.assertNotIn("basic_ios", r.stderr)

    def test_redirected_output_has_no_colours(self):
        # subprocess captures stdout through a pipe, so the default must not
        # emit ANSI escapes.
        r = self.run_tool(
            "rca.sv", "--from", "rca.i_op0", "--to", "rca.o_sum"
        )
        self.assertNotIn("\x1b[", r.stdout)

    @unittest.skipUnless(hasattr(os, "openpty"), "requires a pseudo-terminal")
    def test_path_output_file_colours(self):
        args = ("rca.sv", "--from", "rca.i_op0", "--to", "rca.o_sum")
        plain_report = self.run_tool(*args).stdout.encode("utf-8")
        with self.temp_path(".txt") as path:
            master, slave = os.openpty()
            try:
                for flags in ((), ("--colour",), ("--colour", "--no-colours")):
                    with self.subTest(flags=flags):
                        result = subprocess.run(
                            [self.executable, *args, "-o", path, *flags],
                            stdout=slave,
                            stderr=subprocess.PIPE,
                            env={**os.environ, "TERM": "xterm"},
                            timeout=10,
                        )
                        self.assertEqual(result.returncode, 0, result.stderr)
                        with open(path, "rb") as report:
                            content = report.read()
                        if flags == ("--colour",):
                            self.assertIn(b"\x1b[", content)
                        else:
                            self.assertEqual(content, plain_report)
            finally:
                os.close(slave)
                os.close(master)

    def test_explicit_colour_forces_ansi(self):
        r = self.run_tool(
            "rca.sv", "--from", "rca.i_op0", "--to", "rca.o_sum", "--colour"
        )
        self.assertIn("\x1b[", r.stdout)

    def test_inout_port_path_report(self):
        r = self.run_tool(
            "--from", "top.u.p", "--to", "top.q", "--no-colours",
            source=INOUT_SV,
        )
        self.assertIn("note: inout port p", r.stdout)

    def test_inout_port_path_report_loaded_netlist(self):
        with self.temp_path(".json") as netlist:
            self.run_tool("--save-netlist", netlist, source=INOUT_SV)
            r = self.run_tool(
                "--load-netlist", netlist, "--from", "top.u.p", "--to",
                "top.q", "--no-colours",
            )
        self.assertIn("note: inout port p", r.stdout)
        self.assertIn("note: output port q", r.stdout)

    def test_path_to_same_node(self):
        result = self.run_tool(
            "rca.sv", "--from", "rca.i_op0", "--to", "rca.i_op0", "--format", "json"
        )
        steps = json.loads(result.stdout)
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["type"], "node")
        self.assertEqual(steps[0]["path"], "rca.i_op0")

    def test_path_format_json(self):
        r = self.run_tool(
            "rca.sv", "--from", "rca.i_op0", "--to", "rca.o_sum",
            "--format", "json",
        )
        steps = json.loads(r.stdout)
        nodes = [step for step in steps if step["type"] == "node"]
        edges = [step for step in steps if step["type"] == "edge"]
        self.assertEqual(steps[0]["type"], "node")
        self.assertEqual(steps[-1]["type"], "node")
        self.assertEqual(len(edges), len(nodes) - 1)
        self.assertEqual(nodes[0]["path"], "rca.i_op0")
        self.assertEqual(nodes[-1]["path"], "rca.o_sum")
        for node in nodes:
            self.assertEqual(
                set(node), {"type", "node_kind", "name", "path", "location"}
            )
        for edge in edges:
            self.assertEqual(
                set(edge), {"type", "symbol_path", "bits", "edge_kind"}
            )

    def test_path_format_json_output_file(self):
        with self.temp_path(".json") as outfile:
            self.run_tool(
                "rca.sv", "--from", "rca.i_op0", "--to", "rca.o_sum",
                "--format", "json", "-o", outfile,
            )
            with open(outfile) as f:
                steps = json.load(f)
        self.assertEqual(steps[0]["path"], "rca.i_op0")
        self.assertEqual(steps[-1]["path"], "rca.o_sum")

    def test_all_endpoint_paths_json(self):
        path = self._write_sv(SPLIT_PATHS_SV)
        query = ("--from", "m.a", "--to", "m.y", "--format", "json")
        default = json.loads(self.run_tool(path, *query).stdout)
        all_paths = json.loads(
            self.run_tool(path, *query, "--all-endpoint-paths").stdout
        )
        self.assertEqual(len(all_paths), 2)
        self.assertEqual(all_paths[0], default)
        seen_bits = set()
        for steps in all_paths:
            self.assertEqual(steps[0]["path"], "m.a")
            self.assertEqual(steps[-1]["path"], "m.y")
            bits = [step["bits"] for step in steps if step.get("symbol_path") == "m.y"]
            self.assertEqual(len(bits), 1)
            seen_bits.add(bits[0])
        self.assertEqual(seen_bits, {"[0]", "[1]"})

        with self.temp_path(".json") as netlist, self.temp_path(".json") as output:
            self.run_tool(path, "--save-netlist", netlist)
            self.run_tool(
                "--load-netlist", netlist, *query, "--all-endpoint-paths", "-o", output
            )
            with open(output) as f:
                self.assertEqual(json.load(f), all_paths)

    def test_all_endpoint_paths_text(self):
        result = self.run_tool(
            "--from",
            "m.a",
            "--to",
            "m.y",
            "--all-endpoint-paths",
            "--no-colours",
            source=SPLIT_PATHS_SV,
        )
        first, second = result.stdout.split("Path 2 of 2:")
        self.assertIn("Path 1 of 2:", first)
        self.assertEqual(first.count("note: output port y"), 1)
        self.assertEqual(second.count("note: output port y"), 1)

    def test_all_endpoint_paths_single_or_disconnected(self):
        path = self._write_sv(SPLIT_PATHS_SV)
        query = ("--from", "m.b", "--to", "m.z", "--format", "json")
        default = json.loads(self.run_tool(path, *query).stdout)
        result = self.run_tool(path, *query, "--all-endpoint-paths")
        self.assertEqual(json.loads(result.stdout), [default])

        disconnected = self.run_tool(
            path, "--from", "m.b", "--to", "m.y", "--all-endpoint-paths", check=False
        )
        self.assertEqual(disconnected.returncode, 1)
        self.assertEqual(disconnected.stdout, "")
        self.assertIn("no path between m.b and m.y", disconnected.stderr)

    def test_all_endpoint_paths_requires_two_endpoints(self):
        result = self.run_tool(
            "rca.sv", "--from", "rca.i_op0", "--all-endpoint-paths", check=False
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("--all-endpoint-paths requires --from and --to", result.stderr)

    def test_combinational_only_paths(self):
        path = self._write_sv(COMBINATIONAL_PATHS_SV)
        with self.temp_path(".json") as netlist:
            self.run_tool(path, "--save-netlist", netlist)
            for design in ((path,), ("--load-netlist", netlist)):
                with self.subTest(design=design):
                    query = (*design, "--format", "json", "--from", "m.a")
                    sequential = self.run_tool(*query, "--to", "m.b")
                    self.assertIn(
                        "State",
                        [
                            step.get("node_kind")
                            for step in json.loads(sequential.stdout)
                        ],
                    )
                    rejected = self.run_tool(
                        *query, "--to", "m.b", "--combinational-only", check=False
                    )
                    self.assertEqual(rejected.returncode, 1)
                    self.assertEqual(rejected.stdout, "")
                    self.assertIn("no path between m.a and m.b", rejected.stderr)

                    direct = self.run_tool(
                        *query,
                        "--to",
                        "m.c",
                        "--combinational-only",
                        "--all-endpoint-paths",
                    )
                    paths = json.loads(direct.stdout)
                    self.assertEqual(len(paths), 1)
                    self.assertEqual(paths[0][0]["path"], "m.a")
                    self.assertEqual(paths[0][-1]["path"], "m.c")

    def test_combinational_only_scoped_dot(self):
        path = self._write_sv(COMBINATIONAL_PATHS_SV)
        query = (path, "--from", "m.a", "--combinational-only", "--netlist-dot", "-")
        report = self.run_tool(*query, "--to", "m.c").stdout
        self.assertIn("port c", report)
        self.assertNotIn("port b", report)
        rejected = self.run_tool(*query, "--to", "m.b", check=False)
        self.assertEqual(rejected.returncode, 1)
        self.assertEqual(rejected.stdout, "")
        self.assertIn("no path between m.a and m.b", rejected.stderr)

    def test_combinational_only_requires_two_endpoints(self):
        result = self.run_tool(
            "rca.sv", "--from", "rca.i_op0", "--combinational-only", check=False
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("--combinational-only requires --from and --to", result.stderr)

    def test_path_format_json_loaded_netlist_location(self):
        with self.temp_path(".json") as netlist:
            self.run_tool("rca.sv", "--save-netlist", netlist)
            r = self.run_tool(
                "--load-netlist", netlist, "--from", "rca.i_op0", "--to",
                "rca.o_sum", "--format", "json",
            )
        steps = json.loads(r.stdout)
        first = steps[0]
        self.assertEqual(first["path"], "rca.i_op0")
        self.assertRegex(first["location"], r"^rca\.sv:\d+:\d+$")

    def test_comb_loops_format_json(self):
        r = self.run_tool("comb-loop.sv", "--comb-loops", "--format", "json")
        loops = json.loads(r.stdout)
        self.assertEqual(len(loops), 1)
        loop = loops[0]
        self.assertEqual(set(loop), {"length", "nodes", "edges"})
        self.assertEqual(loop["length"], len(loop["nodes"]))
        # A cycle lists the closing edge as well.
        self.assertEqual(len(loop["edges"]), len(loop["nodes"]))
        for step in loop["nodes"]:
            self.assertEqual(step["type"], "node")
        for step in loop["edges"]:
            self.assertEqual(step["type"], "edge")

    def test_comb_loops_format_json_no_loops(self):
        r = self.run_tool("rca.sv", "--comb-loops", "--format", "json")
        self.assertEqual(json.loads(r.stdout), [])

    def test_comb_loops_json_scope_filter(self):
        r = self.run_tool(
            "comb-loop.sv", "--comb-loops", "--format", "json",
            "--scope", "m.t",
        )
        self.assertEqual(len(json.loads(r.stdout)), 1)
        r = self.run_tool(
            "comb-loop.sv", "--comb-loops", "--format", "json",
            "--scope", "m.nonexistent",
        )
        self.assertEqual(json.loads(r.stdout), [])

    def test_comb_loops_json_output_file(self):
        with self.temp_path(".json") as outfile:
            self.run_tool(
                "comb-loop.sv", "--comb-loops", "--format", "json", "-o",
                outfile,
            )
            with open(outfile) as f:
                loops = json.load(f)
        self.assertEqual(len(loops), 1)

    def test_stats_alone_is_an_action(self):
        r = self.run_tool("rca.sv", "--stats")
        self.assertEqual(r.stdout, "")
        self.assertIn("Phase Timing", r.stderr)

    def test_stats_json_alone_is_an_action(self):
        r = self.run_tool("rca.sv", "--stats-json")
        self.assertEqual(r.stdout, "")
        stats = self._parse_stats(r.stderr)
        self.assertIsNotNone(stats)
        self.assertEqual(stats["graph_source"], "built")

    def test_stats_json_loaded_netlist(self):
        with self.temp_path(".json") as netlist:
            self.run_tool("rca.sv", "--save-netlist", netlist)
            r = self.run_tool(
                "--load-netlist", netlist, "--report-registers", "--stats-json"
            )
        stats = self._parse_stats(r.stderr)
        self.assertIsNotNone(stats)
        self.assertEqual(stats["graph_source"], "loaded")
        self.assertIn("load", stats["time_seconds"])
        self.assertGreater(stats["time_seconds"]["load"], 0)
        self.assertNotIn("netlist_profile", stats)
        self.assertIn("rca.sum_q", r.stdout)
        self.assertIsNone(self._parse_stats(r.stdout))

    def test_stats_human_zero_deferred_blocks(self):
        r = self.run_tool(
            "--report-registers", "--stats", source=ZERO_DEFERRED_SV
        )
        self.assertIn("Netlist Build", r.stderr)
        self.assertNotIn("DFA Tasks", r.stderr)

    def test_blackbox_zero_match_warns(self):
        baseline = self.run_tool("rca.sv", "--report-registers").stdout
        r = self.run_tool(
            "rca.sv", "--black-box", "NOMATCH_XYZ", "--report-registers"
        )
        self.assertIn("matched no instances", r.stderr)
        self.assertIn("NOMATCH_XYZ", r.stderr)
        # A zero-match pattern does not change the netlist.
        self.assertEqual(r.stdout, baseline)

    def test_blackbox_stats_json(self):
        r = self.run_tool(
            "--black-box", "sub", "--report-registers", "--stats-json",
            source=BLACKBOX_SV,
        )
        stats = self._parse_stats(r.stderr)
        self.assertIsNotNone(stats)
        black_boxes = stats["black_boxes"]
        self.assertEqual(black_boxes["patterns"], ["sub"])
        self.assertEqual(black_boxes["matched_paths"], ["top.u"])
        self.assertEqual(black_boxes["unmatched_patterns"], [])

    def test_blackbox_zero_match_stats_json(self):
        r = self.run_tool(
            "--black-box", "NOMATCH_XYZ", "--report-registers", "--stats-json",
            source=BLACKBOX_SV,
        )
        stats = self._parse_stats(r.stderr)
        self.assertIsNotNone(stats)
        black_boxes = stats["black_boxes"]
        self.assertEqual(black_boxes["patterns"], ["NOMATCH_XYZ"])
        self.assertEqual(black_boxes["matched_paths"], [])
        self.assertEqual(black_boxes["unmatched_patterns"], ["NOMATCH_XYZ"])

    def test_blackbox_stats_human_lists_matched_paths(self):
        r = self.run_tool(
            "--black-box", "sub", "--report-registers", "--stats",
            source=BLACKBOX_SV,
        )
        self.assertIn("Black boxes: 1 matched path", r.stderr)
        self.assertIn("top.u", r.stderr)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        DriverTests.executable = sys.argv.pop(1)
    unittest.main()
