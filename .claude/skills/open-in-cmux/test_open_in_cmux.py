#!/usr/bin/env python3
"""Tests for open_in_cmux.py. Run: python3 test_open_in_cmux.py

A fake `cmux` is put on PATH. It answers the cmux 2 calls the script makes (identify, session
snapshot, file.open, pane split, terminal close) and logs each call, so no real cmux is touched.
"""
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "open_in_cmux.py")
sys.path.insert(0, HERE)
import open_in_cmux  # noqa: E402


# --- synthetic cmux 2 snapshots (the shapes seen in PLAN18; no real ids) ------------------------

def leaf(pane):
    return {"kind": "leaf", "pane_id": pane, "tab_ids": [], "active_tab_id": None}


def split(direction, first, second):
    return {"kind": "split", "direction": direction, "ratio": 0.5, "first": first, "second": second}


def column(root, dock=None):
    col = {"column_id": "col", "width": 0.5, "root": root}
    if dock:
        col["dock"] = dock
    return col


def viewport(*columns):
    return {"kind": "viewport", "base_width": 0.5, "columns": list(columns)}


CHAT_DOCK = {"edge": "right", "mode": "docked", "pinned": True, "role": "agent_chat"}


def all_panes(node):
    """Every pane in a layout, docked columns included (unlike open_in_cmux.leaf_panes)."""
    if node.get("kind") == "leaf":
        return [node["pane_id"]]
    if node.get("kind") == "split":
        return all_panes(node["first"]) + all_panes(node["second"])
    return [p for c in node.get("columns", []) for p in all_panes(c["root"])]


def md_tab(pane, page="markdown"):
    return {"id": f"tab_md_{pane}", "pane_id": pane, "content_kind": "conversation",
            "content_id": f"browser_{pane}", "name": None, "focused": False,
            "extra": {"conversation": {"page": page, "route": "/x/03_plans/PLAN1.md"}}}


def snapshot(layout, markdown=(), names=None, extra_tabs=()):
    """A snapshot with one screen. Each pane has a terminal tab tab_<pane> / term_<pane>; the panes
    in markdown also have a markdown tab."""
    names = names or {}
    panes = all_panes(layout)
    tabs = [{"id": f"tab_{p}", "pane_id": p, "content_kind": "terminal", "content_id": f"term_{p}",
             "name": None, "focused": False, "extra": {}} for p in panes]
    tabs += [md_tab(p) for p in markdown] + list(extra_tabs)
    return {
        "screens": [{"id": "screen_1", "workspace_id": "ws_1", "index": 0,
                     "layout": {"screen_id": "screen_1", "root": layout}}],
        "panes": [{"id": p, "screen_id": "screen_1", "name": names.get(p), "focused": False}
                  for p in panes],
        "tabs": tabs,
        "terminals": [{"id": f"term_{p}", "tab_id": f"tab_{p}"} for p in panes],
    }


ALONE = snapshot(leaf("pane_1"))
SIDE_BY_SIDE = snapshot(split("horizontal", leaf("pane_1"), leaf("pane_2")), markdown=["pane_2"])
THREE = snapshot(split("horizontal", split("horizontal", leaf("pane_1"), leaf("pane_2")),
                       leaf("pane_3")))

FAKE_CMUX = r'''
import json, os, sys, time
args = sys.argv[1:]
with open(os.environ["FAKE_CMUX_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
env = os.environ.get
if env("FAKE_CMUX_SLEEP"):
    time.sleep(float(env("FAKE_CMUX_SLEEP")))

def fail(var, message, code):
    if env(var):
        sys.stderr.write(message + "\n")
        sys.exit(code)

fail("FAKE_CMUX_FAIL", "boom", 7)
words = [a for a in args if a != "--json"]
if words[:1] == ["identify"]:
    fail("FAKE_CMUX_IDENTIFY_FAIL", "identify boom", 5)
    print(json.dumps({"caller": {"pane": env("FAKE_CMUX_CALLER", "pane_1"), "tab": "tab_x"}}))
elif words[:3] == ["session", "current", "snapshot"]:
    fail("FAKE_CMUX_SNAPSHOT_FAIL", "snapshot boom", 5)
    path = env("FAKE_CMUX_SNAPSHOT")
    sys.stdout.write(open(path).read() if path else json.dumps(DEFAULT))
elif words[:1] == ["pane"] and words[2:4] == ["split", "--right"]:
    fail("FAKE_CMUX_SPLIT_FAIL", "split boom", 6)
    print(env("FAKE_CMUX_SPLIT") or json.dumps({"generation": "g", "revision": "1", "value": {
        "kind": "terminal", "pane_id": "pane_new", "tab_id": "tab_tmp", "terminal_id": "term_tmp"}}))
elif words[:3] == ["action", "run", "file.open"]:
    fail("FAKE_CMUX_OPEN_FAIL",
         json.dumps({"code": "unavailable", "details": {}, "message": "file.open unavailable: boom"}), 2)
    print(json.dumps({"action": "file.open", "created": [], "ran": True, "waited": True}))
elif words[:1] == ["terminal"] and words[2:3] == ["close"]:
    fail("FAKE_CMUX_CLOSE_FAIL", "close boom", 3)
    print(json.dumps({"generation": "g", "revision": "2", "value": {}}))
else:
    sys.stderr.write("fake cmux: unknown command " + " ".join(args) + "\n")
    sys.exit(2)
'''


def fake_cmux_source():
    return (f"#!{sys.executable}\n" + f"DEFAULT = {json.dumps(ALONE)!r}\n"
            + "import json as _j\nDEFAULT = _j.loads(DEFAULT)\n" + FAKE_CMUX)


def open_call(path, pane=None):
    """The argv of the file.open call for path (in pane, or where cmux puts it)."""
    target = ["--target", pane] if pane else []
    return ["--json", "action", "run", "file.open", *target, "--path", path, "--where", "tab", "--wait"]


SPLIT_CALL = ["--json", "pane", "pane_1", "split", "--right"]
CLOSE_CALL = ["--json", "terminal", "term_tmp", "close"]
IDENTIFY_CALL = ["--json", "identify"]
SNAPSHOT_CALL = ["--json", "session", "current", "snapshot"]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.bin = os.path.join(self.root, "bin")
        os.mkdir(self.bin)
        fake = os.path.join(self.bin, "cmux")
        with open(fake, "w") as f:
            f.write(fake_cmux_source())
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IXUSR)
        self.log = os.path.join(self.root, "cmux.log")
        self.proj = os.path.join(self.root, "proj")
        os.mkdir(self.proj)

    def tearDown(self):
        self.tmp.cleanup()

    def touch(self, rel):
        path = os.path.join(self.proj, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").close()
        return path

    def env(self, in_cmux=True, snap=None, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith("CMUX_")}
        env["PATH"] = self.bin + os.pathsep + "/usr/bin:/bin"
        env["FAKE_CMUX_LOG"] = self.log
        if in_cmux:
            env["CMUX_WORKSPACE_ID"] = "WS"
        if snap is not None:
            env["FAKE_CMUX_SNAPSHOT"] = self.write_snapshot(snap)
        env.update(extra)
        return env

    def write_snapshot(self, snap):
        path = os.path.join(self.root, "snapshot.json")
        with open(path, "w") as f:
            f.write(snap if isinstance(snap, str) else json.dumps(snap))
        return path

    def run_script(self, args=(), stdin="", env=None):
        return subprocess.run([sys.executable, SCRIPT, *args], input=stdin, text=True,
                              capture_output=True, env=env or self.env(), timeout=30)

    def hook(self, file_path, cwd=None, env=None, tool="Write"):
        payload = {"hook_event_name": "PostToolUse", "tool_name": tool,
                   "cwd": cwd or self.proj, "tool_input": {"file_path": file_path}}
        return self.run_script(stdin=json.dumps(payload), env=env)

    def log_calls(self):
        """Every argv the fake cmux got, in order."""
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(line) for line in f if line.strip()]

    def opens(self):
        """The file.open calls."""
        return [c for c in self.log_calls() if c[1:4] == ["action", "run", "file.open"]]

    def opened(self):
        """The paths passed to file.open, in order."""
        return [c[c.index("--path") + 1] for c in self.opens()]

    def assertQuiet(self, r):
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")


class HookMode(Base):
    def test_opens_plan_with_matching_prompt(self):
        self.touch("02_prompts/PROMPT2.md")
        plan = self.touch("03_plans/PLAN2.md")
        r = self.hook(plan, env=self.env(snap=SIDE_BY_SIDE))
        self.assertQuiet(r)
        self.assertEqual(r.stderr, "")
        self.assertEqual(self.log_calls(), [SNAPSHOT_CALL, IDENTIFY_CALL, open_call(plan, "pane_2")])

    def test_opens_result_with_matching_prompt(self):
        self.touch("02_prompts/PROMPT7.md")
        result = self.touch("04_results/RESULT7.md")
        self.assertQuiet(self.hook(result))
        self.assertEqual(self.opened(), [result])

    def test_relative_path_is_resolved_against_cwd(self):
        self.touch("02_prompts/PROMPT2.md")
        plan = self.touch("03_plans/PLAN2.md")
        self.assertQuiet(self.hook("03_plans/PLAN2.md", cwd=self.proj))
        self.assertEqual(self.opened(), [plan])

    def test_numbers_compare_as_integers(self):
        self.touch("02_prompts/PROMPT03.md")
        self.assertQuiet(self.hook(self.touch("03_plans/PLAN3.md")))
        self.assertEqual(len(self.opened()), 1)

    def test_unnumbered_counts_as_one(self):
        self.touch("02_prompts/PROMPT1.md")
        self.assertQuiet(self.hook(self.touch("03_plans/PLAN.md")))
        self.assertEqual(len(self.opened()), 1)

    def test_no_prompt_with_that_number(self):
        self.touch("02_prompts/PROMPT2.md")
        self.assertQuiet(self.hook(self.touch("03_plans/PLAN3.md")))
        self.assertEqual(self.log_calls(), [])

    def test_no_prompt_at_all(self):
        self.assertQuiet(self.hook(self.touch("PLAN.md")))
        self.assertEqual(self.log_calls(), [])

    def test_prompt_next_to_output_when_no_prompt_dir(self):
        self.touch("PROMPT4.md")
        self.assertQuiet(self.hook(self.touch("RESULT4.md")))
        self.assertEqual(len(self.opened()), 1)

    def test_prompt_dir_wins_over_same_dir(self):
        # 02_prompts/ exists, so a PROMPT next to the output is not looked at.
        self.touch("02_prompts/PROMPT9.md")
        self.touch("03_plans/PROMPT5.md")
        self.assertQuiet(self.hook(self.touch("03_plans/PLAN5.md")))
        self.assertEqual(self.log_calls(), [])

    def test_other_file_names_are_ignored(self):
        self.touch("02_prompts/PROMPT2.md")
        for rel in ("03_plans/INDEX.md", "03_plans/PLAN2.txt", "03_plans/MYPLAN2.md",
                    "03_plans/plan2.md", "02_prompts/PROMPT2.md", "03_plans/PLAN2a.md"):
            self.assertQuiet(self.hook(self.touch(rel)))
            self.assertEqual(self.log_calls(), [], rel)

    def test_outside_cmux_does_nothing(self):
        self.touch("02_prompts/PROMPT2.md")
        plan = self.touch("03_plans/PLAN2.md")
        r = self.hook(plan, env=self.env(in_cmux=False))
        self.assertQuiet(r)
        self.assertEqual(r.stderr, "")
        self.assertEqual(self.log_calls(), [])

    def test_tui_terminal_id_alone_counts_as_inside_cmux(self):
        self.touch("02_prompts/PROMPT2.md")
        plan = self.touch("03_plans/PLAN2.md")
        env = self.env(in_cmux=False, CMUX_TUI_TERMINAL_ID="term_1")
        self.assertQuiet(self.hook(plan, env=env))
        self.assertEqual(self.opened(), [plan])

    def test_no_cmux_binary_does_nothing(self):
        self.touch("02_prompts/PROMPT2.md")
        plan = self.touch("03_plans/PLAN2.md")
        env = self.env()
        env["PATH"] = "/usr/bin:/bin"
        self.assertQuiet(self.hook(plan, env=env))
        self.assertEqual(self.log_calls(), [])

    def test_bundled_cli_path_is_the_fallback(self):
        self.touch("02_prompts/PROMPT2.md")
        plan = self.touch("03_plans/PLAN2.md")
        env = self.env(CMUX_BUNDLED_CLI_PATH=os.path.join(self.bin, "cmux"))
        env["PATH"] = "/usr/bin:/bin"
        self.assertQuiet(self.hook(plan, env=env))
        self.assertEqual(self.opened(), [plan])

    def test_cmux_failure_still_exits_zero(self):
        self.touch("02_prompts/PROMPT2.md")
        plan = self.touch("03_plans/PLAN2.md")
        r = self.hook(plan, env=self.env(FAKE_CMUX_FAIL="1"))
        self.assertQuiet(r)
        self.assertIn("cmux exited 7: boom", r.stderr)

    def test_json_error_shows_only_its_message(self):
        self.touch("02_prompts/PROMPT2.md")
        plan = self.touch("03_plans/PLAN2.md")
        r = self.hook(plan, env=self.env(snap=SIDE_BY_SIDE, FAKE_CMUX_OPEN_FAIL="1"))
        self.assertQuiet(r)
        self.assertIn("cmux exited 2: file.open unavailable: boom", r.stderr)
        self.assertNotIn('"code"', r.stderr)

    def test_file_missing_on_disk(self):
        self.touch("02_prompts/PROMPT2.md")
        r = self.hook(os.path.join(self.proj, "03_plans", "PLAN2.md"))
        self.assertQuiet(r)
        self.assertEqual(self.log_calls(), [])

    def test_bad_stdin_still_exits_zero(self):
        for stdin in ("", "not json", "[]", "{}", '{"tool_input": null}',
                      '{"tool_input": {"file_path": 3}}'):
            r = self.run_script(stdin=stdin)
            self.assertQuiet(r)
            self.assertEqual(self.log_calls(), [], stdin)


class CliMode(Base):
    def test_opens_any_file_without_the_prompt_check(self):
        notes = self.touch("notes.md")
        self.assertQuiet(self.run_script([notes], env=self.env(snap=SIDE_BY_SIDE)))
        self.assertEqual(self.opens(), [open_call(notes, "pane_2")])

    def test_outside_cmux_does_nothing(self):
        notes = self.touch("notes.md")
        self.assertQuiet(self.run_script([notes], env=self.env(in_cmux=False)))
        self.assertEqual(self.log_calls(), [])

    def test_missing_file_is_reported_not_opened(self):
        r = self.run_script([os.path.join(self.proj, "nope.md")])
        self.assertQuiet(r)
        self.assertIn("not a file", r.stderr)
        self.assertEqual(self.log_calls(), [])


class Placement(Base):
    """Where the viewer goes, from a fake snapshot. CLI and hook modes."""

    def run_notes(self, snap, **extra):
        notes = self.touch("notes.md")
        r = self.run_script([notes], env=self.env(snap=snap, **extra))
        self.assertQuiet(r)
        return notes, r

    def test_pane_on_the_right_gets_a_tab(self):
        notes, r = self.run_notes(SIDE_BY_SIDE)
        self.assertEqual(r.stderr, "")
        self.assertEqual(self.opens(), [open_call(notes, "pane_2")])

    def test_markdown_pane_elsewhere_gets_a_tab(self):
        snap = snapshot(split("horizontal", leaf("pane_0"), leaf("pane_1")), markdown=["pane_0"])
        notes, _ = self.run_notes(snap)
        self.assertEqual(self.opens(), [open_call(notes, "pane_0")])

    def test_other_conversation_pages_are_not_markdown(self):
        snap = snapshot(split("horizontal", leaf("pane_0"), leaf("pane_1")),
                        extra_tabs=[md_tab("pane_0", page="files-pane")])
        self.run_notes(snap)
        self.assertEqual(self.log_calls()[2], SPLIT_CALL)

    # A new split: pane split --right, file.open in the new pane, then close the split's terminal.

    def test_nothing_to_use_splits_then_closes_the_temporary_terminal(self):
        notes, r = self.run_notes(ALONE)
        self.assertEqual(r.stderr, "")
        self.assertEqual(self.log_calls(), [SNAPSHOT_CALL, IDENTIFY_CALL, SPLIT_CALL,
                                            open_call(notes, "pane_new"), CLOSE_CALL])

    def test_split_open_failure_keeps_the_terminal(self):
        notes, r = self.run_notes(ALONE, FAKE_CMUX_OPEN_FAIL="1")
        self.assertIn("file.open unavailable: boom", r.stderr)
        self.assertEqual(self.log_calls()[-1], open_call(notes, "pane_new"))
        self.assertNotIn(CLOSE_CALL, self.log_calls())

    def test_close_failure_still_counts_as_opened(self):
        _, r = self.run_notes(ALONE, FAKE_CMUX_CLOSE_FAIL="1")
        self.assertIn("could not close the split's terminal term_tmp (cmux exited 3: close boom)", r.stderr)

    def test_split_failure_opens_nothing(self):
        _, r = self.run_notes(ALONE, FAKE_CMUX_SPLIT_FAIL="1")
        self.assertIn("cmux exited 6: split boom", r.stderr)
        self.assertEqual(self.opens(), [])

    def test_split_without_new_pane_opens_nothing(self):
        _, r = self.run_notes(ALONE, FAKE_CMUX_SPLIT=json.dumps({"value": {"terminal_id": "term_tmp"}}))
        self.assertIn("did not report the new pane", r.stderr)
        self.assertEqual(self.opens(), [])

    def test_split_without_terminal_opens_and_skips_closing(self):
        notes, r = self.run_notes(ALONE, FAKE_CMUX_SPLIT=json.dumps({"value": {"pane_id": "pane_new"}}))
        self.assertIn("did not report its terminal", r.stderr)
        self.assertEqual(self.opens(), [open_call(notes, "pane_new")])
        self.assertNotIn("close", [w for c in self.log_calls() for w in c])

    # The layout can't be read: open where cmux puts it.

    def fallback(self, reason, snap=None, **extra):
        notes, r = self.run_notes(snap, **extra)
        self.assertIn(reason, r.stderr)
        self.assertIn("opening where cmux puts it", r.stderr)
        self.assertEqual(self.opens(), [open_call(notes)])

    def test_snapshot_failure_falls_back(self):
        self.fallback("cmux exited 5: snapshot boom", FAKE_CMUX_SNAPSHOT_FAIL="1")

    def test_snapshot_not_json_falls_back(self):
        self.fallback("unexpected output from cmux session", snap="not json")

    def test_snapshot_wrong_shape_falls_back(self):
        self.fallback("is not in cmux's snapshot", snap={"panes": "nope"})

    def test_identify_failure_falls_back(self):
        self.fallback("cmux exited 5: identify boom", snap=SIDE_BY_SIDE, FAKE_CMUX_IDENTIFY_FAIL="1")

    def test_caller_pane_missing_from_snapshot_falls_back(self):
        self.fallback("pane_9 is not in cmux's snapshot", snap=SIDE_BY_SIDE, FAKE_CMUX_CALLER="pane_9")

    def test_caller_in_a_docked_column_falls_back(self):
        snap = snapshot(viewport(column(leaf("pane_0")), column(leaf("pane_1"), dock=CHAT_DOCK)))
        self.fallback("pane_1 is not in the layout", snap=snap)

    def test_fallback_open_failure_is_reported(self):
        _, r = self.run_notes(None, FAKE_CMUX_SNAPSHOT_FAIL="1", FAKE_CMUX_OPEN_FAIL="1")
        self.assertIn("file.open unavailable: boom", r.stderr)


class WatchBase(Base):
    """Start and stop a watcher, and see what it asked cmux to open."""

    def setUp(self):
        super().setUp()
        self.proc = None

    def tearDown(self):
        self.stop()
        super().tearDown()

    def start(self, args=(), env=None, cwd=None):
        self.proc = subprocess.Popen(
            [sys.executable, SCRIPT, "--watch", *args, "--interval", "0.05"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env=env or self.env(), cwd=cwd or self.proj)
        line = self.proc.stdout.readline()  # the baseline is taken before this line is printed
        if not line.startswith("watching: "):
            self.proc.wait(timeout=10)  # it exited, or the read below would block
            self.fail(line + self.proc.stderr.read())
        return line

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=10)
        if self.proc:
            self.proc.stdout.close()
            self.proc.stderr.close()

    def wait_opened(self, n, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline and len(self.opened()) < n:
            time.sleep(0.02)
        return self.opened()

    def next_line(self):
        return self.proc.stdout.readline().strip()

    def settle(self):
        time.sleep(0.4)  # several polling intervals


class WatchMode(WatchBase):
    def test_opens_a_file_created_after_start(self):
        self.touch("02_prompts/PROMPT2.md")
        os.mkdir(os.path.join(self.proj, "04_results"))
        line = self.start()
        self.assertIn(os.path.join(self.proj, "04_results"), line)
        result = self.touch("04_results/RESULT2.md")
        self.assertEqual(self.wait_opened(1), [result])
        self.assertEqual(self.next_line(),
                         "open: " + os.path.join("04_results", "RESULT2.md") + " (new split)")

    def test_dir_argument(self):
        self.touch("02_prompts/PROMPT2.md")
        self.start([self.proj], cwd=self.root)
        plan = self.touch("03_plans/PLAN2.md")
        self.assertEqual(self.wait_opened(1), [plan])

    def test_files_present_at_start_are_not_opened(self):
        self.touch("02_prompts/PROMPT2.md")
        self.touch("03_plans/PLAN2.md")
        self.start()
        self.settle()
        self.assertEqual(self.opened(), [])

    def test_rewriting_an_existing_file_does_not_open_it(self):
        self.touch("02_prompts/PROMPT2.md")
        plan = self.touch("03_plans/PLAN2.md")
        self.start()
        with open(plan, "w") as f:
            f.write("> Status: Superseded\n")
        self.settle()
        self.assertEqual(self.opened(), [])

    def test_no_matching_prompt_is_not_opened(self):
        self.touch("02_prompts/PROMPT2.md")
        self.start()
        self.touch("03_plans/PLAN3.md")
        self.touch("03_plans/INDEX.md")
        self.settle()
        self.assertEqual(self.opened(), [])

    def test_each_file_is_opened_once(self):
        self.touch("02_prompts/PROMPT2.md")
        self.touch("02_prompts/PROMPT3.md")
        os.mkdir(os.path.join(self.proj, "03_plans"))
        self.start()
        plan2 = self.touch("03_plans/PLAN2.md")
        self.wait_opened(1)
        plan3 = self.touch("03_plans/PLAN3.md")
        self.wait_opened(2)
        self.settle()
        self.assertEqual(self.opened(), [plan2, plan3])

    def test_recreated_file_is_opened_again(self):
        self.touch("02_prompts/PROMPT2.md")
        self.start()
        plan = self.touch("03_plans/PLAN2.md")
        self.wait_opened(1)
        os.remove(plan)
        self.settle()
        self.touch("03_plans/PLAN2.md")
        self.assertEqual(self.wait_opened(2), [plan, plan])

    def test_watches_dir_itself_without_output_dirs(self):
        self.touch("PROMPT4.md")
        line = self.start()
        self.assertIn(self.proj, line)
        result = self.touch("RESULT4.md")
        self.assertEqual(self.wait_opened(1), [result])

    def test_output_dir_created_later_is_picked_up(self):
        self.touch("02_prompts/PROMPT2.md")
        self.start()
        plan = self.touch("03_plans/PLAN2.md")
        self.assertEqual(self.wait_opened(1), [plan])

    def test_keeps_going_after_cmux_fails(self):
        self.touch("02_prompts/PROMPT2.md")
        self.touch("02_prompts/PROMPT3.md")
        self.start(env=self.env(FAKE_CMUX_FAIL="1"))
        plan2 = self.touch("03_plans/PLAN2.md")
        self.wait_opened(1)
        plan3 = self.touch("03_plans/PLAN3.md")
        self.assertEqual(self.wait_opened(2), [plan2, plan3])
        self.assertEqual(self.next_line(), "open: " + os.path.join("03_plans", "PLAN2.md") + " (failed)")
        self.assertIsNone(self.proc.poll())

    def test_ctrl_c_exits_zero_without_traceback(self):
        self.start()
        self.proc.send_signal(signal.SIGINT)
        self.assertEqual(self.proc.wait(timeout=10), 0)
        self.assertEqual(self.proc.stderr.read(), "")

    def test_outside_cmux_exits_one(self):
        r = self.run_script(["--watch", self.proj], env=self.env(in_cmux=False))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")
        self.assertIn("not inside cmux", r.stderr)

    def test_no_cmux_binary_exits_one(self):
        env = self.env()
        env["PATH"] = "/usr/bin:/bin"
        r = self.run_script(["--watch", self.proj], env=env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("cmux command was not found", r.stderr)

    def test_missing_dir_exits_one(self):
        r = self.run_script(["--watch", os.path.join(self.root, "nope")])
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a directory", r.stderr)


class WatchPlacement(WatchBase):
    def test_tab_in_the_pane_right_of_the_watcher(self):
        self.touch("02_prompts/PROMPT2.md")
        self.start(env=self.env(snap=THREE))
        plan = self.touch("03_plans/PLAN2.md")
        self.wait_opened(1)
        self.assertEqual(self.opens(), [open_call(plan, "pane_2")])
        self.assertEqual(self.next_line(),
                         "open: " + os.path.join("03_plans", "PLAN2.md") + " (tab in pane_2)")

    def test_identify_is_asked_once(self):
        self.touch("02_prompts/PROMPT2.md")
        self.touch("02_prompts/PROMPT3.md")
        self.start(env=self.env(snap=THREE))
        self.touch("03_plans/PLAN2.md")
        self.wait_opened(1)
        self.touch("03_plans/PLAN3.md")
        self.wait_opened(2)
        self.assertEqual(self.log_calls().count(IDENTIFY_CALL), 1)

    def test_watcher_top_right_reuses_markdown_pane_below(self):
        # The layout of RESULT9: Claude left, watcher top right, markdown bottom right.
        self.touch("02_prompts/PROMPT2.md")
        snap = snapshot(split("horizontal", leaf("pane_57"),
                              split("vertical", leaf("pane_64"), leaf("pane_65"))),
                        markdown=["pane_65"])
        self.start(env=self.env(snap=snap, FAKE_CMUX_CALLER="pane_64"))
        plan = self.touch("03_plans/PLAN2.md")
        self.wait_opened(1)
        self.assertEqual(self.opens(), [open_call(plan, "pane_65")])

    def test_first_split_then_tabs(self):
        # No pane on the right for the first file; the layout then has one for the second.
        self.touch("02_prompts/PROMPT2.md")
        self.touch("02_prompts/PROMPT3.md")
        env = self.env(snap=ALONE)
        self.start(env=env)
        plan2 = self.touch("03_plans/PLAN2.md")
        self.wait_opened(1)
        self.assertEqual(self.opens(), [open_call(plan2, "pane_new")])
        self.write_snapshot(snapshot(split("horizontal", leaf("pane_1"), leaf("pane_new")),
                                     markdown=["pane_new"]))
        plan3 = self.touch("03_plans/PLAN3.md")
        self.assertEqual(self.wait_opened(2), [plan2, plan3])
        self.assertEqual(self.opens()[1], open_call(plan3, "pane_new"))

    # --pane (alias --surface) names the base pane.

    def start_with_pane(self, selector, flag="--pane"):
        self.touch("02_prompts/PROMPT2.md")
        self.start([flag, selector], env=self.env(snap=snapshot(
            split("horizontal", split("horizontal", leaf("pane_1"), leaf("pane_2")), leaf("pane_3")),
            names={"pane_2": "docs"})))
        plan = self.touch("03_plans/PLAN2.md")
        self.wait_opened(1)
        return plan

    def check_base_is_pane_2(self, selector, flag="--pane"):
        plan = self.start_with_pane(selector, flag)
        self.assertEqual(self.opens(), [open_call(plan, "pane_3")])
        self.assertNotIn(IDENTIFY_CALL, self.log_calls())

    def test_pane_by_id(self):
        self.check_base_is_pane_2("pane_2")

    def test_pane_by_tab_id(self):
        self.check_base_is_pane_2("tab_pane_2")

    def test_pane_by_terminal_id(self):
        self.check_base_is_pane_2("term_pane_2")

    def test_pane_by_name(self):
        self.check_base_is_pane_2("name:docs")

    def test_surface_is_an_alias_of_pane(self):
        self.check_base_is_pane_2("pane_2", flag="--surface")

    def test_unknown_pane_exits_one(self):
        for selector in ("pane_99", "surface:7"):
            r = self.run_script(["--watch", self.proj, "--pane", selector], env=self.env(snap=THREE))
            self.assertEqual(r.returncode, 1, selector)
            self.assertIn(f"pane not found: {selector}", r.stderr)

    def test_pane_check_needs_cmux(self):
        r = self.run_script(["--watch", self.proj, "--pane", "pane_2"],
                            env=self.env(FAKE_CMUX_SNAPSHOT_FAIL="1"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("cannot check --pane pane_2", r.stderr)


class ChooseTarget(unittest.TestCase):
    """The pure decision: which pane gets the viewer tab (None = split instead)."""

    def choose(self, layout, markdown=(), base="pane_1"):
        return open_in_cmux.choose_target(layout, set(markdown), base)

    def test_two_panes_side_by_side(self):
        self.assertEqual(self.choose(split("horizontal", leaf("pane_1"), leaf("pane_2"))), "pane_2")

    def test_base_is_the_rightmost_pane(self):
        layout = split("horizontal", leaf("pane_1"), leaf("pane_2"))
        self.assertIsNone(self.choose(layout, base="pane_2"))

    def test_single_pane(self):
        self.assertIsNone(self.choose(leaf("pane_1")))

    def test_only_stacked_panes(self):
        self.assertIsNone(self.choose(split("vertical", leaf("pane_1"), leaf("pane_2"))))

    def test_right_side_split_prefers_the_pane_with_markdown(self):
        layout = split("horizontal", leaf("pane_1"), split("vertical", leaf("pane_2"), leaf("pane_3")))
        self.assertEqual(self.choose(layout, markdown=["pane_3"]), "pane_3")

    def test_right_side_split_without_markdown_takes_top_left(self):
        layout = split("horizontal", leaf("pane_1"), split("vertical", leaf("pane_2"), leaf("pane_3")))
        self.assertEqual(self.choose(layout), "pane_2")

    def test_markdown_pane_on_the_left_is_not_a_target(self):
        layout = split("horizontal", leaf("pane_0"), split("horizontal", leaf("pane_1"), leaf("pane_2")))
        self.assertEqual(self.choose(layout, markdown=["pane_0"]), "pane_2")

    def test_base_nested_on_the_left(self):
        layout = split("horizontal", split("vertical", leaf("pane_1"), leaf("pane_4")), leaf("pane_2"))
        self.assertEqual(self.choose(layout, base="pane_4"), "pane_2")

    def test_nearest_split_to_the_right_wins(self):
        layout = split("horizontal", split("horizontal", leaf("pane_1"), leaf("pane_2")), leaf("pane_3"))
        self.assertEqual(self.choose(layout, markdown=["pane_3"]), "pane_2")
        self.assertEqual(self.choose(layout, markdown=["pane_3"], base="pane_2"), "pane_3")

    # Nothing to the right of the base pane: reuse a pane that already shows markdown (PLAN10).

    def test_nothing_right_reuses_markdown_pane_below(self):
        layout = split("horizontal", leaf("pane_0"), split("vertical", leaf("pane_1"), leaf("pane_2")))
        self.assertEqual(self.choose(layout, markdown=["pane_2"]), "pane_2")

    def test_nothing_right_reuses_markdown_pane_on_the_left(self):
        layout = split("horizontal", leaf("pane_0"), leaf("pane_1"))
        self.assertEqual(self.choose(layout, markdown=["pane_0"]), "pane_0")

    def test_markdown_only_in_the_base_pane_is_not_reused(self):
        layout = split("horizontal", leaf("pane_0"), leaf("pane_1"))
        self.assertIsNone(self.choose(layout, markdown=["pane_1"]))

    def test_nothing_right_and_no_markdown_anywhere(self):
        layout = split("horizontal", leaf("pane_0"), split("vertical", leaf("pane_1"), leaf("pane_2")))
        self.assertIsNone(self.choose(layout))

    def test_pane_on_the_right_wins_over_markdown_elsewhere(self):
        layout = split("horizontal",
                       split("horizontal", leaf("pane_0"), split("vertical", leaf("pane_1"), leaf("pane_3"))),
                       leaf("pane_2"))
        self.assertEqual(self.choose(layout, markdown=["pane_0", "pane_3"]), "pane_2")

    def test_several_markdown_panes_takes_the_top_left_one(self):
        layout = split("vertical", split("horizontal", leaf("pane_2"), leaf("pane_3")),
                       split("horizontal", leaf("pane_0"), leaf("pane_1")))
        self.assertEqual(self.choose(layout, markdown=["pane_2", "pane_3"]), "pane_2")

    def test_base_not_in_layout(self):
        layout = split("horizontal", leaf("pane_1"), leaf("pane_2"))
        for bad_layout in (layout, None, {}, "x"):
            with self.assertRaises(open_in_cmux.LayoutError):
                self.choose(bad_layout, base="pane_9")

    # Viewport rows of columns, and columns docked to the screen edge (PLAN18, decision 5).

    def test_viewport_columns_to_the_right(self):
        layout = viewport(column(leaf("pane_1")), column(leaf("pane_2")), column(leaf("pane_3")))
        self.assertEqual(self.choose(layout), "pane_2")
        self.assertEqual(self.choose(layout, markdown=["pane_3"]), "pane_3")
        self.assertIsNone(self.choose(layout, base="pane_3"))

    def test_viewport_column_split_inside(self):
        layout = viewport(column(split("horizontal", leaf("pane_1"), leaf("pane_2"))), column(leaf("pane_3")))
        self.assertEqual(self.choose(layout, base="pane_2"), "pane_3")

    def test_docked_chat_on_the_right_is_not_a_target(self):
        layout = viewport(column(leaf("pane_1")), column(leaf("pane_9"), dock=CHAT_DOCK))
        self.assertIsNone(self.choose(layout))

    def test_markdown_in_a_docked_column_is_not_reused(self):
        layout = viewport(column(leaf("pane_9"), dock=dict(CHAT_DOCK, edge="left")), column(leaf("pane_1")))
        self.assertIsNone(self.choose(layout, markdown=["pane_9"]))

    def test_base_in_a_docked_column(self):
        layout = viewport(column(leaf("pane_0")), column(leaf("pane_1"), dock=CHAT_DOCK))
        with self.assertRaises(open_in_cmux.LayoutError):
            self.choose(layout)


class ResolvePane(unittest.TestCase):
    SNAP = snapshot(split("horizontal", leaf("pane_1"), leaf("pane_2")), names={"pane_2": "docs"},
                    extra_tabs=[{"id": "tab_named", "pane_id": "pane_1", "name": "notes"}])

    def test_selectors(self):
        for selector, pane in (("pane_2", "pane_2"), ("tab_pane_2", "pane_2"), ("term_pane_1", "pane_1"),
                               ("docs", "pane_2"), ("name:docs", "pane_2"), ("notes", "pane_1"),
                               ("pane_9", None), ("surface:7", None), ("name:pane_2", None)):
            self.assertEqual(open_in_cmux.resolve_pane(self.SNAP, selector), pane, selector)


class Timeout(Base):
    def test_slow_cmux_is_abandoned(self):
        plan = self.touch("03_plans/PLAN2.md")
        old_env, old_timeout = dict(os.environ), open_in_cmux.TIMEOUT
        os.environ.clear()
        os.environ.update(self.env(FAKE_CMUX_SLEEP="3"))
        open_in_cmux.TIMEOUT = 0.3
        try:
            started = time.time()
            open_in_cmux.open_file(plan)  # must return, not raise
            self.assertLess(time.time() - started, 2.5)
        finally:
            open_in_cmux.TIMEOUT = old_timeout
            os.environ.clear()
            os.environ.update(old_env)


if __name__ == "__main__":
    unittest.main()
