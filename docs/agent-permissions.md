# What a coding agent may run on its own

Some steps here need things a sandboxed agent usually doesn't have: reading the Photos library (macOS
Full Disk Access) and talking to the Photos app (Apple Events). This page says which commands an agent
may run by itself, which always wait for the person, and how to set that up in Claude Code or any other
tool. AGENTS.md points here.

## The groups

| Group | Commands | Who runs it |
|---|---|---|
| **Read-only, no cost** | `.venv/bin/python scripts/photos_tree.py [--albums]` (where folders and albums sit in Photos now; needs only permission to control Photos), `.venv/bin/python scripts/apply_albums.py` with no flags (the plan: a dry run; reads only files in the repo) | The agent, when the setup below allows it. Otherwise give the person the exact command and read the result |
| **Read-only, needs Full Disk Access** | `.venv/bin/python scripts/photos_report.py [--library PATH]` (a look at the library), and `scan_photos.py` (see below) | Whoever's app has Full Disk Access. When only Terminal.app has it, the person runs these in Terminal.app and the agent reads the results (`work/photos-report.json`, `dashboard/data/`) |
| **Needs a yes: changes Photos** | `apply_albums.py --apply`, `apply_albums.py --undo-renames` | Only after the person has seen the plan and said yes (AGENTS.md rule 5). Set up as "always ask" |
| **Needs a yes: costs money** | `label_claude.py`, `label_extras.py` (also `--calibrate`), `discover.py` (without `--dry-run`), `propose_albums.py`, `label_jev.py` | The person, in their own terminal: these read the provider key in `.env`, which agents must not read. Show the estimate first and wait for a yes |

**Not pre-approved on purpose: `scan_photos.py`.** Today an item's id is its place in the scan, so a rescan after new photos arrive renumbers everything and clears the paid labels and extras (see `docs/ideas.md`, idea 1). Ask before every scan until ids are tied to each photo's own Photos id.

Everything else in the repo (tests, dry runs with `--dry-run`, reading files in `work/` and `dashboard/data/`) needs no special access.

## What the computer needs

- **Full Disk Access** for the app the agent's commands run under (Terminal, or the desktop app the agent runs in), to read `~/Pictures/*.photoslibrary`. System Settings > Privacy & Security > Full Disk Access. This is the person's choice: giving it to the agent's app lets every command that app runs outside its sandbox read the whole disk. The narrow option is Full Disk Access for Terminal.app only; then `photos_report.py` and `scan_photos.py` run in Terminal.app by the person, and `photos_tree.py` (which only needs Automation) can still run from the agent.
- **Automation permission** for that app to control Photos (macOS asks the first time).
- A command that needs either one has to run outside the agent's sandbox, because a sandbox blocks both ("Operation not permitted" on the library, "Connection invalid" from `osascript`).

## Claude Code

Put this in the project's `.claude/settings.local.json` (git-ignored, applies to this project only; Claude Code's sandbox docs list it as a place for sandbox settings). `excludedCommands` runs these commands outside the sandbox; `allow` skips the prompt; `ask` makes the two commands that change Photos always ask. A pattern ending in ` *` matches the command with or without arguments; the plan dry run has none on purpose, so it never matches `--apply`.

```json
{
  "sandbox": {
    "excludedCommands": [
      ".venv/bin/python scripts/photos_tree.py *",
      ".venv/bin/python scripts/apply_albums.py"
    ]
  },
  "permissions": {
    "allow": [
      "Bash(.venv/bin/python scripts/photos_tree.py *)",
      "Bash(.venv/bin/python scripts/apply_albums.py)"
    ],
    "ask": [
      "Bash(.venv/bin/python scripts/apply_albums.py --apply *)",
      "Bash(.venv/bin/python scripts/apply_albums.py --undo-renames *)"
    ]
  }
}
```

This is for a Mac where only Terminal.app has Full Disk Access. If the agent's app has it too, `photos_report.py` can join both lists (`.venv/bin/python scripts/photos_report.py *`).

Run the commands exactly as written, from the repo folder: a command chained after `cd ... &&` or piped into another (`| head`) doesn't match a pattern and stays sandboxed (it then fails with "Connection invalid"; checked 2026-12-22). The agent can't write this file itself (Claude Code protects its settings files); the person adds it.

Checked on 2026-12-22 (Claude Code in the Claude desktop app, macOS 26): `photos_tree.py` ran outside the sandbox with no prompt and read Photos. Commands typed into the desktop app's own terminal panel run as that app, so they too need the app to have Full Disk Access to read the library; with Terminal-only access, run the scan and the report in Terminal.app.

## Other tools

Give the same groups the same treatment in that tool's own approval settings: let the read-only commands run without a prompt and outside its sandbox, make the two `apply_albums.py` flags always ask, and keep `.env` unreadable. If the tool can't do that, hand the person each command and read what it printed.
