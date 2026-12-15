# Status

Tested means it was run on this Mac (macOS 27, M5) and the result was checked.

## Working and tested
- [x] Mac app builds, launches, starts its backend, restarts it after a crash, and leaves nothing behind on quit
- [x] Local AI chat with streaming, tool use, memory across conversations, web research
- [x] Building a small program, writing its tests and running them
- [x] Permission gateway, approvals, STOP, sandbox, audit log
- [x] Remote access over TLS: pairing, approval, chat, revocation (from this computer, not yet from a phone)
- [x] Speech recognition and wake phrase in English, and recognition in Tamil, using synthesised speech

## Built, not fully tested
- [ ] Live microphone conversation and wake phrase with a real voice in a real room
- [ ] OpenAI, Gemini and Anthropic: tested with simulated replies only, no keys available
- [ ] Mouse, keyboard, drag and OCR on real apps
- [ ] Start at login
- [ ] Windows: code and build workflow are written, never run. OCR is not implemented there

## Not built
- [ ] Email beyond what you do by hand in your mail app
- [ ] Browser automation beyond reading pages and general desktop control
- [ ] VS Code extension, GitHub integration beyond the `git` and `gh` commands
- [ ] PostgreSQL, Docker services, MFA for remote devices, remote voice
- [ ] Automatic memory expiry controls, project-specific memory in the interface
- [ ] Apple notarisation, choice of licence
