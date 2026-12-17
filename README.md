# harness-sync

Keep the skills, MCP servers and global prompt of a few computers the same, through one WebDAV
folder of your own. One Python file, standard library only (python3 3.9 or newer); `git` is used,
when present, to merge a text file edited on two computers.

It is also an agent skill: link this folder into `~/.claude/skills` and `~/.codex/skills`, and
Claude Code or Codex can run it when you ask to sync. [SKILL.md](SKILL.md) is the manual.

## What goes where

| | Where |
|---|---|
| Skills | Your library folder (default `~/.config/harness-sync/skills`), linked into each agent's skill folder |
| Library, shared | `library.tar.gz` in the WebDAV folder |
| MCP servers, shared | `mcp.json` in the WebDAV folder: the union of every computer's, tokens included |
| Version, shared | An empty file `rev-<n>` in the WebDAV folder, renamed to `rev-<n+1>` at every push |
| Reminder | A SessionStart entry in Claude Code's `settings.json` and Codex's `hooks.json` that runs `check` |
| Global prompt | A core file inside a skill; `CLAUDE.md` imports it, Codex's `AGENTS.md` links to it |
| This computer's settings | `~/.config/harness-sync/config.json` (mode 600) |
| What was replaced here | `~/.config/harness-sync/backups/<time>/` |

Nothing of yours goes into this repository: the WebDAV address, account and tokens stay in your
own config and folder.

## Commands

```bash
python3 scripts/harness_sync.py status          # what sync would do; writes nothing
python3 scripts/harness_sync.py sync            # pull, merge, push, then links and prompt
python3 scripts/harness_sync.py sync --prune    # …and carry deletions
python3 scripts/harness_sync.py sync --join     # first sync of another computer: the folder's copy wins
python3 scripts/harness_sync.py sync --join --keep-here   # …or this computer's copy, when it's newer
python3 scripts/harness_sync.py link            # links and prompt only; no network
python3 scripts/harness_sync.py check           # one-line reminder when a sync is due; silent otherwise
python3 scripts/harness_sync.py hook install    # run check when a Claude Code or Codex session starts
```

Each file is compared with the copy from the last sync on this computer: a change on one side is
taken, changes on both are merged, and what can't be merged stays as it is, with the other copy
beside it as `<file>.conflict`. Deletions travel only with `--prune`. See SKILL.md for setup.

With the hook installed, a session that starts on a computer behind the folder, or with edits not
yet synced, or with a conflict still open, shows one line saying so and the command to run. The
line is shown to you, not to the model, and nothing is shown when everything agrees.
