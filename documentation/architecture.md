# How it works

```
Desktop app (Tauri + React)        Phone browser
        | token, 127.0.0.1:8737          | TLS, port 8738, paired devices only
        v                                v
   Desktop API                      Remote API (small, separate)
        \________________  ______________/
                         \/
        Orchestrator -> one of 10 agents -> model router -> Ollama or a cloud provider
                         |
                         v
        Permission gateway -> files, terminal, desktop, web, memory, security scan
                         |
                         v
              SQLite: history, approvals, audit log
```

- `backend/app/security/gateway.py` is the only way a tool can run. UI buttons, agents and phones all go through it.
- `backend/app/agents/orchestrator.py` runs the loop: ask the model, run its tools one at a time, repeat, up to 30 steps.
- `backend/app/intelligence/router.py` picks a model by type of work and falls back if one fails before replying.
- `backend/app/computer/adapters.py` holds the Mac and Windows desktop control, behind one interface.
- `desktop/src-tauri/src/main.rs` starts the backend, restarts it if it crashes, and owns the menu bar icon.

Data lives in `~/Library/Application Support/CY3ER-CAT` (Mac) or `%LOCALAPPDATA%\CY3ER-CAT` (Windows).
After changing `database/models.py`, run `uv run python ../scripts/make_migration.py "what changed"` from `backend/`.
