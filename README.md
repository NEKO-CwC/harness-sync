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
```

Each file is compared with the copy from the last sync on this computer: a change on one side is
taken, changes on both are merged, and what can't be merged stays as it is, with the other copy
beside it as `<file>.conflict`. Deletions travel only with `--prune`. See SKILL.md for setup.
