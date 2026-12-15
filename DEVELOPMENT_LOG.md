# Development log

## 2026-12-15: first working version
Built the backend, ten agents, voice, desktop control, remote access and the Mac app.

Problems found by running it, and fixed:
- The local token was created too late for a fresh install.
- STOP, cancel and remote approvals ran off the main loop and might not wake the task they were stopping.
- The assistant claimed a CPU check it had not run. The prompt now forbids this, but a small local model can still slip.
- CPU always read 0% on first use.
- The packaged backend broke when loading speech recognition (missing multiprocessing support).
- Rust `strip` produces libraries macOS 27 will not load, so it is turned off.

Choices:
- `embeddinggemma` does not load in Ollama 0.40.21, so memory search uses `qwen3-embedding:0.6b`.
- The wake phrase is found by transcribing short bursts of speech. It needs no custom training but uses more power than a
  dedicated wake-word model.
- Separate name, port and data folder from the existing `com.cy3ercat.jarvis-*` services, which were not touched.
