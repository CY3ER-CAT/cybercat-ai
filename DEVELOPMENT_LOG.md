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

## 2026-12-15: 3D interface and simpler navigation
- Replaced the dashboard with a full-window scene in `desktop/src/scene`. The cat is sculpted in code, with no model files.
- 14 menu items became six places with tabs, plus a first-run checklist.
- The mouth follows the real loudness of the spoken audio.
- Rendering drops to 30 fps while the AI is working, because both share the GPU, and pauses when the window is hidden.
- Shader materials are created directly: React Three Fiber copies a `uniforms` prop, which left the cat black.

## 2026-12-15: natural voices, steady picture
- Speech now uses Kokoro (English) and the Piper `ta_IN-google-medium` voice (Tamil, CC BY-SA 4.0), both on this computer.
- Flashing came from multiplying the animation clock by microphone loudness. Speed is now accumulated instead.
- Microphone level no longer passes through interface state, which had been redrawing the page about 10 times a second.
- A second copy of the backend now exits before touching the shared database.
- `phonemizer` and `espeak-ng` are GPL-3.0, which matters when choosing this project's licence.

## 2026-12-15: steady screen during replies
- In still mode the scene recoloured on every thinking, working and speaking change, which looked like flashing. Only approval,
  stopped and offline recolour it now.
- Connection drops under 4 seconds are no longer shown, and a reconnect no longer clears the open conversation.
- Repository renamed to `cybercat-ai`. The app itself is still called CY3ER CAT.

- Gentle movement is the default again: the head, eyes, mouth and rings move while colour and brightness stay steady.

## 2026-12-15: the real cause of the flashing, and cat modes
- The head shader could output NaN when a point on the face looked straight at the camera. Bloom spread that pixel over the whole
  scene, so the picture went black for single frames in bursts (23 of 959 frames). Clamping fixed it: 0 of 2,400 in a harder test.
  The earlier entries describe real but smaller problems.
- Normal, Hacker and Monster modes change colour and expression, and are announced aloud. They do not change permissions.
- Removed the eye blink and ear twitch.
- STOP now switches to Normal mode and Resume to Hacker mode, spoken aloud. STOP also survives a restart.

## 2026-12-15: real mouth, greeting, quiet home screen
- The lips now part to show a hollow, tongue and fangs. Shapes come from the audio: loudness opens the jaw, dark vowels round it,
  bright vowels widen it, and "s" sounds keep the teeth together. The whole track is sent once and played locally, in time.
- The cat greets Chief aloud when the app opens. Settings under Voice can turn it off.
- Home shows only the cat and microphone. Typing, replies and history are under Chat.

- STOP is now a full sleep (tools, chat, microphone off, model unloaded). Every launch starts asleep; the greeting moved to the first Resume.

## 2026-12-15: wake by voice, plans, skills
- Asleep, the microphone button listens only for a wake-up call such as "wake up bro". Everything else it hears is dropped.
- Bigger jobs are planned in up to 5 steps and run one by one with the right agent. A blocked step is retried once; two blocked
  steps end the plan. A step that claims to have written something is checked against the tool log, because the local model
  sometimes described a file without saving it.
- Skill guides are read from `~/.claude/skills`, `~/.agents/skills`, OpenJarvis (TOML recipes) and `~/.openjarvis/skills`.
  Guides that need image generation, video or other missing tools are left out. Skills never add permissions.

- The Mac build used the hardened runtime without the audio-input entitlement, so macOS gave the microphone no sound and no error. Fixed,
  and silence is now reported. The app also opens Ollama by itself.

## 2026-12-15: Claude as the only brain
- Settings > General > My brain switches every question to Claude. It runs the user's own unmodified `claude` command (`claude -p`)
  with all built-in tools off, so tools still go through our gateway. The app never reads or stores the Claude login, and API keys
  are removed from the command's environment so it cannot bill one.
- There is no fallback to another model in this mode, including for messages marked private. Memory search uses words only.

## 2026-12-15: Opening websites
- There was no tool for websites, so "open YouTube in Brave" tried to open an app and then asked for Accessibility. Added open_website.
  Plain requests ("open YouTube", "play X on YouTube") are recognised in computer/sites.py and run without a model.
- Speech recognition gets a list of app and site names, and the assistant is told that voice text may be misheard.

## 2026-12-15: Faster voice commands
- Plain "open <app>" requests start the installed app without a model (computer/apps.py), with close spellings accepted for harmless apps.
- Language detection and transcription share one encoding, which halves recognition time. Speech ends after 0.6 s of silence, not 0.8 s.
- Speech models load side by side, and the window reconnects quickly while the service starts.

## 2026-12-16: Open means awake
- By Chief's choice, opening the window now wakes the cat, turns the microphone on and greets with the time and date. The microphone buttons
  on Home and Chat are gone; the Voice page still has the controls.
- STOP and closing the window turn the microphone off. "Go to sleep" by voice keeps it on for the wake-up call only.
- Background starts and service restarts stay asleep.
- The microphone check compares with recent room noise instead of a fixed multiple, and quiet recordings are made louder before recognition.
  At 27% input volume the old check missed quiet speech completely.

## 2026-12-16: Connected apps, Telegram remote, learning
- Gmail through IMAP and SMTP with an app password in the Keychain. Sending is level 4 and always shows the exact text first.
- WhatsApp, Telegram and Instagram chats open with a prepared message. Personal accounts have no official sending API, so Chief presses Send.
- The phone page fails on Wi-Fi that isolates devices, so Chief's own Telegram bot is a second remote. It answers one paired user,
  ignores messages older than 5 minutes and can approve up to level 4 after showing the full action.
- Optional learning: lasting facts from what Chief says, plus foreground app names by time of day. No screens, typing or window titles.

## 2026-12-16: Connected services
- "Connect to Vercel" opens the service's own sign-in page (remote MCP server, OAuth with client registration and PKCE). GitHub uses the sign-in of the
  `gh` command; Render needs a pasted key. Tokens are in the Keychain.
- Reading runs by itself; changes are level 4 and deletions level 5. A tool name that sounds like a change overrides a read-only claim.
- 26 of the listed services accepted registration on this date. Figma only admits approved apps. Netlify was not reachable to test.

## 2026-12-16: Facial expressions and talking again
- Eleven expressions (desktop/src/mood.ts) move eyelids, eyebrows, mouth corners, cheeks, ears and head. Words being spoken choose the feeling,
  Chief's own words get a reaction, and "show me an angry face" holds one for 9 seconds.
- Speaking again used to cancel the answer and start the next before the first had ended, which made the cat say it was still working. It now
  waits for the cancelled one. Planned jobs and open approvals are not cancelled by talking; the newest question is answered afterwards.
- Service tools are judged by whole words, so reading a "deployment" no longer asks for approval.

## 2026-12-16: Faces that suit the situation
- The AI marks its reply with hidden <face:...> tags (core/faces.py), spoken in time with each sentence. Word rules are only for replies made
  without the AI, and routine words such as "opened" no longer cause a smile. The resting face is neutral.
- Angry turns the cat red, and Chief can ask for a colour. All everyday agents can open desktop apps.

## 2026-12-16: Switching brains by asking
- "Switch to local model", "switch to Claude" and "download local model" (core/brain.py) need no AI, so they work when the Claude limit is
  used up; that message now says so and when it resets. The choice changes only if the new brain works.
- Happy, laughing and loving faces are much softer.
- Default local model is now qwen3.5:2b for quick answers. Small models get short instructions, few tools, no planning, and are stopped when
  they repeat a step.

## 2026-12-16: Everyday helpers and listening while talking
- Added computer/everyday.py; sources are credited in THIRD_PARTY.md.
- Speech recognition and replies are English only. Names can be added under Voice > Words I should know.
- When Chief speaks over an answer, the cat pauses, listens, finishes the answer, then acts. Its own echo is judged by expected loudness,
  so quiet speech, or speech over a very loud cat, can be missed.

## 2026-12-16: WhatsApp by chat name
- connections/whatsapp.py finds a chat by name in the Mac app, checks the opened name, writes the message, and sends it after approval.
  Plain requests need no model. It needs Accessibility, which macOS forgets after each rebuild because the app has no Apple certificate.

## 2026-12-16: Screen, Settings pages, stable signature
- "What is on my screen" takes one picture and gives it to the AI (computer/look.py). Settings pages open by link (computer/settings.py).
- scripts/sign-mac.sh signs with a certificate kept in ~/.cy3er-signing, so macOS permissions survive updates on this computer.

## 2026-12-16: Quicker commands
- Speech runs on the Apple graphics chip (experimental in CTranslate2, falls back to the processor). Words are worked out during a pause, and
  complete harmless commands (core/instant.py) start at once. Doubtful words are dropped.
- "Create a new page" uses the Notion app shortcut (connections/notion.py). The 3D scene draws 30 times a second.

- macOS tells a running program nothing when Accessibility is switched on, so with_access (computer/adapters.py) does the work in a new process then.

- WhatsApp: "me" is the chat marked (You) and needs no approval; an open chat is used as it is. The front app is read from the window list,
  because NSWorkspace goes stale in a program without an event loop.

- The cat can work inside any app: app_look reads its window and app_act uses one control (computer/hands.py, agent-desktop). Sending, deleting,
  paying and similar buttons are confirmed, judged from the real name of the control. Password, card and code fields are refused.
- Work in a named app goes to the sysadmin agent without a plan. A sentence that ends on "to", "and", "called" is given a longer pause.
- Smart Turn v3.2 was tried and left out: it called 36% of unfinished test sentences finished with over 90% confidence.
- tests/test_behaviour.py holds over 1,200 sentences and controls with what should happen.

- Only what matters is confirmed on this Mac: sending to others, deleting, paying, account changes, risky commands, sensitive apps. Clicks by position are judged
  by the real name of what is there. From a phone everything is still confirmed.
- "Mute cat" (top bar, or by voice) sets cat_silent: it listens as before and Home shows its answers as text.
- Menus that agent-desktop refuses in the background are opened in front. Claude limits are read from Claude's own rate_limit_event.

- research/social.py: social_search (GitHub, YouTube through Agent Reach; Reddit, X through our web search) and social_read. Reels are read from the public embed page;
  the words shown (Vision) and spoken (Whisper) are worked out locally. No logins are used. A message with such a link goes to the research agent.
