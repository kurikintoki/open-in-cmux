#!/usr/bin/env python3
"""Open a PLAN<n>.md / RESULT<n>.md in a cmux markdown viewer (cmux 2).
Spec: 03_plans/PLAN2.md (hook and CLI modes) + 03_plans/PLAN4.md (watch mode)
+ 03_plans/PLAN6.md / 03_plans/PLAN10.md (where it opens) + 03_plans/PLAN18.md (cmux 2 CLI).

usage: open_in_cmux.py              hook mode: reads a Claude Code PostToolUse (Write) JSON on stdin
       open_in_cmux.py <path>...    CLI mode: open these files (no PLAN/RESULT check)
       open_in_cmux.py --watch [dir] [--interval <seconds>] [--pane <selector>]
                                    watch mode: open each PLAN/RESULT that appears under dir

Hook and watch modes open a file only if it is PLAN<n>.md / RESULT<n>.md and a PROMPT<n>.md with
the same number exists.

Where it opens: the base pane is the pane this runs in (`cmux identify`), or the one --pane names.
If there is a pane to the right of it, the file opens there as a tab; else as a tab in another pane
that already shows a markdown tab; otherwise in a new split to the right. Columns docked to the
screen edge (agent chats and the like) don't count. If the layout can't be read, the file opens
wherever cmux puts it.

Hook and CLI modes do nothing outside cmux, always exit 0 and print nothing on stdout, so they can
never block Claude. A failure is one line on stderr.

Watch mode is run by the user in a cmux terminal, at the project root. It is for machines where
user hooks are disabled (managed policy `allowManagedHooksOnly`). It exits 1 outside cmux and
runs until Ctrl-C.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

OUTPUT_RE = re.compile(r"^(PLAN|RESULT)(\d*)\.md$")
PROMPT_RE = re.compile(r"^PROMPT(\d*)\.md$")
OUTPUT_DIRS = ("03_plans", "04_results")
TIMEOUT = 5  # seconds to wait for each cmux call


def warn(message):
    print(f"open_in_cmux.py: {message}", file=sys.stderr, flush=True)


def number(digits):
    # An unnumbered name (PROMPT.md, PLAN.md, RESULT.md) counts as 1, as in /prompt's output_name.py.
    return int(digits) if digits else 1


def is_prompt_output(path):
    """True if path is PLAN<n>.md / RESULT<n>.md and a PROMPT<n>.md with the same number exists."""
    out_dir, base = os.path.split(path)
    m = OUTPUT_RE.match(base)
    if not m:
        return False
    root = os.path.dirname(out_dir) if os.path.basename(out_dir) in OUTPUT_DIRS else out_dir
    prompt_dir = os.path.join(root, "02_prompts")
    if not os.path.isdir(prompt_dir):
        prompt_dir = out_dir
    try:
        names = os.listdir(prompt_dir)
    except OSError:
        return False
    n = number(m.group(2))
    return any(p and number(p.group(1)) == n for p in map(PROMPT_RE.match, names))


def in_cmux():
    return bool(os.environ.get("CMUX_WORKSPACE_ID") or os.environ.get("CMUX_TUI_TERMINAL_ID"))


def find_cmux():
    found = shutil.which("cmux")
    if found:
        return found
    bundled = os.environ.get("CMUX_BUNDLED_CLI_PATH")
    if bundled and os.path.isfile(bundled) and os.access(bundled, os.X_OK):
        return bundled
    return None


class LayoutError(Exception):
    """The layout could not be read or does not contain what we look for."""


# --- the layout tree of `cmux session current snapshot` ---------------------------------------
# A node is {"kind": "leaf", "pane_id": …}, {"kind": "split", "direction": "horizontal" | other,
# "first": node, "second": node} (horizontal = side by side, first on the left), or
# {"kind": "viewport", "columns": [{"root": node, "dock": … | absent}, …]} (columns left to right).

def children(node):
    """Child nodes, left/top first. Docked columns are left out (PLAN18, decision 5)."""
    if not isinstance(node, dict):
        return []
    kind = node.get("kind")
    if kind == "split":
        return [c for c in (node.get("first"), node.get("second")) if isinstance(c, dict)]
    if kind == "viewport":
        return [c.get("root") for c in node.get("columns") or []
                if isinstance(c, dict) and not c.get("dock") and isinstance(c.get("root"), dict)]
    return []


def side_by_side(node):
    kind = node.get("kind")
    return kind == "viewport" or (kind == "split" and node.get("direction") == "horizontal")


def leaf_panes(node):
    """Pane ids under a layout node, left/top first (so the top-left pane comes first)."""
    if not isinstance(node, dict):
        return []
    if node.get("kind") == "leaf":
        return [node["pane_id"]] if isinstance(node.get("pane_id"), str) else []
    return [p for child in children(node) for p in leaf_panes(child)]


def right_of(node, pane_id):
    """(found, nodes): whether pane_id is under node, and the layout nodes right of it.

    The nodes are the later siblings in the nearest side-by-side split (or viewport) that has
    pane_id on its left. They are None if there is nothing to the right.
    """
    if not isinstance(node, dict):
        return False, None
    if node.get("kind") == "leaf":
        return node.get("pane_id") == pane_id, None
    kids = children(node)
    for i, child in enumerate(kids):
        found, right = right_of(child, pane_id)
        if found:
            if right is None and side_by_side(node) and kids[i + 1:]:
                right = kids[i + 1:]
            return True, right
    return False, None


def choose_target(layout, markdown, base):
    """The pane to open a viewer tab in, or None to split the base pane instead.

    1. If there are panes to the right of base: the one among them that already shows a
       markdown tab, else the top-left one.
    2. Otherwise: another pane anywhere in the layout that already shows a markdown tab, the
       one nearest the top-left first. Never base itself.

    markdown is the set of pane ids that have a markdown tab. Raises LayoutError if base is not
    in the layout (docked columns are not part of it).
    """
    found, right = right_of(layout, base)
    if not found:
        raise LayoutError(f"{base} is not in the layout")
    on_the_right = [p for node in right or [] for p in leaf_panes(node)]
    if on_the_right:
        return next((p for p in on_the_right if p in markdown), on_the_right[0])
    return next((p for p in leaf_panes(layout) if p != base and p in markdown), None)


def is_markdown_tab(tab):
    if not isinstance(tab, dict) or tab.get("content_kind") != "conversation":
        return False
    conversation = (tab.get("extra") or {}).get("conversation") or {}
    return isinstance(conversation, dict) and conversation.get("page") == "markdown"


def records(snap, key):
    items = snap.get(key) if isinstance(snap, dict) else None
    return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []


def markdown_panes(snap):
    return {t.get("pane_id") for t in records(snap, "tabs") if is_markdown_tab(t)}


def resolve_pane(snap, selector):
    """The pane id a --pane selector names, or None: a pane_…, tab_… or term_… id, else an exact
    pane or tab name (`name:` forces a name)."""
    panes, tabs, terminals = records(snap, "panes"), records(snap, "tabs"), records(snap, "terminals")
    tab_pane = {t.get("id"): t.get("pane_id") for t in tabs}
    name = selector[len("name:"):] if selector.startswith("name:") else None
    if name is None:
        if any(p.get("id") == selector for p in panes):
            return selector
        if tab_pane.get(selector):
            return tab_pane[selector]
        term = next((t for t in terminals if t.get("id") == selector), None)
        if term and tab_pane.get(term.get("tab_id")):
            return tab_pane[term.get("tab_id")]
        name = selector
    pane = next((p.get("id") for p in panes if p.get("name") == name), None)
    return pane or next((t.get("pane_id") for t in tabs if t.get("name") == name), None)


def layout_of(snap, base):
    """The layout root of the screen that holds pane base. Raises LayoutError."""
    screen = next((p.get("screen_id") for p in records(snap, "panes") if p.get("id") == base), None)
    if not screen:
        raise LayoutError(f"{base} is not in cmux's snapshot")
    layout = next((s.get("layout") for s in records(snap, "screens") if s.get("id") == screen), None)
    if not isinstance(layout, dict) or not isinstance(layout.get("root"), dict):
        raise LayoutError(f"no layout for {screen}")
    return layout["root"]


# --- talking to cmux --------------------------------------------------------------------------

def run_cmux(cmd, capture=False):
    """Run cmux. Returns (stdout, error): error is None on success, else a short reason."""
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                           stderr=subprocess.PIPE, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return "", f"cmux did not answer within {TIMEOUT}s"
    if r.returncode != 0:
        return "", f"cmux exited {r.returncode}: {error_text(r.stderr)}"
    return r.stdout or "", None


def error_text(stderr):
    """cmux 2 reports errors as JSON ({"code": …, "message": …}) or as a `cmux: …` line."""
    text = (stderr or "").strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict) and isinstance(data.get("message"), str):
            return data["message"]
    except ValueError:
        pass
    lines = text.splitlines()
    return lines[-1] if lines else "no message"


def cmux_json(cmux, *args):
    """Run `cmux --json <args>` and parse its answer. Raises LayoutError."""
    out, error = run_cmux([cmux, "--json", *args], capture=True)
    if error:
        raise LayoutError(error)
    try:
        return json.loads(out)
    except ValueError:
        raise LayoutError(f"unexpected output from cmux {args[0]}")


def caller_pane(cmux):
    data = cmux_json(cmux, "identify")
    pane = (data.get("caller") or {}).get("pane") if isinstance(data, dict) else None
    if not isinstance(pane, str) or not pane:
        raise LayoutError("cmux identify did not report the caller's pane")
    return pane


def read_snapshot(cmux):
    snap = cmux_json(cmux, "session", "current", "snapshot")
    if not isinstance(snap, dict):
        raise LayoutError("unexpected output from cmux session")
    return snap


def file_open(cmux, path, pane=None):
    """Open path as a markdown tab, in pane (None: where cmux puts it). Returns an error or None."""
    cmd = [cmux, "--json", "action", "run", "file.open"]
    if pane:
        cmd += ["--target", pane]
    _, error = run_cmux(cmd + ["--path", path, "--where", "tab", "--wait"])
    return error


def open_in_new_split(cmux, path, base):
    """Split base to the right, open path in the new pane, then close the terminal the split made.
    Returns True if the file opened."""
    try:
        data = cmux_json(cmux, "pane", base, "split", "--right")
    except LayoutError as e:
        warn(str(e))
        return False
    value = data.get("value") if isinstance(data, dict) else None
    value = value if isinstance(value, dict) else {}
    pane, terminal = value.get("pane_id"), value.get("terminal_id")
    if not isinstance(pane, str) or not pane:
        warn("cmux pane split did not report the new pane")
        return False
    error = file_open(cmux, path, pane)
    if error:
        warn(error)  # the split's terminal stays, so the failure shows
        return False
    if not isinstance(terminal, str) or not terminal:
        warn(f"cmux pane split did not report its terminal; it stays open in {pane}")
    else:
        _, error = run_cmux([cmux, "--json", "terminal", terminal, "close"])
        if error:
            warn(f"could not close the split's terminal {terminal} ({error})")
    return True


def open_file(path, base=None, selector=None):
    """Open one file in a markdown viewer. No-op outside cmux. Returns how, or None if not opened.

    The base pane is base if given, else the pane selector names (watch --pane), else the pane
    this process runs in (`cmux identify`).
    """
    if not in_cmux():
        return None
    cmux = find_cmux()
    if not cmux:
        return None
    if not os.path.isfile(path):
        warn(f"not a file: {path}")
        return None
    try:
        snap = read_snapshot(cmux)
        if selector:
            base = resolve_pane(snap, selector)
            if not base:
                raise LayoutError(f"pane {selector} not found")
        elif not base:
            base = caller_pane(cmux)
        target = choose_target(layout_of(snap, base), markdown_panes(snap), base)
    except LayoutError as e:
        warn(f"layout not available ({e}); opening where cmux puts it")
        error = file_open(cmux, path)
        if error:
            warn(error)
            return None
        return "where cmux puts it"
    if target:
        error = file_open(cmux, path, target)
        if error:
            warn(error)
            return None
        return f"tab in {target}"
    return "new split" if open_in_new_split(cmux, path, base) else None


def hook_path():
    """The file a PostToolUse (Write) hook reports, as an absolute path, or None."""
    data = json.load(sys.stdin)
    path = (data.get("tool_input") or {}).get("file_path")
    if not isinstance(path, str) or not path:
        return None
    return os.path.normpath(os.path.join(data.get("cwd") or os.getcwd(), path))


def watch_dirs(root):
    dirs = [d for d in (os.path.join(root, name) for name in OUTPUT_DIRS) if os.path.isdir(d)]
    return dirs or [root]


def scan(root):
    """The PLAN*.md / RESULT*.md files that exist now in the watched directories."""
    found = set()
    for d in watch_dirs(root):
        try:
            names = os.listdir(d)
        except OSError:
            continue
        found.update(os.path.join(d, n) for n in names if OUTPUT_RE.match(n))
    return found


def watch(argv):
    p = argparse.ArgumentParser(prog="open_in_cmux.py --watch",
                                description="Open each new PLAN<n>.md / RESULT<n>.md in cmux.")
    p.add_argument("dir", nargs="?", default=".", help="project root (default: current directory)")
    p.add_argument("--interval", type=float, default=1.0, help="seconds between checks (default: 1)")
    p.add_argument("--pane", "--surface", dest="pane", metavar="SELECTOR",
                   help="the base pane: the viewer opens to its right. A pane_…, tab_… or term_… id, "
                        "or a pane or tab name (default: the pane this watcher runs in)")
    a = p.parse_args(argv)

    root = os.path.abspath(a.dir)
    if not os.path.isdir(root):
        warn(f"not a directory: {a.dir}")
        return 1
    if not in_cmux():
        warn("not inside cmux (CMUX_WORKSPACE_ID is not set); start this in a cmux terminal")
        return 1
    cmux = find_cmux()
    if not cmux:
        warn("the cmux command was not found")
        return 1
    base = None
    if a.pane:
        try:
            found = resolve_pane(read_snapshot(cmux), a.pane)
        except LayoutError as e:
            warn(f"cannot check --pane {a.pane}: {e}")
            return 1
        if not found:
            warn(f"pane not found: {a.pane} (pass a pane_…, tab_… or term_… id, or a pane or tab name)")
            return 1
    else:
        try:
            base = caller_pane(cmux)  # the watcher's pane does not move
        except LayoutError:
            base = None  # asked again for each file; a failure then shows in its warning

    seen = scan(root)  # files that are already there are never opened
    print("watching: " + ", ".join(watch_dirs(root)) + "  (Ctrl-C to stop)", flush=True)
    try:
        while True:
            time.sleep(a.interval)
            current = scan(root)
            for path in sorted(current - seen):
                if is_prompt_output(path):
                    how = open_file(path, base=base, selector=a.pane)
                    print(f"open: {os.path.relpath(path, root)} ({how or 'failed'})", flush=True)
            seen = current
    except KeyboardInterrupt:
        return 0


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--watch":
        sys.exit(watch(sys.argv[2:]))
    try:
        if len(sys.argv) > 1:
            for arg in sys.argv[1:]:
                open_file(os.path.abspath(arg))
        else:
            path = hook_path()
            if path and is_prompt_output(path):
                open_file(path)
    except Exception as e:  # never block Claude, whatever went wrong
        warn(f"{type(e).__name__}: {e}")
    sys.exit(0)


if __name__ == "__main__":
    main()
