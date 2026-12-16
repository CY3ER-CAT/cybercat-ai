# Guide

## Finding things
Press the microphone to talk. Open Chat to type and read replies. The six cards open everything else; Back or Escape returns.

Chat: conversation, history | Build: projects, code, research | My computer: control, automation, phone | Voice | Memory: facts, history |
Settings: models, agents, security

If the 3D is too heavy, choose Still 3D or Low resource in Settings.

## Cat modes
The cat switches by itself: STOP means Normal mode and sleep, Resume means Hacker mode and awake, and it says so
aloud. Opening the app wakes it, turns the microphone on and greets you with the time and date. Closing the window turns the microphone off. Asleep, the microphone, chat and tools are off and the AI model is unloaded. You can also type or say
"hacker mode", "monster mode" or "normal mode". Modes change only how the cat looks.

## Waking it
Open the app or press Resume. Say "go to sleep" and it sleeps but still listens for "wake up bro" or "awake me bro"; STOP turns the microphone off too.
Under Voice you can let it always listen for the wake-up call while asleep.

## Bigger jobs and skills
Ask for a whole job, for example "build a website for my shop and then check it". The plan appears in Chat with live progress.
Settings > Skills shows the guides it can use and lets you add folders.

## Voice
Open Voice. "Start talking" holds a conversation; "Wait for Hey Cyber Cat" listens for the wake phrase. The first
use downloads a 480 MB speech model. The natural
voices download once too (about 350 MB for English, 77 MB for Tamil) and then run on this computer. Pick one under Voice.

## Using your Claude plan
Install Claude Code, run `claude auth login`, then choose Claude under Settings > General > My brain. Everything then goes to Claude
and counts toward your plan's limits. This is for your own use on your own computer, with your own sign-in. If you offer this app to
other people, Anthropic's terms ask for API keys instead: see https://code.claude.com/docs/en/legal-and-compliance.

Say "switch to local model" to use the model on this computer instead, for example when the Claude limit is used up, and "switch to
Claude" to go back. "Download local model" fetches it (about 6.6 GB).

## Cloud models
Settings > AI providers: save a key, press Test, turn on "Allow cloud models", then choose a model for each kind of work.
Cloud models are used only where you pick them. Adding one for Tamil is recommended: the local model writes poor Tamil.

## Connected apps
My computer > Apps connects Gmail (with a Google app password) and your own Telegram bot, which lets you use me from your phone on any
network. WhatsApp, Telegram and Instagram chats need no setup: I write the message and you press Send.

Say "connect to Vercel" (or Notion, Supabase, GitHub and others in the list) and that service's own page opens; press Allow. I read by myself,
ask before changing anything, and deleting can only be approved at the computer.

## Learning
Memory > Learning turns it on or off, shows what was picked up and can forget all of it.

## Remote access
This page needs both devices on the same home Wi-Fi. College, hostel and public Wi-Fi usually block it; connect the computer to your phone's hotspot instead.
1. Install a private VPN such as Tailscale on both devices. Without one, it works only on the same Wi-Fi.
2. My computer > Phone > choose the address > Turn on > Create pairing code.
3. Open the shown address on the phone, compare the certificate fingerprint, and enter the code.
4. Approve the device at the computer and choose its level.

The computer must be awake. Never forward port 8738 from your router.

## Problems
- **"Every model failed"**: open the Ollama app, then Settings > ollama > Test.
- **Slow replies or memory above 90%**: the 9B model needs about 7 GB. Close other apps or use a smaller model.
- **Clicks do nothing**: after rebuilding the app, macOS may need Accessibility switched off and on again.
- **Service log**: `service.log` in the data folder.
