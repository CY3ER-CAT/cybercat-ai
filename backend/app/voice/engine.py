"""Local voice: microphone -> speech detection -> Whisper -> assistant -> natural system or cloud voice.

The microphone opens only while the user has switched voice on. Audio stays in memory and is never saved.
"""
import asyncio
import logging
import os
import platform
import re
import sys
import tempfile
import threading
import time
import wave
from collections import deque
from pathlib import Path

import httpx
import numpy as np

from app.core import faces, quiet
from app.core.config import IS_MAC, IS_WINDOWS, data_dir
from app.core.events import bus
from app.database.session import get_pref
from app.security import audit
from app.security.secrets import get_key
from app.voice.neural import NAMES, VOICES, neural

log = logging.getLogger(__name__)
RATE, BLOCK = 16_000, 480  # 30 ms blocks
WAKE = re.compile(r"^\W*(?:hey|hay|hi|hello|ok|okay|a)?\W*(?:cyber|siber|cyba|saiber|cypher|சைபர்|சைபெர்)\W*(?:cat|kat|cad|cut|கேட்|கேட்டு?)\b[\s,.!?]*", re.IGNORECASE)
TAMIL = re.compile(r"[஀-௿]")
STOP_WORDS = re.compile(r"^\W*(?:stop(?: it| talking| now)?|quiet|be quiet|shut up|enough|நிறுத்து)\W*$", re.IGNORECASE)
UNSURE = -0.85  # below this the words are mostly invented from noise
SENTENCE = re.compile(r"(.+?[.!?।\n]+)(?=\s|$)", re.DOTALL)


_NAME = r"(?:(?:hey|hi|ok|okay|yo|come on)\W+)?(?:(?:cyber|siber|cyba)\W*(?:cat|kat)\W+)?"
_TAIL = r"(?:\W+(?:bro+|bruh|brother|buddy|man|dude|chief|please|now|cat|cyber ?cat|da|machi))*\W*$"
WAKE_UP = re.compile(rf"^\W*{_NAME}(?:a?wake(?:n)?(?: me| you)?(?: up)?|(?:i'?m )?awake|get up|rise and shine|resume|hacker mode|"
                     rf"எழுந்திரு|எழு|முழிச்சுக்கோ){_TAIL}", re.IGNORECASE)
GO_SLEEP = re.compile(rf"^\W*{_NAME}(?:go to sleep|go back to sleep|sleep(?: now)?|good ?night|turn (?:yourself )?off|shut ?down|"
                      rf"normal mode|தூங்கு){_TAIL}", re.IGNORECASE)


def wants_wake(text: str) -> bool:
    """A short call to wake up, such as "awake me bro". Ordinary talk that mentions waking is ignored."""
    return strip_wake(text) == "" or bool(WAKE_UP.match(text))


def strip_wake(text: str) -> str | None:
    """Text after the wake phrase, or None when the phrase is absent."""
    match = WAKE.match(text)
    return text[match.end():].strip() if match else None


class Recognizer:
    def __init__(self) -> None:
        self._model, self._name = None, ""
        self._lock = threading.Lock()

    def downloaded(self) -> bool:
        return any((data_dir() / "models").glob(f"*whisper-{get_pref('stt_model', 'small')}/snapshots/*/model.bin"))

    def load(self) -> None:
        from faster_whisper import WhisperModel
        with self._lock:
            name = get_pref("stt_model", "small")
            if self._model is None or self._name != name:
                # After the first download, load from disk only: voice then works offline.
                place = {"local_files_only": self.downloaded(), "download_root": str(data_dir() / "models")}
                try:
                    if not IS_MAC or platform.machine() != "arm64":
                        raise ValueError("no Apple graphics chip")
                    self._model = WhisperModel(name, device="mps", compute_type="float16", **place)  # twice as fast
                except (ValueError, RuntimeError) as exc:
                    log.info("speech on the processor: %s", exc)
                    self._model = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=min(6, os.cpu_count() or 4), **place)
                self._name = name

    def transcribe(self, audio: np.ndarray) -> tuple[str, str]:
        self.load()
        # Bring a quiet microphone up to a normal loudness; never so far that plain noise becomes loud.
        audio = audio * min(8.0, max(1.0, 0.5 / (float(np.abs(audio).max()) + 1e-6)))
        with self._lock:
            words = ", ".join(get_pref("vocabulary") or [])
            segments, _ = self._model.transcribe(audio, language="en", vad_filter=True, beam_size=3, condition_on_previous_text=False,
                                                 initial_prompt=f"{PROMPT} {words}".strip())
            text = " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.6 and s.avg_logprob > UNSURE)
        return text.strip(), "en"


LIP_STEP = 0.04


def mouth_shapes(path: Path) -> list[list[float]]:
    """[open 0..1, shape -1 round .. 1 wide] every 40 ms, measured from a 16-bit WAV. Empty for other formats."""
    try:
        with wave.open(str(path)) as file:
            if file.getsampwidth() != 2:
                return []
            rate, channels = file.getframerate(), file.getnchannels()
            samples = np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    except (wave.Error, EOFError):
        return []
    samples = samples[: len(samples) // channels * channels].reshape(-1, channels).mean(axis=1)
    step = int(rate * LIP_STEP)
    frames = samples[: len(samples) // step * step].reshape(-1, step)
    if not len(frames):
        return []
    loud = np.sqrt(np.mean(frames**2, axis=1))
    spectrum = np.abs(np.fft.rfft(frames * np.hanning(step), axis=1)) ** 2
    pitch = np.fft.rfftfreq(step, 1 / rate)
    vowel, hiss = (pitch > 250) & (pitch < 3500), pitch > 3800
    energy = spectrum[:, vowel].sum(axis=1) + 1e-9
    centre = (spectrum[:, vowel] * pitch[vowel]).sum(axis=1) / energy
    hissing = spectrum[:, hiss].sum(axis=1) / (spectrum[:, hiss].sum(axis=1) + energy)
    opening = np.clip(loud / (np.percentile(loud, 92) + 1e-6), 0, 1) ** 0.8
    opening = np.where(opening < 0.12, 0, opening * (1 - 0.75 * np.clip(hissing * 1.6, 0, 1)))  # "s" keeps the teeth together
    shape = np.clip((centre - 950) / 600, -1, 1)  # dark vowels (oh, oo) are round, bright ones (ee) are wide
    return [[round(float(o), 2), round(float(w), 2)] for o, w in zip(opening, shape, strict=True)]


def envelope(path: Path) -> np.ndarray:
    """Loudness of every 30 ms, or nothing for a format we cannot read."""
    try:
        with wave.open(str(path)) as file:
            step, channels = int(file.getframerate() * BLOCK / RATE), file.getnchannels()
            samples = np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    except (wave.Error, EOFError, ValueError):
        return np.zeros(0, np.float32)
    samples = samples[::channels]
    return np.sqrt(np.mean(samples[: len(samples) // step * step].reshape(-1, step) ** 2, axis=1))


def rest_of(path: Path, seconds: float) -> Path:
    try:
        with wave.open(str(path)) as file:
            settings = file.getparams()
            file.setpos(min(file.getnframes(), int(seconds * file.getframerate())))
            frames = file.readframes(file.getnframes())
    except (wave.Error, EOFError):
        return path
    target = path.with_name("rest.wav")
    with wave.open(str(target), "wb") as file:
        file.setparams(settings)
        file.writeframes(frames)
    return target


class Speaker:
    """Speaks sentences in order. `stop` cuts the current one off immediately."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue[tuple[str, str | None]] = asyncio.Queue()
        self.process: asyncio.subprocess.Process | None = None
        self.speaking = False
        self.recent: deque[str] = deque(maxlen=4)  # what we said last, to recognise our own voice
        self._played: deque[tuple[float, np.ndarray]] = deque(maxlen=4)  # when each piece started and its loudness
        self._go = asyncio.Event()
        self._go.set()
        self.turn = 0  # goes up on every stop, so prepared speech is dropped
        self._task: asyncio.Task | None = None

    def say(self, text: str, face: str | None = None) -> None:
        text = re.sub(r"```.*?```", " code omitted ", text, flags=re.DOTALL)
        text = re.sub(r"https?://\S+", "link", re.sub(r"[*_`#>|]", "", text)).strip()
        if text and not quiet.on():
            self.queue.put_nowait((text, face))
            if self._task is None or self._task.done():
                self._task = asyncio.create_task(self._drain())

    async def _drain(self) -> None:
        self.speaking = True
        bus.publish("voice", state="speaking")
        try:
            with tempfile.TemporaryDirectory(prefix="cy3er-tts-") as folder:
                count, upcoming = 0, None
                while upcoming or not self.queue.empty():
                    turn, words, current = upcoming or self._prepare(folder, count)
                    upcoming, count = None, count + 1
                    path = await current
                    if turn != self.turn:
                        continue  # interrupted: drop speech prepared before the stop
                    # Prepare the next sentence while this one plays, so there is no gap.
                    if not self.queue.empty():
                        upcoming = self._prepare(folder, count)
                    await self._play(path, *words)
        except (OSError, RuntimeError, httpx.HTTPError) as exc:
            bus.publish("voice", state="error", detail=f"Speech failed: {type(exc).__name__}")
        finally:
            self.speaking = False
            bus.publish("voice", state="idle")

    def _prepare(self, folder: str, number: int) -> tuple[int, tuple[str, str | None], asyncio.Task]:
        target = Path(folder, str(number))
        target.mkdir()
        words = self.queue.get_nowait()
        return self.turn, words, asyncio.create_task(self.synthesize(words[0], target))

    async def synthesize(self, text: str, folder: Path) -> Path:
        tamil = bool(TAMIL.search(text))
        if get_pref("tts_engine", "system") == "openai" and get_pref("allow_cloud", False) and get_key("openai"):
            path = folder / "speech.wav"
            async with httpx.AsyncClient(timeout=30) as client:
                response = await client.post("https://api.openai.com/v1/audio/speech",
                                             headers={"Authorization": f"Bearer {get_key('openai')}"},
                                             json={"model": get_pref("openai_tts_model", "gpt-4o-mini-tts"), "input": text,
                                                   "voice": get_pref("openai_voice", "alloy"), "response_format": "wav"})
            if response.status_code == 200:
                path.write_bytes(response.content)
                return path
            log.warning("Cloud speech returned %s; using the system voice", response.status_code)
        rate = int(get_pref("voice_rate", 185))
        voice = get_pref("voice_ta", "ta_0") if tamil else get_pref("voice_en", "af_heart")
        if voice in NAMES:
            language = "ta" if tamil else "en"
            if neural.ready(language):
                path = folder / "speech.wav"
                await asyncio.to_thread(neural.synthesize, text, voice, rate / 185, path)
                return path
            neural.fetch(language)
            voice = "Vani" if tamil else "Rishi"
        source = folder / "text.txt"
        source.write_text(text, encoding="utf-8")
        path = folder / "speech.wav"
        if IS_MAC:
            argv = ["/usr/bin/say", "-v", voice, "-r", str(rate), "-f", str(source), "-o", str(path),
                    "--data-format=LEI16@22050"]
        elif IS_WINDOWS:
            argv = ["powershell", "-NoProfile", "-Command",
                    ("Add-Type -A System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                    "$s.SetOutputToWaveFile($args[1]); $s.Speak((Get-Content -Raw -Encoding UTF8 $args[0])); $s.Dispose()"),
                    str(source), str(path)]
        else:
            raise RuntimeError("No system voice on this platform")
        proc = await asyncio.create_subprocess_exec(*argv, stderr=asyncio.subprocess.PIPE)
        _, error = await proc.communicate()
        if proc.returncode or not path.exists():
            raise RuntimeError(error.decode(errors="replace")[:200] or "Speech synthesis failed")
        return path

    async def _play(self, path: Path, text: str = "", face: str | None = None) -> None:
        if IS_MAC:
            argv = ["/usr/bin/afplay", "-v", str(get_pref("voice_volume", 1.0)), str(path)]
        else:
            argv = [sys.executable, "-c", "import sys,winsound;winsound.PlaySound(sys.argv[1],winsound.SND_FILENAME)", str(path)]
        shapes, loudness = await asyncio.gather(asyncio.to_thread(mouth_shapes, path), asyncio.to_thread(envelope, path))
        turn, at = self.turn, 0.0
        self.recent.append(text)
        while True:
            await self._go.wait()
            if turn != self.turn:
                return
            if at:  # continue where we were held, from a moment before
                argv[-1] = str(await asyncio.to_thread(rest_of, path, at))
            self.process = await asyncio.create_subprocess_exec(*argv)
            started = time.monotonic()
            self._played.append((started, loudness[int(at * RATE / BLOCK):]))
            bus.publish("lips", step=LIP_STEP, shapes=shapes[int(at / LIP_STEP):], text=text[:400], face=face)  # sent whole, so mouth and face stay in time
            try:
                await self.process.wait()
            finally:
                self.process = None
                bus.publish("lips", step=LIP_STEP, shapes=[])
            if self._go.is_set() or turn != self.turn:
                return
            self._played[-1] = (started, self._played[-1][1][:int((time.monotonic() - started) * RATE / BLOCK)])
            at = max(0.0, at + time.monotonic() - started - 0.5)

    def hold(self) -> None:
        """Go quiet to listen, keeping our place."""
        self._go.clear()
        if self.process:
            self.process.kill()

    def carry_on(self) -> None:
        self._go.set()

    def expected(self, when: float) -> float:
        """Our own loudness around that moment, allowing for the delay of the speakers and the echo of the room."""
        loudest = 0.0
        for started, loudness in self._played:
            first, last = int((when - started - 0.45) * RATE / BLOCK), int((when - started) * RATE / BLOCK) + 1
            if last > 0 and first < len(loudness):
                loudest = max(loudest, float(loudness[max(0, first):last].max(initial=0)))
        return loudest

    def said(self, text: str) -> bool:
        """True if this is our own sentence, heard back."""
        words = re.findall(r"\w+", text.lower())
        own = set(re.findall(r"\w+", " ".join(self.recent).lower()))
        return len(words) >= 2 and sum(w in own for w in words) / len(words) > 0.75

    def stop(self) -> None:
        self.turn += 1
        self._go.set()
        while not self.queue.empty():
            self.queue.get_nowait()
        if self.process:
            self.process.kill()


# Names that are often misheard. Names only: given a whole command, the recogniser can repeat it when nobody spoke.
PROMPT = "Hey Cyber Cat. Wake up bro. YouTube, Brave, Chrome, Google, Gmail, WhatsApp, Instagram, GitHub, VS Code, Vercel, Render, Notion, Supabase."
NO_SOUND = ("no sound is reaching me. Open System Settings > Privacy & Security > Microphone, turn on CY3ER CAT, then "
            "quit and reopen the app")


class Segmenter:
    """Splits a stream of audio blocks into utterances by comparing each block with the recent background noise.

    It is deliberately easy to trigger, because a quiet voice must not be missed. The recogniser's own speech detector
    throws away anything that turns out not to be a voice.
    """

    def __init__(self, silence: float = 0.7, longest: float = 20) -> None:
        self.silence_blocks, self.max_blocks = int(silence * RATE / BLOCK), int(longest * RATE / BLOCK)
        self.levels: deque[float] = deque(maxlen=int(4 * RATE / BLOCK))
        self.blocks, self.before, self.quiet, self.loud = [], [], 0, 0
        self.patience = 1.0  # raised while the words so far are clearly not a whole sentence

    def feed(self, block: np.ndarray, boost: float = 1.0) -> np.ndarray | None:
        level = float(np.sqrt(np.mean(block**2)))
        self.levels.append(level)
        if len(self.levels) < 10:
            self.before = [*self.before, block]
            return None  # a third of a second to learn how noisy the room is
        # The quieter moments of the last seconds are the room itself, even while someone is talking.
        noise = float(np.percentile(self.levels, 15))
        speech = level > max(0.003, noise * 1.8) * boost
        if not self.blocks:
            self.before = [*self.before[-10:], block]
            self.loud = self.loud + 1 if speech else 0
            if self.loud >= 3:
                self.blocks, self.before, self.quiet = self.before, [], 0
            return None
        self.blocks.append(block)
        self.quiet = 0 if speech else self.quiet + 1
        # A longer sentence has longer pauses for thought, so wait more before deciding Chief has finished.
        enough = self.silence_blocks * (1.6 if len(self.blocks) * BLOCK / RATE > 2.5 else 1) * self.patience
        if self.quiet < enough and len(self.blocks) < self.max_blocks:
            return None
        audio = np.concatenate(self.blocks)
        self.blocks, self.loud, self.patience = [], 0, 1.0
        return audio if len(audio) > RATE * 0.5 else None


    def finish(self) -> np.ndarray:
        audio = np.concatenate(self.blocks)
        self.blocks, self.before, self.quiet, self.loud, self.patience = [], [], 0, 0, 1.0
        return audio

    def begin(self, blocks: list[np.ndarray]) -> None:
        """Start an utterance that was noticed in another way."""
        self.blocks, self.before, self.quiet, self.loud = list(blocks), [], 0, 0


class Echo:
    """Tells Chief's voice from our own coming back through the microphone, by how loud our own should be at that moment."""

    def __init__(self) -> None:
        self.ratios: deque[float] = deque(maxlen=250)
        self.over: deque[bool] = deque(maxlen=14)

    def someone_else(self, level: float, expected: float, room: float) -> bool:
        if expected > 0.02:
            self.ratios.append(level / expected)
        if len(self.ratios) < 15:
            return False  # half a second to learn how loud we are in this room
        own = expected * float(np.percentile(self.ratios, 88)) * 1.1
        self.over.append(level > max(0.008, room * 2.5, own + room))
        if sum(self.over) < 6:
            return False
        self.over.clear()
        return True


_ALONG = re.compile(r"^\W*(?:ok(?:ay)?|h+m+|mm+|uh ?huh|ah+|oh+|right|yeah|i see)\W*$", re.IGNORECASE)


def power():
    from app.core import power as module  # imported late: it depends on this module
    return module


class VoiceEngine:
    def __init__(self) -> None:
        self.recognizer, self.speaker = Recognizer(), Speaker()
        self.mode = "off"  # off | wake | conversation | asleep (hears only the wake-up call)
        self.muted = False
        self.conversation_id: str | None = None
        self._task: asyncio.Task | None = None
        self._reply: asyncio.Task | None = None
        self._open_until = 0.0
        self._jobs: set[asyncio.Task] = set()
        self._next: str | None = None  # said during a long job, answered after it
        self._asked = 0.0
        self._stops = 0  # goes up on every stop, so a microphone still starting knows it is no longer wanted

    def status(self) -> dict:
        return {"mode": self.mode, "muted": self.muted, "microphone_active": self.mode != "off" and not self.muted,
                "speaking": self.speaker.speaking}

    async def start(self, mode: str, conversation_id: str | None = None) -> None:
        await self.stop()
        wanted = self._stops
        loading = [asyncio.to_thread(self.recognizer.load)]
        if neural.ready("en"):
            loading.append(asyncio.to_thread(neural.load, "en"))  # so the first reply is not delayed
        else:
            neural.fetch("en")
        if not self.recognizer.downloaded():
            bus.publish("notice", text="Downloading the speech model once (about 480 MB). I'll start listening when it's ready.")
        await asyncio.gather(*loading)
        if wanted != self._stops:
            return
        self.mode, self.muted, self.conversation_id = mode, False, conversation_id or self.conversation_id
        self._task = asyncio.create_task(self._listen())
        audit.record("microphone.on", mode=mode)
        bus.publish("voice", state="listening", **self.status())

    async def stop(self) -> None:
        self._stops += 1
        was_on, self.mode = self.mode != "off", "off"
        self.interrupt()
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        if was_on:
            audit.record("microphone.off")
            bus.publish("voice", state="off", **self.status())

    def interrupt(self) -> None:
        self.speaker.stop()
        self._next = None
        if self._reply and not self._reply.done():
            self._reply.cancel()

    async def _listen(self) -> None:
        import sounddevice as sd

        from app.core import instant  # imported late: it reaches most of the app
        loop, blocks = asyncio.get_running_loop(), asyncio.Queue(maxsize=400)

        def push(data):
            if not blocks.full():
                blocks.put_nowait(data)

        def callback(data, _frames, _time, _status):
            loop.call_soon_threadsafe(push, (time.monotonic(), data[:, 0].copy()))

        segmenter, stream, last_level, silent = Segmenter(), None, 0.0, 0
        echo, recent, holding = Echo(), deque(maxlen=14), False
        guess: asyncio.Task | None = None  # what was said so far, worked out during a pause
        try:
            while True:
                if self.muted:
                    if stream:  # mute releases the device, so the OS indicator goes off too
                        stream.close()
                        stream = None
                    await asyncio.sleep(0.1)
                    continue
                if stream is None:
                    stream = sd.InputStream(samplerate=RATE, blocksize=BLOCK, channels=1, dtype="float32",
                                            device=get_pref("microphone"), callback=callback)
                    stream.start()
                try:
                    when, block = await asyncio.wait_for(blocks.get(), 4)
                except TimeoutError:
                    raise RuntimeError(NO_SOUND) from None
                # A real microphone always has a little noise; pure zeros mean the system is withholding the sound.
                silent = 0 if block.any() else silent + 1
                if silent * BLOCK / RATE > 4:
                    raise RuntimeError(NO_SOUND)
                if time.monotonic() - last_level > 0.08:
                    last_level = time.monotonic()
                    bus.publish("level", value=round(float(np.sqrt(np.mean(block**2))), 4))
                if self.speaker.speaking and not holding:
                    recent.append(block)
                    room = float(np.percentile(segmenter.levels, 15)) if segmenter.levels else 0.004
                    level = float(np.sqrt(np.mean(block**2)))
                    if not get_pref("barge_in", True) or not echo.someone_else(level, self.speaker.expected(when), room):
                        continue
                    self.speaker.hold()  # Chief is talking: go quiet, hear all of it, then finish what we were saying
                    holding = True
                    bus.publish("voice", state="listening", **self.status())
                    segmenter.begin([*recent])
                    recent.clear()
                    continue
                audio = segmenter.feed(block)
                if audio is None and segmenter.blocks:
                    if segmenter.quiet == 0:
                        guess, segmenter.patience = None, 1.0  # still talking
                    elif segmenter.quiet == 10 and len(segmenter.blocks) > 18:
                        guess = asyncio.create_task(asyncio.to_thread(self.recognizer.transcribe, np.concatenate(segmenter.blocks)))
                    if guess and guess.done() and instant.unfinished(guess.result()[0]):
                        segmenter.patience = 2.2
                    if not (guess and guess.done() and not holding and self.mode == "conversation" and instant.ready(guess.result()[0])):
                        continue
                    audio = segmenter.finish()
                elif audio is None and not holding:
                    continue
                text, language = await (guess or asyncio.to_thread(self.recognizer.transcribe, audio)) if audio is not None else ("", "en")
                guess = None
                stray = len(text.split()) < 2 and not STOP_WORDS.match(text)  # over our own voice, single words are mostly imagined
                if holding and (stray or self.speaker.said(text) or _ALONG.match(text)):
                    text = ""
                if text:
                    self.heard(text, language, during=holding)
                if holding:
                    holding = False
                    self.speaker.carry_on()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.mode = "off"
            audit.record("microphone.failed", reason=str(exc))
            bus.publish("voice", state="error", detail=f"Microphone error: {exc}", **self.status())
        finally:
            self.speaker.carry_on()
            if stream:
                stream.close()

    def heard(self, text: str, language: str, during: bool = False) -> None:
        """`during` means Chief spoke while we were talking: we finish our answer first, then deal with this."""
        if self.mode == "asleep":
            if wants_wake(text):
                self._later(power().wake_by_voice())
            return  # anything else said near a sleeping cat is dropped, unseen
        command = strip_wake(text)
        addressed = command is not None or self.mode == "conversation" or time.monotonic() < self._open_until
        if not addressed:
            return  # not for us: discard without logging or showing it
        command = text if command is None else command
        if STOP_WORDS.match(command):
            self.interrupt()
            return
        if command and not GO_SLEEP.match(command) and (self._long_job() or (during and self._reply and not self._reply.done())):
            first, self._next = self._next is None, command
            bus.publish("heard", text=command, language=language)
            if first and not during:
                self.speaker.say("One moment, Chief. I'll answer that as soon as I finish this.")
            return
        if not during or GO_SLEEP.match(command):
            self.interrupt()
        if GO_SLEEP.match(command):
            self._later(power().sleep(listen=True))
            return
        self._open_until = time.monotonic() + 25
        if not command:
            self.speaker.say("Yes, Chief. I'm here. What do you need?")
            return
        bus.publish("heard", text=command, language=language)
        self._asked = time.monotonic()
        self._reply = asyncio.create_task(self._respond(command, self._reply))

    def _long_job(self) -> bool:
        """Speaking again replaces a question still being answered, but must not throw away real work."""
        from app.agents import orchestrator
        from app.security.gateway import gateway
        if self._reply is None or self._reply.done():
            return False
        return gateway.waiting or gateway.working or self.conversation_id in orchestrator.planned or time.monotonic() - self._asked > 25

    def _later(self, job) -> None:
        task = asyncio.create_task(job)
        self._jobs.add(task)
        task.add_done_callback(self._jobs.discard)

    async def _respond(self, text: str, before: asyncio.Task | None = None) -> None:
        if before and not before.done():
            await asyncio.wait({before})  # it was cancelled, and needs a moment to finish
        await self._answer(text)
        while self._next:
            text, self._next = self._next, None
            await self._answer(text)

    async def _answer(self, text: str) -> None:
        from app.agents.orchestrator import active, chat
        from app.database.models import Conversation
        from app.database.session import db
        if not self.conversation_id:
            with db() as s:
                row = Conversation(title="Voice conversation")
                s.add(row)
            self.conversation_id = row.id
        buffer, mood = "", None

        def utter(sentence: str) -> None:
            nonlocal mood
            face, words = faces.split(sentence)
            mood = face or mood  # a feeling lasts until the next tag
            self.speaker.say(words, mood)

        def speak(chunk: str) -> None:
            nonlocal buffer
            buffer += chunk
            while match := SENTENCE.match(buffer):
                utter(match[1])
                buffer = buffer[match.end():]

        bus.publish("voice", state="thinking")
        if running := active.get(self.conversation_id):  # a typed message in the same chat comes first
            await asyncio.wait({running})
        try:
            reply = await chat(self.conversation_id, text, voice=True, on_text=speak)
            utter(buffer or ("" if SENTENCE.match(reply) else reply))
        except ValueError as exc:
            self.speaker.say(str(exc))
        self._open_until = time.monotonic() + 25


engine = VoiceEngine()


def microphones() -> list[dict]:
    import sounddevice as sd
    return [{"id": i, "name": d["name"]} for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0]


async def system_voices() -> list[dict]:
    if not IS_MAC:
        return VOICES
    proc = await asyncio.create_subprocess_exec("/usr/bin/say", "-v", "?", stdout=asyncio.subprocess.PIPE)
    out = (await proc.communicate())[0].decode()
    rows = [re.match(r"(.+?)\s+([a-z]{2}_[A-Z]{2})\s+#", line) for line in out.splitlines()]
    return VOICES + [{"name": m[1], "label": f"{m[1]} (basic)", "language": m[2]} for m in rows if m and m[2][:2] in {"en", "ta"}]
