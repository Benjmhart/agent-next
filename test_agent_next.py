"""agent-next's tests: the parsers, the rows and skipping, and a probe of a fake machine. python3 test_agent_next.py"""
import json, os, sys, tempfile, time
HOME = tempfile.mkdtemp()
os.environ.update(HOME=HOME, XDG_STATE_HOME=tempfile.mkdtemp(), XDG_CONFIG_HOME=tempfile.mkdtemp(), PATH="/usr/bin:/bin")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent_next as n

# HANDOFF.md: the list under the first heading saying "next", wrapped items joined, inline "1) a 2) b" too
assert n.next_section("# Handoff\n## Done\n- old\n## Next steps\n- **write** the parser\n  and its test\n- ship it\n## Lessons\n- x\n") == \
    ["write the parser and its test", "ship it"]
assert n.next_section("**NEXT (12-07)**: 1) laptop checkout 2) server, deploy\n") == ["laptop checkout", "server, deploy"]
assert n.next_section("Nothing next here, in prose.\n- a list without a heading\n") == []
assert n.next_section("### Next\n1. one\n2. two\n\nA closing paragraph.\n- after it\n") == ["one", "two"]

# BMAD: a status as a key's value, or on a status line under a story's id; epics and done stories left out
top = tempfile.mkdtemp(); os.makedirs(os.path.join(top, "_bmad-output", "impl"))
open(os.path.join(top, "_bmad-output", "impl", "sprint-status.yaml"), "w").write(
    "development_status:\n  epic-1: in-progress\n  1-1-scaffold: done\n  1-2-parser: in-progress  # claimed\n  1-3-ship: ready-for-dev\n"
    "epics:\n  - id: \"epic-2\"\n    status: in-progress\n    stories:\n      - id: \"2.1.screen\"\n        title: \"The screen\"\n        status: review\n")
f, jobs = n.bmad(top)
assert jobs == ["1-2-parser (in-progress)", "1-3-ship (ready-for-dev)", "2.1.screen (review)"], jobs
assert n.bmad(tempfile.mkdtemp()) == (None, [])

# the chat: NEXT: lines from an ask win; else the newest reply's "next" list; the session's name
t = os.path.join(tempfile.mkdtemp(), "s.jsonl")
say = lambda text, ts="2026-12-08T10:00:00Z": json.dumps({"type": "assistant", "timestamp": ts, "message": {"content": [{"type": "text", "text": text}]}})
open(t, "w").write("\n".join([json.dumps({"type": "custom-title", "customTitle": "[GT] game-dev"}),
                              say("NEXT: 7.2 the realtime driver\nNEXT: `10.2` packaging"), say("Done.\n\n**Next:**\n- reply to the review")]) + "\n")
src, at, jobs, name = n.chat(t)
assert (src, jobs, name) == ("asked", ["7.2 the realtime driver", "10.2 packaging"], "[GT] game-dev") and at > 0, (src, jobs)
open(t, "w").write(say("All merged.\n\n## Next\n- the screen\n- its tests") + "\n")
assert n.chat(t)[0::2] == ("chat", ["the screen", "its tests"])
assert n.chat(t + ".none") == (None, 0, [], None)

# the transcript: by session id, else the newest in the folder's project directory
os.makedirs(os.path.join(HOME, ".claude", "projects", "-w-repo")); p = os.path.join(HOME, ".claude", "projects", "-w-repo", "S1.jsonl")
open(p, "w").write("")
assert n.transcript({"sid": "S1"}) == p and n.transcript({"agent": "claude", "cwd": "/w/repo"}) == p and n.transcript({"cwd": "/x"}) is None

# rows: by repo, the repo's jobs then each agent's own; skipping hides one; A asks only stale ones
now = time.time()
ags = [{"m": "", "host": "h", "top": "/w/repo", "repo": "repo", "workspace": "repo", "pane": "p1", "via": "herdr", "status": "idle",
        "chat": {"source": "asked", "at": now, "jobs": ["mine"], "name": "[A] repo"}},
       {"m": "", "host": "h", "top": "/w/repo", "repo": "repo", "workspace": "repo", "pane": "p2", "via": "herdr", "status": "idle", "chat": {}}]
repos = {("", "/w/repo"): [{"source": "HANDOFF.md", "at": now, "jobs": ["shared one", "shared two"]}]}
rs = n.rows(ags, repos)
assert [r[0] for r in rs] == ["repo", "src", "job", "job", "agent", "job", "agent"], rs
assert rs[2][2] == ags and rs[5][2] == [ags[0]] and "[A] repo" in rs[4][1] and "no list" in rs[6][1]
assert [r[1] for r in n.rows(ags, repos, {n.skip_key("", "repo", "shared one")}) if r[0] == "job"] == ["shared two", "mine"]
far = [dict(ags[0], m="far")]; far_repos = {("far", "/w/repo"): repos[("", "/w/repo")]}   # the same repo and job, another machine
assert "shared one" in [r[1] for r in n.rows(far, far_repos, {n.skip_key("", "repo", "shared one")})]
old = {n.hashlib.sha1(b"repo\nshared one").hexdigest()[:16]}   # a skip saved before keys named the machine
assert "shared one" not in [r[1] for r in n.rows(ags, repos, old)]
assert not n.stale(ags[0]) and n.stale(ags[1]) and n.stale(dict(ags[0], chat=dict(ags[0]["chat"], at=now - n.STALE - 1)))
assert "      - shared one" in n.text(ags, repos, ["far"]) and "not reached: far" in n.text(ags, repos, ["far"])

# a probe on a machine with a fake herdr: its agent, its repo's command, HANDOFF.md
bin_ = tempfile.mkdtemp(); repo = tempfile.mkdtemp(); os.system(f"git -C {repo} init -q")
open(os.path.join(repo, "HANDOFF.md"), "w").write("## Next\n- from the handoff\n")
open(os.path.join(bin_, "herdr"), "w").write(f"#!/bin/sh\necho \"$*\" >> {bin_}/calls\n" "case \"$2\" in list) case $1 in agent) echo '" + json.dumps(
    {"result": {"agents": [{"pane_id": "w1:p1", "agent": "claude", "agent_status": "idle", "workspace_id": "w1", "cwd": repo}]}}) +
    "';; workspace) echo '{\"result\": {\"workspaces\": [{\"workspace_id\": \"w1\", \"label\": \"proj\"}]}}';; esac;; esac\n")
os.chmod(os.path.join(bin_, "herdr"), 0o755); os.environ["PATH"] = bin_ + ":" + os.environ["PATH"]
g = n.probe([(os.path.basename(repo), "printf 'issue 1\\nissue 2\\n'"), ("other*", "echo never")])
(a,) = g["agents"]
assert a["pane"] == "w1:p1" and a["workspace"] == "proj" and a["repo"] == os.path.basename(repo), a
(srcs,) = g["repos"].values()
assert [(s["source"], s["jobs"]) for s in srcs] == [("printf", ["issue 1", "issue 2"]), ("HANDOFF.md", ["from the handoff"])], srcs

# without agent-decide: this machine only, prompts sent through herdr's own CLI
dl = n.decide_lib()
assert dl.machines() == {"": (n.HOST, None)} and dl.note
dl.submit("", "w1:p1", "hi there", "herdr")
assert "agent prompt w1:p1 hi there" in open(os.path.join(bin_, "calls")).read()

# before a send, the pane is listed again: still that agent (and for A still idle), else not sent
assert n.changed(dl, a, {}, idle=True) is None
assert n.changed(dl, dict(a, workspace="other"), {}) and n.changed(dl, dict(a, pane="w1:p9"), {})
class Lib:   # agent-decide's connect: the connector's agents on machine m
    connect = staticmethod(lambda m, ms, via, *args: json.dumps([{"id": "w1:p1", "name": "proj", "agent": "claude", "state": "working"}]))
assert n.changed(Lib, dict(a, m=""), {}) is None and "working" in n.changed(Lib, dict(a, m=""), {}, idle=True)


class Scr:   # keys already queued; None (or running out) is a quiet moment: get_wch raises, as at curses' timeout
    def __init__(s, keys): s.keys = list(keys)
    def get_wch(s):
        k = s.keys.pop(0) if s.keys else None
        if k is None: raise dl.curses.error
        return k
    def timeout(s, ms): pass
    def getmaxyx(s): return 5, 80
    def addstr(s, *a): pass


assert dl.key(Scr("s")) == "s"                                   # one key typed: a key
assert dl.key(Scr("gas")) is None                                # a paste on the main screen presses nothing
assert dl.prompt(Scr([*"fix it\nand a test", None, "\n"]), "> ") == "fix it and a test"   # a pasted line is text, newline a space
print("ok")
