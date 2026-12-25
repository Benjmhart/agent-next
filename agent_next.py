#!/usr/bin/env python3
"""agent-next: every agent's next jobs, on every machine you reach, from one screen (decide's and errands' sibling:
decide is for your decisions, errands for your hands, agent-next for what each agent does next).

  agent-next            the screen: each repo with its agents and their next jobs; go, message, jump, skip, ask
  agent-next list       the same as text (what agent-next prints to a pipe or an agent)
  agent-next json       the raw collection
  agent-next probe      run on each machine (piped over ssh, nothing to install there): its agents and their jobs

Where next jobs come from, cheapest first, each shown with its source and age:
  - commands of your own, one per repo, in ~/.config/agent-next/sources ("REPO-GLOB  COMMAND": run in the repo's top
    folder on the agent's machine, every line it prints is one job): an issue tracker, a task folder, a nag list
  - HANDOFF.md: the list under its first heading (or bold line) that says "next"
  - BMAD: stories in progress, in review or ready for dev in a sprint-status.yaml
  - the agent's chat (Claude Code): `NEXT:` lines it wrote when asked, else the "next" list of its last reply
  - asking it: a key sends "what's next?"; its answer comes back as NEXT: lines, read from its chat

agent-decide (https://github.com/Benjmhart/agent-decide) adds other machines and its connectors: `decide` on PATH, or
$AGENT_DECIDE naming its folder. Without it, agent-next reaches this machine's herdr or tmux agents only. Standard
library only.
"""
import contextlib, fnmatch, glob, hashlib, json, os, re, shlex, socket, subprocess, sys, time

HOST = socket.gethostname().split(".")[0]
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "agent-next")
STATE = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "agent-next")
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5"]
MAX = 6            # jobs kept per source
STALE = 12 * 3600  # an agent whose own list is older than this is asked by A
ASK = ("[agent-next] The user is collecting every agent's next jobs. Reply with yours, most important first, one per line, "
       "each line starting with `NEXT: ` (at most 6; put the task or story id first when there is one). Only list "
       "them: don't start on any. Then end your turn.")
GO = "[agent-next] The user: go ahead with this next: {}"
MSG = "[agent-next] The user: {}"
AGENTS = ("claude", "codex", "pi", "gemini", "opencode")


# --- the probe: runs on the agent's machine, standard library only, no import of decide ---------------------------
def run(cmd, cwd=None, timeout=10):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd, stdin=subprocess.DEVNULL,
                           shell=isinstance(cmd, str))
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def local_agents():
    """This machine's agents: herdr's (panes with an agent), then tmux's (panes running one)."""
    out, ls = [], run(["herdr", "agent", "list"], timeout=5)
    if ls:
        try:
            ws = {w["workspace_id"]: w.get("label") or w["workspace_id"]
                  for w in json.loads(run(["herdr", "workspace", "list"], timeout=5))["result"]["workspaces"]}
            for a in json.loads(ls)["result"]["agents"]:
                if (a.get("tokens") or {}).get("queues_heading_for"):   # herdr-queues' heading rows
                    continue
                out.append({"pane": a["pane_id"], "via": "herdr", "agent": a.get("agent"), "status": a.get("agent_status"),
                            "workspace": ws.get(a.get("workspace_id"), a.get("workspace_id")),
                            "cwd": a.get("foreground_cwd") or a.get("cwd"), "sid": (a.get("agent_session") or {}).get("value")})
        except (ValueError, KeyError, TypeError):
            pass
    tm = run(["tmux", "list-panes", "-a", "-F", "#{pane_id}\t#{pane_current_command}\t#{pane_current_path}\t#{session_name}"],
             timeout=5) or ""
    for ln in tm.splitlines():
        p, cmd, cwd, name = (ln.split("\t") + ["", "", ""])[:4]
        if cmd in AGENTS:
            out.append({"pane": p, "via": "tmux", "agent": cmd, "status": "unknown", "workspace": name, "cwd": cwd, "sid": None})
    return out


ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ ]\]\s+)?(.+)$")
HEAD = re.compile(r"^\s*(?:#{1,6}\s+(.*)|\*\*(.+?)\*\*:?(.*))$")


def clean(s):
    return re.sub(r"\s+", " ", re.sub(r"\*\*|`|__", "", s)).strip()


def next_section(text):
    """The jobs under the first heading (or bold line) that says "next": its list items, and an inline "1) a 2) b"
    on the heading's own line. [] when there is none."""
    lines, out, on = text.splitlines(), [], False
    for ln in lines:
        h = HEAD.match(ln)
        if h:
            title = h.group(1) or h.group(2) or ""
            if on and out:
                break
            on = bool(re.search(r"\bnext\b", title, re.I))
            if on and h.group(3):
                out += [clean(x) for x in re.split(r"\s\d+\)\s", " " + h.group(3)) if clean(x)]
            continue
        if on:
            m = ITEM.match(ln)
            if m and not ln.startswith(("  ", "\t")):   # top-level items only
                out.append(clean(m.group(1)))
            elif out and ln.strip() and not m and ln.startswith((" ", "\t")):   # a wrapped item goes on
                out[-1] += " " + clean(ln)
            elif ln.strip() and not m and out and not ln.startswith((" ", "\t")):
                break
    return out[:MAX]


def bmad(top):
    """Stories in progress, in review or ready for dev in a sprint-status.yaml: "1-2-slug: in-progress" as a key, or
    a "status:" line under a story's "- id:". (file, jobs), (None, []) without one."""
    story = re.compile(r"\d+[.-]\d+")
    for f in sorted(glob.glob(os.path.join(top, "*bmad-output", "**", "sprint-status.yaml"), recursive=True))[:1]:
        out, last = [], None
        try:
            for ln in open(f, encoding="utf-8", errors="replace"):
                body = ln.split("#")[0]
                m = re.match(r"""^\s*(-\s*(?:id:\s*)?|id:\s*)?["']?([\w.-]+)["']?\s*(:?)\s*(.*)$""", body)
                rest = ""
                if m and (m.group(1) or story.search(m.group(2))) and not re.match(r"^\s*status\s*:", body):
                    last = m.group(2) if story.search(m.group(2)) else None
                    rest = m.group(4) if m.group(3) else ""
                elif re.match(r"^\s*status\s*:", body):
                    rest = body
                st = re.search(r"\b(in-progress|review|ready-for-dev)\b", rest)
                if st and last:
                    out.append(f"{last} ({st.group(1)})")
                    last = None
        except OSError:
            pass
        return f, out[:MAX]
    return None, []


def transcript(a):
    """Claude Code's transcript of this agent's session, else the newest one in its folder."""
    base = os.path.expanduser("~/.claude/projects")
    if a.get("sid"):
        hit = glob.glob(os.path.join(base, "*", a["sid"] + ".jsonl"))
        if hit:
            return hit[0]
    if a.get("agent") == "claude" and a.get("cwd"):
        hit = glob.glob(os.path.join(base, re.sub(r"[^A-Za-z0-9]", "-", a["cwd"]), "*.jsonl"))
        if hit:
            return max(hit, key=os.path.getmtime)
    return None


def chat(path):
    """(source, when, jobs, session name) from a transcript's tail: the newest reply with NEXT: lines ("asked"), else
    the "next" list of the newest reply ("chat")."""
    try:
        with open(path, "rb") as fh:
            fh.seek(max(0, os.path.getsize(path) - 1048576))
            lines = fh.read().splitlines()
    except OSError:
        return None, 0, [], None
    name, latest = None, None
    for ln in reversed(lines):   # the newest name (a /rename adds one), wherever it stands in the tail
        if b'"custom-title"' in ln:
            with contextlib.suppress(ValueError):
                name = json.loads(ln).get("customTitle")
                break
    for ln in reversed(lines):
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if e.get("type") != "assistant":
            continue
        text = "\n".join(c.get("text", "") for c in (e.get("message") or {}).get("content") or []
                         if isinstance(c, dict) and c.get("type") == "text")
        if not text.strip():
            continue
        at = stamp(e.get("timestamp"))
        nx = [clean(m) for m in re.findall(r"^\W{0,4}NEXT:\s*(.+)$", text, re.M)]
        if nx:
            return "asked", at, nx[:MAX], name
        if latest is None:
            latest = (at, next_section(text))
    if latest and latest[1]:
        return "chat", latest[0], latest[1], name
    return None, 0, [], name


def stamp(iso):
    try:
        import datetime
        return datetime.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return 0


def git_top(cwd):
    out = run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], timeout=5) if cwd else None
    return out.strip() if out else cwd


def probe(sources):
    """This machine's agents, each with its repo and chat jobs, and each repo's jobs from files and commands."""
    agents, repos = local_agents(), {}
    for a in agents:
        top = a["top"] = git_top(a.get("cwd"))
        a["repo"] = os.path.basename(top or "") or a.get("workspace") or "?"
        t = transcript(a)
        a["chat"] = dict(zip(("source", "at", "jobs", "name"), chat(t))) if t else {}
        if not top or top in repos:
            continue
        got = []
        for pat, cmd in sources:
            if fnmatch.fnmatch(a["repo"], pat):
                out = run(cmd, cwd=top, timeout=15)
                got.append({"source": cmd.split()[0] if out is not None else f"{cmd.split()[0]} (failed)", "at": time.time(),
                            "jobs": [clean(x) for x in (out or "").splitlines() if x.strip()][:MAX * 2]})
        h = os.path.join(top, "HANDOFF.md")
        if os.path.exists(h):
            try:
                got.append({"source": "HANDOFF.md", "at": os.path.getmtime(h),
                            "jobs": next_section(open(h, encoding="utf-8", errors="replace").read())})
            except OSError:
                pass
        f, b = bmad(top)
        if f:
            got.append({"source": "sprint-status", "at": os.path.getmtime(f), "jobs": b})
        repos[top] = [g for g in got if g["jobs"] or "failed" in g["source"]]
    return {"host": HOST, "agents": agents, "repos": repos}


# --- the screen's side: every machine ------------------------------------------------------------------------------
def decide_lib():
    """agent-decide's decide.py, imported from $AGENT_DECIDE or beside the `decide` on PATH."""
    import shutil
    d = os.environ.get("AGENT_DECIDE") or (os.path.dirname(os.path.realpath(shutil.which("decide"))) if shutil.which("decide") else "")
    if d and d not in sys.path:
        sys.path.insert(0, d)
    try:
        import decide
        return decide
    except ImportError as x:
        return local_lib(f" ({x})" if d else "")


NOTE = "agent-decide not found: this machine only (https://github.com/Benjmhart/agent-decide adds other machines)"


def local_lib(why=""):
    """decide's few calls agent-next uses, for this machine only: herdr's or tmux's own CLI sends and jumps."""
    import curses, types

    def submit(m, pane, text_, via="herdr", ms=None):
        cmds = ([["herdr", "agent", "prompt", pane, text_]] if via == "herdr" else
                [["tmux", "send-keys", "-t", pane, "-l", text_], ["tmux", "send-keys", "-t", pane, "Enter"]])
        for c in cmds:
            subprocess.run(c, check=True, capture_output=True, timeout=10)

    def jump(m, pane, via="herdr"):
        """None once shown, else the error (as decide's jump does)."""
        for c in ([["herdr", "agent", "focus", pane]] if via == "herdr" else
                  [["tmux", "switch-client", "-t", pane], ["tmux", "select-window", "-t", pane], ["tmux", "select-pane", "-t", pane]]):
            p = subprocess.run(c, capture_output=True, text=True, timeout=10)
            if p.returncode and not (c[1] == "switch-client" and "no current client" in p.stderr):
                return f"not shown: {(p.stderr or p.stdout).strip() or p.returncode}"

    def key(scr, paste=False):
        """As decide's key: a paste (keys already queued behind this one) is never keys; dropped, or with paste=True
        all of it as text, newlines as spaces."""
        try:
            c = scr.get_wch()
        except curses.error:
            return None
        if isinstance(c, str) and c != "\x1b":
            got, quiet = "", False
            scr.timeout(30)
            try:
                while True:
                    n = scr.get_wch()
                    got += n if isinstance(n, str) else ""
            except curses.error:
                quiet = not got
            finally:
                scr.timeout(1000)
            if not quiet:
                return re.sub(r"[\r\n\t]+", " ", c + got) if paste else None
        return {curses.KEY_UP: "up", curses.KEY_DOWN: "down", "\n": "enter", "\r": "enter", curses.KEY_ENTER: "enter",
                "\x1b": "esc", "\x7f": "backspace", curses.KEY_BACKSPACE: "backspace"}.get(c, c)

    def prompt(scr, label_):
        (h, w), s = scr.getmaxyx(), ""
        while True:
            scr.addstr(h - 1, 0, (label_ + s)[-(w - 1):].ljust(w - 1))
            c = key(scr, paste=True)
            if c in ("enter", "esc"):
                return s.strip() if c == "enter" else ""
            if c == "backspace":
                s = s[:-1]
            elif isinstance(c, str) and c not in ("up", "down") and c.isprintable():
                s += c

    print(NOTE + why, file=sys.stderr)
    return types.SimpleNamespace(machines=lambda: {"": (HOST, None)}, submit=submit, jump=jump, key=key, prompt=prompt,
                                 curses=curses, note=NOTE + why)


def sources():
    out = []
    try:
        for ln in open(os.path.join(CONFIG, "sources"), encoding="utf-8"):
            if ln.strip() and not ln.lstrip().startswith("#"):
                pat, _, cmd = ln.strip().partition(" ")
                if cmd.strip():
                    out.append((pat, cmd.strip()))
    except OSError:
        pass
    return out


def probe_on(m, ms, src):
    """machine m's probe result ("" is here), None when it can't be reached."""
    if not m:
        return probe(src)
    me = open(os.path.realpath(__file__), encoding="utf-8").read()
    cmd = SSH + [ms[m][1], 'PATH="$HOME/.local/bin:$PATH" python3 - probe ' + shlex.quote(json.dumps(src))]
    try:
        r = subprocess.run(cmd, input=me, capture_output=True, text=True, timeout=60)
        return json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def collect(dl=None):
    """(machines, agents, repos, unreachable): agents tagged with their machine label; repos keyed (machine, top)."""
    from concurrent.futures import ThreadPoolExecutor
    ms, src = (dl or decide_lib()).machines(), sources()
    with ThreadPoolExecutor(max(1, len(ms))) as ex:
        got = dict(zip(ms, ex.map(lambda m: probe_on(m, ms, src), ms)))
    agents, repos, off = [], {}, []
    for m, g in got.items():
        if g is None:
            off.append(ms[m][0])
            continue
        agents += [dict(a, m=m, host=g["host"]) for a in g["agents"]]
        repos.update({(m, top): v for top, v in g["repos"].items()})
    return ms, agents, repos, off


def ago(t):
    s = max(0, time.time() - (t or 0))
    return "now" if s < 90 else f"{int(s // 60)}m" if s < 5400 else f"{int(s // 3600)}h" if s < 172800 else f"{int(s // 86400)}d"


def label(a):
    n = (a.get("chat") or {}).get("name") or a.get("workspace") or a["repo"]
    return f"{n} · {a['host']} · {a.get('status') or '?'}"


def skipped():
    try:
        return set(json.load(open(os.path.join(STATE, "skipped.json"))))
    except (OSError, ValueError):
        return set()


def skip_key(m, repo, job):
    return hashlib.sha1(f"{m}\n{repo}\n{job}".encode()).hexdigest()[:16]


def hidden(hide, m, repo, job):
    """Skipped on machine m; a key from before keys named the machine (repo and job only) still hides its job."""
    return skip_key(m, repo, job) in hide or hashlib.sha1(f"{repo}\n{job}".encode()).hexdigest()[:16] in hide


def changed(dl, a, ms, idle=False):
    """Why a's pane is no longer the agent listed (another agent, gone, or with idle=True no longer idle or done),
    None when it still is: listed again from its connector, or here from herdr or tmux."""
    if hasattr(dl, "connect"):
        now = [(x.get("agent"), x.get("name") or x["id"], x.get("state") or "unknown")
               for x in json.loads(dl.connect(a["m"], ms, a["via"], "agents")) if x.get("id") == a["pane"]]
    else:
        now = [(x["agent"], x["workspace"], x["status"]) for x in local_agents() if x["pane"] == a["pane"] and x["via"] == a["via"]]
    if not now or now[0][:2] != (a.get("agent"), a.get("workspace")):
        return "not sent: its pane changed since the list (r reloads)"
    if idle and now[0][2] not in ("idle", "done"):
        return f"not sent: {now[0][2]} now"
    return None


def rows(agents, repos, hide=frozenset()):
    """The screen's lines, grouped by machine and repo: ("repo", text), ("src", text), ("job", text, agents, key) for a
    repo's job (any of its agents can take it), ("agent", text, [a]), ("job", text, [a], key) for an agent's own."""
    out, groups = [], {}
    for a in agents:
        groups.setdefault((a["m"], a.get("top")), []).append(a)
    for (m, top), ags in sorted(groups.items(), key=lambda g: (g[0][0] != "", g[1][0]["repo"])):
        out.append(("repo", f"{ags[0]['repo']}  ({ags[0]['host']})"))
        for s in repos.get((m, top), []):
            js = [j for j in s["jobs"] if not hidden(hide, m, ags[0]["repo"], j)]
            if js or "failed" in s["source"]:
                out.append(("src", f"{s['source']}, {ago(s['at'])}"))
                out += [("job", j, ags, skip_key(m, ags[0]["repo"], j)) for j in js]
        for a in ags:
            c = a.get("chat") or {}
            out.append(("agent", label(a) + (f"  · {c['source']} {ago(c['at'])}" if c.get("jobs") else "  · no list"), [a]))
            out += [("job", j, [a], skip_key(m, a["repo"], j)) for j in c.get("jobs", []) if not hidden(hide, m, a["repo"], j)]
    return out


def stale(a, now=None):
    c = a.get("chat") or {}
    return not c.get("jobs") or c.get("source") != "asked" or (now or time.time()) - (c.get("at") or 0) > STALE


def text(agents, repos, off):
    out = []
    for r in rows(agents, repos, skipped()):
        out.append({"repo": "\n" + r[1], "src": "  " + r[1], "agent": "  ▸ " + r[1], "job": "      - " + r[1]}[r[0]])
    if off:
        out.append(f"\nnot reached: {', '.join(off)}")
    return "\n".join(out).strip() or "no agents found"


# --- the screen ------------------------------------------------------------------------------------------------------
def tui(scr, dl):
    import threading, textwrap
    curses = dl.curses
    curses.curs_set(0)
    curses.use_default_colors()
    scr.keypad(True)
    scr.timeout(1000)
    data, log, sel, top = {"rows": None, "off": [], "ms": {}}, [], 0, 0
    hide = skipped()
    lock = threading.Lock()
    if getattr(dl, "note", None):
        log.append(dl.note)

    def load():
        ms, ags, repos, off = collect(dl)
        with lock:
            data.update(ms=ms, agents=ags, repos=repos, off=off, rows=rows(ags, repos, hide))

    def bg(what, fn):
        def go():
            try:
                r = fn()
            except Exception as x:   # an agent gone, ssh down: into the log, never a crash
                r = f"failed ({x})"
            with lock:
                log.append(f"{what}: {r}")
        threading.Thread(target=go, daemon=True).start()

    def send(a, text_, idle=False):
        why = changed(dl, a, data["ms"], idle)
        if why:
            return why
        dl.submit(a["m"], a["pane"], text_, a["via"], data["ms"])
        return "sent"

    def pick(ags):
        """One agent of several (lanes of one repo): a digit on the bottom line."""
        if len(ags) == 1:
            return ags[0]
        h, w = scr.getmaxyx()
        s = "which? " + "  ".join(f"{i + 1}) {label(a).split(' · ')[0]}" for i, a in enumerate(ags[:9]))
        scr.addstr(h - 1, 0, s[:w - 1].ljust(w - 1), curses.A_REVERSE)
        while True:
            c = dl.key(scr)
            if c in ("esc", "q"):
                return None
            if isinstance(c, str) and c.isdigit() and 0 < int(c) <= len(ags[:9]):
                return ags[int(c) - 1]

    threading.Thread(target=load, daemon=True).start()
    while True:
        h, w = scr.getmaxyx()
        scr.erase()
        with lock:
            rs = data["rows"]
        if rs is None:
            scr.addstr(0, 0, "agent-next: asking every machine…"[:w - 1])
        else:
            sel = max(0, min(sel, len(rs) - 1))
            while sel < len(rs) - 1 and rs[sel][0] in ("repo", "src"):
                sel += 1
            body = h - 3
            top = min(max(top, sel - body + 1), sel) if rs else 0
            for i, r in enumerate(rs[top:top + body]):
                attr = curses.A_BOLD if r[0] in ("repo", "agent") else curses.A_DIM if r[0] == "src" else 0
                if top + i == sel:
                    attr |= curses.A_REVERSE
                pre = {"repo": "", "src": "  ", "agent": "  ▸ ", "job": "      · "}[r[0]]
                scr.addstr(i, 0, (pre + r[1])[:w - 1], attr)
            foot = "↑↓  g go  m message  j jump  s skip  a ask  A ask all stale  r reload  q quit"
            if data["off"]:
                foot += "   not reached: " + ", ".join(data["off"])
            scr.addstr(h - 2, 0, foot[:w - 1], curses.A_DIM)
            with lock:
                if log:
                    scr.addstr(h - 1, 0, log[-1][:w - 1])
        scr.refresh()
        c = dl.key(scr)
        if c in ("q", "esc"):
            return
        if rs is None or not rs:
            continue
        r = rs[sel]
        if c in ("down", "up"):
            step = 1 if c == "down" else -1
            n = sel + step
            while 0 <= n < len(rs) and rs[n][0] in ("repo", "src"):
                n += step
            sel = n if 0 <= n < len(rs) else sel
        elif c == "r":
            data["rows"] = None
            threading.Thread(target=load, daemon=True).start()
        elif c in ("g", "enter") and r[0] == "job":
            a = pick(r[2])
            if a:
                bg(f"go → {label(a).split(' · ')[0]}", lambda a=a, j=r[1]: send(a, GO.format(j)))
        elif c == "m":
            a = pick(r[2])
            t = dl.prompt(scr, "message: ") if a else ""
            if t:
                bg(f"message → {label(a).split(' · ')[0]}", lambda a=a, t=t: send(a, MSG.format(t)))
        elif c in ("j", "o"):
            a = pick(r[2])
            if a:
                bg("jump", lambda a=a: dl.jump(a["m"], a["pane"], a["via"]) or "shown")
        elif c == "s" and r[0] == "job":
            hide.add(r[3])
            os.makedirs(STATE, exist_ok=True)
            json.dump(sorted(hide), open(os.path.join(STATE, "skipped.json"), "w"))
            with lock:
                data["rows"] = rows(data["agents"], data["repos"], hide)
        elif c == "a":
            a = pick(r[2])
            if a:
                bg(f"asked {label(a).split(' · ')[0]}", lambda a=a: send(a, ASK))
        elif c == "A":
            ags = [a for a in data["agents"] if stale(a) and a.get("status") in ("idle", "done")]
            for a in ags:
                bg(f"asked {label(a).split(' · ')[0]}", lambda a=a: send(a, ASK, idle=True))
            log.append(f"asking {len(ags)} idle agents with no recent list; r reloads their answers")


def main(argv):
    cmd = argv[0] if argv else ""
    if cmd == "probe":
        print(json.dumps(probe(json.loads(argv[1]) if len(argv) > 1 else sources())))
    elif cmd == "json":
        ms, ags, repos, off = collect()
        print(json.dumps({"agents": ags, "repos": [{"machine": k[0], "top": k[1], "sources": v} for k, v in repos.items()],
                          "not_reached": off}, indent=1))
    elif cmd == "list" or (not cmd and not sys.stdout.isatty()):
        _, ags, repos, off = collect()
        print(text(ags, repos, off))
    elif not cmd:
        dl = decide_lib()
        dl.curses.wrapper(lambda scr: tui(scr, dl))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
