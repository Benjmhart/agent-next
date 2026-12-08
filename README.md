# agent-next

What every coding agent you run means to do next, on every machine you reach, on one screen. Start a job from there,
send a note, jump to the agent, or ask the ones that haven't said.

It belongs with [agent-decide](https://github.com/Benjmhart/agent-decide), which gives you two other screens: `decide`
for the decisions agents need from you, and `errands` for what only you can do at a machine. agent-next covers the
third question: what each agent does next.

```
api-server  (desk)
  sprint-status, 4h
      · 8.1.rate-limits (in-progress)
      · 8.6.audit-log (ready-for-dev)
  ▸ api-server · desk · done  · asked 12m
      · 8.1: finish the rate-limit middleware and its tests
      · 8.6: start the audit log once 8.1 merges
marketing  (desk)
  grep, now
      · NAG-212 · due 2026-12-14 · first read of the ad test
  ▸ [urgent] marketing · desk · idle  · no list
  ▸ [chores] marketing · desk · idle  · chat 3h
      · reply to the two reviews
↑↓  g go  m message  j jump  s skip  a ask  A ask all stale  r reload  q quit
```

Each repo shows its own jobs first, from its files. Under them come the agents working in it, each with the jobs from
its own chat. Every list says where it came from and how old it is.

## Where the jobs come from

agent-next checks the cheapest sources first:

1. **Your own commands**, one per repo, in `~/.config/agent-next/sources`. agent-next runs the command in the repo's
   top folder on the agent's machine, and each line it prints is one job. Point it at an issue tracker, a folder of
   task files or a list of nags:

   ```
   # REPO-GLOB  COMMAND
   ops          bin/tasks | cut -c1-140
   marketing    grep -E '^- \[ \] NAG-[0-9]+ · [^·]+ · agent ·' state/nags.md | sed -E 's/^- \[ \] //'
   web-*        gh issue list --assignee @me --limit 6 --json number,title -q '.[] | "#\(.number) \(.title)"'
   ```

2. **HANDOFF.md**: the list under its first heading (or bold line) that says "next". This also reads an inline
   `**NEXT**: 1) … 2) …` line.
3. **BMAD**: stories that are in progress, in review or ready for dev, from a `sprint-status.yaml` under
   `*bmad-output/`.
4. **The agent's chat** (Claude Code): the lines starting `NEXT:` it wrote when asked; otherwise the "next" list of its
   last reply. Nothing is sent to read this, so it costs no turn.
5. **Asking it**: `a` sends one agent "what's next?". `A` asks every idle agent that has no answer from the last 12
   hours. The agent replies with `NEXT:` lines and ends its turn, and `r` reads the answers back in. This is the only
   source that spends a turn.

## Keys

| key | does |
|---|---|
| `g` / Enter | on a job: tells the agent to start it now ("go ahead with this next: …"). When several agents share the repo, it asks which one |
| `m` | sends the agent a message you type |
| `j` | jumps to the agent's pane |
| `s` | skips a job: it stays hidden until its text changes |
| `a` / `A` | asks this agent / every idle agent with no recent answer |
| `r` | reloads |

`agent-next list` prints the same screen as text, and so does a bare `agent-next` whose output goes to a pipe or an
agent. `agent-next json` prints the raw data.

## How it works

agent-next runs no model and keeps no daemon. Each time it loads, it pipes its own file over ssh to every machine
(`python3 - probe`), so nothing has to be installed there but Python 3. On each machine it lists the agents (herdr's,
and any tmux pane running claude, codex, pi, gemini or opencode), reads their repos' files and their Claude Code
transcripts, and runs your commands. The machine list, prompts, jumps and keys come from agent-decide's `decide.py`
and its connectors, so a prompt lands the same way decide's do: submitted, not left in the input box.

## Install

```
git clone https://github.com/Benjmhart/agent-next && ln -s "$PWD/agent-next/agent_next.py" ~/.local/bin/agent-next
```

It needs [agent-decide](https://github.com/Benjmhart/agent-decide) installed: `decide` on your PATH, or
`$AGENT_DECIDE` set to its folder. Standard library Python 3. `python3 test_agent_next.py` runs the tests. MIT.

## More tools

- [agent-decide](https://github.com/Benjmhart/agent-decide): every agent's decisions and errands for you, answered from one screen
- [herdr-queues](https://github.com/Benjmhart/herdr-queues): the sidebar and popup that sort every agent into what needs you now
- [herdr-inandout](https://github.com/Benjmhart/herdr-inandout): back and forward through the herdr workspaces you visited, like a browser
- [herdr-machine-icons](https://github.com/Benjmhart/herdr-machine-icons): one icon per pane for the machine it runs on
- [agent-upgrade](https://github.com/Benjmhart/agent-upgrade): restarts your Claude Code agents onto a new version without losing work
- [agent-refresh](https://github.com/Benjmhart/agent-refresh): an agent low on context saves its handoff, gets a fresh context, and carries on
- [point-here](https://github.com/Benjmhart/point-here): Claude in Chrome points at what you must click, instead of describing it
- [browser-steering](https://github.com/Benjmhart/browser-steering): your agent drives a browser faster, more accurately and on far fewer tokens
