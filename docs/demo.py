#!/usr/bin/env python3
"""The README's demo: agent-next's screen over made-up agents on two made-up machines (vhs docs/demo.tape)."""
import os, sys, tempfile, time, types
os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp()   # skips start empty and stay out of yours
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import agent_next as an

now = time.time()
def agent(m, host, repo, pane, status, src, age, jobs, name=None):
    return {"m": m, "host": host, "repo": repo, "top": f"/src/{repo}", "pane": pane, "via": "herdr", "status": status,
            "workspace": name or repo, "chat": {"source": src, "at": now - age, "jobs": jobs} if jobs else {}}
agents = [
    agent("", "desk", "api-server", "w1:p1", "done", "asked", 720,
          ["8.1: finish the rate-limit middleware and its tests", "8.6: start the audit log once 8.1 merges"]),
    agent("", "desk", "marketing", "w2:p1", "idle", None, 0, [], "[urgent] marketing"),
    agent("", "desk", "marketing", "w2:p2", "idle", "chat", 3 * 3600, ["reply to the two reviews"], "[chores] marketing"),
    agent("laptop", "laptop", "mobile-app", "w1:p1", "working", "chat", 1500,
          ["fix the crash on rotate (#412)", "release 2.3 to the beta testers"]),
]
repos = {("", "/src/api-server"): [{"source": "sprint-status", "at": now - 4 * 3600,
                                    "jobs": ["8.1.rate-limits (in-progress)", "8.6.audit-log (ready-for-dev)"]}],
         ("", "/src/marketing"): [{"source": "grep", "at": now, "jobs": ["NAG-212 · due 2026-12-14 · first read of the ad test"]}],
         ("laptop", "/src/mobile-app"): [{"source": "HANDOFF.md", "at": now - 2 * 86400, "jobs": ["move the CI to the new runner"]}]}
ms = {"": ("desk", None), "laptop": ("laptop", "me@laptop")}
an.collect = lambda dl=None: (ms, agents, repos, [])
sys.stderr = open(os.devnull, "w")   # local_lib's note: this demo has its own machines
lib = an.local_lib()
lib.note = None
lib.submit = lambda *a, **k: time.sleep(0.3)
lib.jump = lambda *a, **k: "shown"
lib.curses.wrapper(lambda scr: an.tui(scr, lib))
