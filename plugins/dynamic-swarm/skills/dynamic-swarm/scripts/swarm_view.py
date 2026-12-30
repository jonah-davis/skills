"""Inspect a dynamic-swarm SQLite event journal, live or at a past sequence."""

import argparse
from collections import Counter, defaultdict, deque
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
import os
import re
import shutil
import sqlite3
import sys
import textwrap
import time
import unicodedata


MESSAGE_KINDS = {"ask", "finding", "followup", "progress"}
TERMINAL = {"done", "failed", "blocked", "cancelled"}
ANSI = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]")


def clean(value):
    """Treat agent-authored labels and messages as single-line terminal text."""
    text = ANSI.sub("", str(value or ""))
    text = "".join(" " if unicodedata.category(c) in {"Cc", "Cf"} else c for c in text)
    return " ".join(text.split())


def clip(line, width):
    used = 0
    end = 0
    for index, char in enumerate(line):
        if not unicodedata.combining(char):
            used += 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1
        if used <= width - 3:
            end = index + 1
        if used > width:
            return line[:end] + "..."
    return line


@dataclass
class Node:
    parent: str
    task: str
    status: str
    note: str = ""


class Graph:
    def __init__(self, focus, limit):
        self.nodes = {}
        self.roots = set()
        self.edges = {}
        self.counts = Counter()
        self.controls = deque(maxlen=limit)
        self.seq = 0
        self.focus = focus
        self.outcome = ""

    def accept(self, row):
        seq, kind, src, dst, task, status, detail = row
        self.seq = seq
        if kind in {"root", "spawn"}:
            if kind == "root":
                self.roots.add(dst)
            self.nodes[dst] = Node("" if kind == "root" else src, task, status or "running")
        elif kind in {"status", "close"} and dst in self.nodes:
            if status:
                self.nodes[dst].status = status
            if kind == "status" and task:
                self.nodes[dst].task = task
            if kind == "status":
                self.nodes[dst].note = clean(detail) if status != "running" else ""
            if kind == "close" and dst in self.roots:
                self.outcome = clean(detail)
        elif kind in MESSAGE_KINDS and src and dst:
            edge = (src, dst, kind)
            self.edges[edge] = (seq, clean(detail or task))
            self.counts[edge] += 1
        elif kind in {"decision", "usage", "limit"} and self.focus in {None, src, dst}:
            self.controls.append((seq, kind, clean(detail or task or status)))

    @property
    def finished(self):
        return self.roots and all(self.nodes[node].status in TERMINAL for node in self.roots)

    def render(self, limit, width, replay_end=None):
        totals = Counter(node.status for node in self.nodes.values())
        counts = "  ".join(f"{n} {clean(status)}" for status, n in sorted(totals.items()))
        agent_count = len(self.nodes)
        mode = "SWARM" if replay_end is None else "SWARM REPLAY"
        position = str(self.seq) if replay_end is None else f"{self.seq}/{replay_end}"
        header = f"{mode}  |  event {position}  |  {agent_count} agent{'s' if agent_count != 1 else ''}"
        lines = [header + ("  |  " + counts if counts else ""), "=" * min(width, 74)]
        if self.outcome:
            lines.extend(textwrap.wrap("Result: " + self.outcome, width=width, subsequent_indent="    "))
        if self.focus is not None:
            lines.append("Focus: " + clean(self.focus))
        lines.extend(["", "DELEGATION  parent -> child   [agent]  STATUS  task"])
        children = defaultdict(list)
        for agent, node in self.nodes.items():
            children[node.parent].append(agent)

        # A focus keeps its immediate context visible even in a deep spawn tree.
        visible = set(self.nodes)
        if self.focus is not None:
            visible = {self.focus, *children[self.focus]}
            if self.focus in self.nodes:
                visible.add(self.nodes[self.focus].parent)
            visible.intersection_update(self.nodes)

        names = {agent: agent.rstrip("/").rsplit("/", 1)[-1] or agent for agent in self.nodes}
        collisions = Counter(names.values())

        def label(agent):
            short = names.get(agent, agent)
            return clean(agent if collisions[short] > 1 else short)

        starts = [a for a in self.nodes if a in visible and self.nodes[a].parent not in visible]
        visited = set()
        for start in starts + list(self.nodes):
            if start in visited or start not in visible:
                continue
            stack = [(start, "", "", "")]
            while stack:
                agent, prefix, branch, continuation = stack.pop()
                if agent in visited:
                    continue
                visited.add(agent)
                node = self.nodes[agent]
                desc = "  " + clean(node.task) if node.task else ""
                lines.append(f"{prefix}{branch}[{label(agent)}]  {clean(node.status).upper()}{desc}")
                if node.note:
                    lines.extend(textwrap.wrap("    " + node.note, width=width,
                                               subsequent_indent="    "))
                kids = [kid for kid in children[agent] if kid in visible]
                for i in reversed(range(len(kids))):
                    last = i == len(kids) - 1
                    stack.append((kids[i], prefix + continuation, "`-> " if last else "|-> ",
                                  "    " if last else "|   "))
        if not visited:
            lines.append("  No confirmed agents in this view.")

        lines.extend(["", "COMMUNICATION  most recent directed links"])
        links = [(key, value) for key, value in self.edges.items()
                 if self.focus is None or self.focus in key[:2]]
        links.sort(key=lambda item: item[1][0], reverse=True)
        for edge, (seq, detail) in links[:limit]:
            src, dst, kind = edge
            times = f" x{self.counts[edge]}" if self.counts[edge] > 1 else ""
            lines.append(f"  [{label(src)}] --{kind}{times}--> [{label(dst)}]  #{seq}  {detail}")
        if not links:
            lines.append("  No messages recorded in this view.")
        if len(links) > limit:
            lines.append(f"  +{len(links) - limit} older links (increase --limit to see more)")

        if self.controls:
            lines.extend(["", "CONTROLLER  latest decisions and usage"])
            for seq, kind, detail in reversed(self.controls):
                prefix = f"  #{seq}  {kind.upper():8}  "
                lines.extend(textwrap.wrap(prefix + detail, width=width, subsequent_indent="    "))
        return "\n".join(clip(line.rstrip(), width) for line in lines)


@contextmanager
def screen_mode(live):
    """Enable VT redraw only for a terminal that supports it."""
    interactive = live and sys.stdout.isatty() and os.environ.get("TERM") != "dumb"
    kernel = handle = original = None
    if interactive and os.name == "nt":
        import ctypes
        from ctypes import wintypes
        import msvcrt

        kernel = ctypes.windll.kernel32
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(sys.stdout.fileno()))
        original = wintypes.DWORD()
        interactive = bool(kernel.GetConsoleMode(handle, ctypes.byref(original)) and
                           kernel.SetConsoleMode(handle, original.value | 0x0004))
    try:
        yield interactive
    finally:
        if interactive and kernel is not None:
            kernel.SetConsoleMode(handle, original.value)


def display(args):
    graph = Graph(args.agent, args.limit)
    uri = args.journal.expanduser().resolve().as_uri() + "?mode=ro"
    sql = "SELECT seq,kind,src,dst,task,status,detail FROM events WHERE seq > ?"
    if args.at is not None or args.replay:
        sql += " AND seq <= ?"
    sql += " ORDER BY seq"
    if args.replay:
        sql += " LIMIT 1"
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as conn, screen_mode(args.watch or args.replay) as redraw:
        end = (conn.execute("SELECT COALESCE(MAX(seq),0) FROM events").fetchone()[0]
               if args.replay else args.at)
        last = None
        while True:
            params = (graph.seq,) if end is None else (graph.seq, end)
            for row in conn.execute(sql, params):
                graph.accept(row)
            width = args.width or max(32, shutil.get_terminal_size((110, 32)).columns - 1)
            state = (graph.seq, width)
            if state != last:
                if redraw:
                    print("\x1b[2J\x1b[H", end="")
                elif last is not None:
                    print()
                print(graph.render(args.limit, width, end if args.replay else None), flush=True)
                last = state
            if args.replay and graph.seq < end:
                time.sleep(0.45)
            elif args.watch and not graph.finished:
                time.sleep(0.4)
            else:
                return


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path, help="existing run database")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--watch", action="store_true", help="follow commits until the root finishes or Ctrl+C")
    mode.add_argument("--replay", action="store_true", help="animate the recorded events, then exit")
    mode.add_argument("--at", type=int, metavar="SEQ", help="show the graph through this event sequence")
    parser.add_argument("--agent", metavar="ID", help="focus on one exact agent ID, its family and messages")
    parser.add_argument("--limit", type=int, default=8, help="recent links and controller entries to show (default 8)")
    parser.add_argument("--width", type=int, help="override terminal width, in columns")
    args = parser.parse_args(argv)
    if args.limit < 1 or (args.width is not None and args.width < 32) or (args.at is not None and args.at < 0):
        parser.error("use --limit >= 1, --width >= 32, and --at >= 0")
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(errors="backslashreplace")
        display(args)
    except KeyboardInterrupt:
        return 0
    except (OSError, sqlite3.Error) as error:
        print(f"swarm_view: {clean(error)} ({clean(args.journal)})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
