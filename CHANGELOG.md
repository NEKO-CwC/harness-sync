# CHANGELOG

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
