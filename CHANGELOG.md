# CHANGELOG

## 0.2.0 — 2026-12-17

- Added a version number to the folder: an empty file `rev-<n>`, renamed to `rev-<n+1>` after
  every upload. `sync` reads it before the files and records the number it ends at; `status` and
  `sync` print a Version line.
- Added `check`: one listing of the folder, compared with this computer's number, plus library
  files edited here since the last sync and open conflicts. It prints one `systemMessage` line
  when a sync is due and nothing otherwise, and always exits 0.
- Added `hook install|remove|status`: one SessionStart entry (`startup|resume`) in Claude Code's
  `settings.json` and Codex's `hooks.json` that runs `check`. It leaves other hooks alone,
  backs up first, and changes an entry already there in place, so the positions Codex trusts
  hooks by don't move. The skill now owns this one entry.
- Why: the user wants every session on every computer to start knowing whether its skills are
  current. Code does the checking, so it costs no model turn, and it reminds without blocking. A
  first plan put the number behind a new web service. It was dropped: the folder can hold the
  number itself, which keeps version and content in one place, and the password the hook needs
  is already in `config.json`.
- Checked: 32 checks with two temporary home folders against a scratch folder on the real
  OpenList, which renames with MOVE and stores the empty file. They covered:
  - the first push making rev-1, joining, a push renaming, and a pull recording the number;
  - a bump from a stale number counting on from the folder's;
  - the conflict reminder, an unreachable folder (0.1 s, no sync advice), and state from 0.1;
  - a folder without a version file, and a missing or broken config;
  - hook install twice, in place and remove, each with a backup.

  In a real Claude Code 2.1.312 session the hook ran at startup, and its line was recorded as a
  `hook_system_message`. It was absent from the request built for the model, which did hold the
  UserPromptSubmit hook's context. A listing of the real folder took 0.2 to 0.5 s.
- Not checked: how the desktop app and Codex display the line (Codex runs it only after
  `/hooks` trust).
- Deleted: nothing. Undo when: a client starts passing `systemMessage` to the model or stops
  showing it, or the shared folder moves off WebDAV.

## 0.1.1 — 2026-12-03

- Added `--keep-here` for `--join`: where the two copies differ, the joining computer's goes up
  instead of being replaced by the folder's.
- Why: when the second Mac joined, a session on it had edited eleven skill files minutes after
  the two libraries were aligned. `--join` alone would have put the older aligned copies over
  those edits (kept only in backups). A joining computer is usually the stale one, so the
  folder still wins by default.
- Deleted: nothing. Undo when: `--join` can tell the newer side by itself.

## 0.1.0 — 2026-12-03

First version: keeps the skill library, the MCP servers of Claude Code and Codex, and the two
prompt pointers of a few computers the same through one WebDAV folder, both ways, with one
command.

- Why: the user's two Macs drifted apart; an edit made on one should reach the other with one
  command, and the MCP servers should be the union of both computers'. The skill it replaces,
  dav-skill-pull, only downloaded skills from a Magpie backup; that backup stopped being written
  once Magpie left the computer that uploaded it, and writing into it would also have replaced
  Magpie's providers and settings.
- Each file is compared with the copy from the last sync on that computer, not by modification
  time. Changes on both sides are merged with `git merge-file`; append-only logs keep both sides'
  new lines; what can't be merged becomes `<file>.conflict` beside the copy that stays.
- Deletions travel only with `--prune`. MCP servers are a union and are never removed.
- OpenList's WebDAV ignores If-Match, so the ETag is checked again just before each upload.
- Checked with two temporary home folders against a scratch WebDAV folder: first push, joining a
  second computer that keeps a partial set of Codex links, edits to different files, edits to
  different lines of one file, the same line on both sides, appended rows on both sides,
  deletions with and without `--prune`, an MCP server with a header given to Codex as well, a
  changed MCP definition, and a push from the other computer in the middle of a sync.

Undo when: the user moves the sync to another tool, or a later version replaces this one.
