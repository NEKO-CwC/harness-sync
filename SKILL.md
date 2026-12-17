---
name: harness-sync
description: Use when the user asks to sync, push or pull their skills, MCP servers or global prompt between their computers through their WebDAV folder, or to set up the session-start reminder that says a computer is behind. Do not use for providers, settings, sign-ins or other hooks (set those by hand on each computer).
metadata:
  version: "0.2.0"
  collaboration: "v1"
  owner: "user"
  last_reviewed: "2026-12-17"
---

# harness-sync

Keeps the skill library, the MCP servers and the global prompt of a few computers the same
through one WebDAV folder, in both directions, with one command; and tells the user, when a
session starts, that this computer is behind.

## Collaboration position (collaboration-contract v1)

- Layer: tool.
- Owns: the skill library folder; the MCP servers of Claude Code and Codex; the two prompt
  pointers (`CLAUDE.md` importing the core file, Codex's `AGENTS.md` linking to it); the folder's
  version file `rev-<n>`; its own SessionStart entry in Claude Code's `settings.json` and Codex's
  `hooks.json`.
- Does not own: providers, settings, other hooks, sign-ins; skills other tools install (anything
  in an agent's skill folder that isn't a link into the library); removing MCP servers.
- Provides: `status`, `sync`, `link`, `check`, `hook`.
- Needs (optional): `git` (merges a text file edited on two computers); the `claude` and `codex`
  command lines (MCP servers).
- If missing: without git such a file becomes a conflict; without a command line, that agent's
  MCP servers are left alone.
- Receives: a request to sync. Returns: the script's report, verbatim.
- Done when: `sync` has reported, and any conflict or failure it named has been told to the user.
- Invocation: implicit ("sync my skills", "同步一下 skill", "push this to the other Mac"). `check`
  runs from the SessionStart hook, with no model involved.
- Role in good and bad cases: none recorded yet.

Handoff formats: see the collaboration-contract skill. If this section conflicts with the body,
this section prevails.

## Hard rules

- Never print `~/.config/harness-sync/config.json`, the folder's `mcp.json`, or anything under
  `~/.config/harness-sync/backups/`: they hold the WebDAV password and MCP tokens. Never ask for a
  password in chat.
- A sync that stopped is not done: tell the user the line it printed.
- Don't edit `state.json` or `base.tar.gz`, or rename or delete the folder's `rev-<n>` file: the
  next sync tells from them what changed where, and every computer tells from the number that it
  is behind.

## Use

```bash
python3 <skill-root>/scripts/harness_sync.py status        # what sync would do; writes nothing
python3 <skill-root>/scripts/harness_sync.py sync          # pull, merge, push, then links and prompt
python3 <skill-root>/scripts/harness_sync.py link          # links and prompt only; no network
python3 <skill-root>/scripts/harness_sync.py check         # the session-start reminder; silent when all agree
python3 <skill-root>/scripts/harness_sync.py hook install  # once per computer; also remove, status
```

`sync --prune` also carries deletions. Show the user the report as it is; if it names a
conflict, say which file and stop there.

What `sync` does:

1. Reads the folder's version (the number in the name of its empty `rev-<n>` file), then
   downloads `library.tar.gz` and `mcp.json` and compares every file three ways: the copy here,
   the folder's, and the copy both had at the last sync on this computer.
   - Changed on one side only: that side's copy is taken.
   - Changed on both: merged with `git merge-file`; files named in `union_files` (append-only
     logs such as `CHANGELOG.md`) keep both sides' new lines, the folder's first.
   - Can't be merged: the copy here stays, the folder's goes beside it as `<file>.conflict`, and
     the folder keeps its copy. Merge by hand, delete the `.conflict` file, sync again: the copy
     here then goes up.
   - Deleted on one side: reported, carried only with `--prune`. Edited on one side and deleted
     on the other: the edit wins.
2. Copies every file it replaces here to `~/.config/harness-sync/backups/<time>/` first.
3. Uploads the library and the MCP list, unless another computer wrote to the folder since this
   sync began; then it stops, and running it again picks up both. After an upload it renames
   `rev-<n>` to `rev-<n+1>` (a folder without one gets `rev-1`), and this computer records the
   number it ends at in `state.json`. Files first, number last: a computer can look one version
   behind for a moment, never ahead.
4. MCP servers: the folder's list is the union of every computer's. A server missing from an
   agent it is listed for is added (`claude mcp add-json`, `codex mcp add`); a changed
   definition is rewritten there. Nothing is removed. `~` stands for the home folder, so one
   entry fits computers with different user names.
5. Links: a skill no agent here has yet is linked into every agent's skill folder; one that some
   agent here already has is left as it is, so each computer keeps its own choice of what each
   agent gets. A link into the library whose skill is gone is removed. Real folders, and links
   that point anywhere else, are never touched.
6. Prompt pointers, when `prompt` is set: `CLAUDE.md` must contain `@<core file>`, Codex's
   `AGENTS.md` must be a link to the core file. The old file goes to backups first.

## The reminder at session start

`hook install` adds one SessionStart entry, run when a session starts or resumes, to Claude
Code's `~/.claude/settings.json` and Codex's `hooks.json`. `hook remove` takes it out again and
`hook status` shows it. Other hooks stay as they are, and each file is backed up first. Codex
runs a new entry only after the user trusts it with `/hooks`.

The entry runs `check`. It lists the folder once, three seconds at most, compares the folder's
version with the one recorded here, and looks for library files edited here since the last
sync. When all agree it prints nothing. Otherwise it shows the user one line, which never
reaches the model: what differs, and the sync command. It never stops a session; an unreachable
folder is only reported. It reads the address and password from the same `config.json` as
`sync`, so the hook entry holds no secret.

## First time on a computer

1. Clone this repository and link it as a skill:
   `ln -s <clone> ~/.claude/skills/harness-sync` and `ln -s <clone> ~/.codex/skills/harness-sync`.
2. Write `~/.config/harness-sync/config.json` (the script keeps it at mode 600). The user types
   the password into the file; it never goes through a chat.

   ```json
   {
     "dav": "https://dav.example.com/dav/harness-sync/",
     "user": "me",
     "password": "…",
     "library": "~/.config/harness-sync/skills",
     "agents": {"claude": "~/.claude/skills", "codex": "~/.codex/skills"},
     "union_files": ["CHANGELOG.md"],
     "skip_skills": [],
     "mcp_ignore": ["node_repl", "computer-use"],
     "prompt": {"core": "core/cores/me/core.md", "claude": "~/.claude/CLAUDE.md", "codex": "~/.codex/AGENTS.md"}
   }
   ```

   `HARNESS_SYNC_DAV`, `HARNESS_SYNC_USER` and `HARNESS_SYNC_PASSWORD` override the file.
   `mcp_ignore` names servers an agent adds by itself; they are neither read nor written.
3. Run `status`, then `sync`. The first computer fills the empty folder. On every other one the
   first `sync` lists the differences and stops. Then `sync --join` takes the folder's copy where
   they differ, keeping the copy here in backups; if this computer holds the newer edits,
   `sync --join --keep-here` sends its copies up instead. Either way, files only one side has
   end up on both.
4. Run `hook install`, then trust the new entry in Codex with `/hooks`.

## Don't

- Don't run `sync` on two computers at the same moment; if one says another computer synced
  meanwhile, run it again.
- Don't keep a skill only one computer should have in the library: keep it outside, or name it
  in that computer's `skip_skills`.
- Don't use it for providers, settings, sign-ins or any hook but its own.
- The folder holds the MCP tokens in plain text: share that WebDAV account with no one.
