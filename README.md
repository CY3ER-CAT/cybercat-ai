# CyberCat AI

A personal AI assistant that runs on your own computer. It chats and talks in English and Tamil, writes and tests code,
researches the web, remembers what you tell it, and operates your desktop. It asks before anything risky.

![Dashboard](documentation/images/dashboard.png)

## Install on a Mac

1. Install [Ollama](https://ollama.com) (CY3ER CAT opens it for you), then run `ollama pull qwen3.5:9b` and `ollama pull qwen3-embedding:0.6b`.
2. Run `scripts/build-mac.sh` (needs uv, Node 22+ and Rust), then open the `.dmg` in
   `desktop/src-tauri/target/release/bundle/dmg` and drag CY3ER CAT to Applications.
3. Follow the short checklist in the app and grant Accessibility and Screen Recording when asked.

The app is signed for local use only. Sharing it with other people needs an Apple Developer ID and notarisation.

Windows: the GitHub workflow in `.github/workflows/build.yml` is set up to build an installer. It has not been run yet.

## Documentation

- [How it works](documentation/architecture.md)
- [Security model](documentation/security.md)
- [Using voice, cloud models and remote access](documentation/guide.md)
- [What is done and what is not](TASKS.md)
- [Development log](DEVELOPMENT_LOG.md)

## Develop

```sh
scripts/dev.sh                            # run from source
cd backend && uv run pytest               # backend tests
cd desktop && npm test                    # interface tests
```
