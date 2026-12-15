# Security model

| Level | Examples | What happens |
| --- | --- | --- |
| 1-2 | Read approved files, open apps, search the web | Runs |
| 3 | Edit files, run programs | Runs in the workspace and in projects you marked "Edit without asking"; otherwise asks |
| 4 | `git push`, `gh`, `curl` | Always asks |
| 5 | Trash, `sudo`, `rm`, shells | Always asks. A phone can never approve it |

Clicks, typing, shortcuts and reading the whole screen always ask.

- An approval covers one exact action, works once and expires after 10 minutes.
- File tools reach only registered projects and `~/CY3ER-Workspace`. Credential files, Git internals, the app's own data
  and the app's own source are blocked.
- On a Mac, commands run inside the system sandbox: writes only in the project and package caches, no access to keys or
  browser data, and no network unless the command is an installer or an approved level 4 command.
- **Windows has no such sandbox**, so running any program there always asks.
- API keys are stored in Keychain or Credential Manager. The AI has no tool to change settings, projects or permissions.
- The audit log is chained by hash, so edits to past entries are detectable. Someone with full access to your account could
  still rebuild the whole chain.
- STOP cancels running work and pending approvals, and blocks every tool until you resume at the computer.

## Limits to know about

- Web pages and files can contain text that tries to trick the AI. The gateway limits the damage; it cannot prevent every
  attempt. Read approvals before accepting them.
- "Edit without asking" lets the AI change and run code in that folder freely. Use it only where Git can undo mistakes.
- An approved level 4 command can use your saved logins, for example for GitHub.
