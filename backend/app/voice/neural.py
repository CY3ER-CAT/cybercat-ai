"""Natural voices that run on this computer: Kokoro for English, a Piper voice for Tamil.

Models download once, in the background, and are checked against a fixed hash. Until then the system voice is used.
"""
import asyncio
import hashlib
import json
import logging
import re
import threading
import wave
from pathlib import Path

import httpx
import numpy as np

from app.core.config import data_dir
from app.core.events import bus

log = logging.getLogger(__name__)
KOKORO = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/main/ta/ta_IN/google/medium/"
FILES = {
    "en": {"kokoro-v1.0.onnx": (KOKORO + "kokoro-v1.0.onnx", "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"),
           "voices-v1.0.bin": (KOKORO + "voices-v1.0.bin", "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d")},
    "ta": {"ta_IN-google-medium.onnx": (PIPER + "ta_IN-google-medium.onnx", "1a2c7e0e2aa79dc5992dd4c09a49e780d6604faa71b9e2219d0ea863c760f523"),
           "ta_IN-google-medium.onnx.json": (PIPER + "ta_IN-google-medium.onnx.json", "f6eea46edf7d9b055b4630baa0f6b1ad86c09d858a981815780c61f906404846")},
}
VOICES = [
    {"name": "af_heart", "label": "Heart (natural, woman)", "language": "en_US"},
    {"name": "am_michael", "label": "Michael (natural, man)", "language": "en_US"},
    {"name": "bf_emma", "label": "Emma (natural, British woman)", "language": "en_GB"},
    {"name": "bm_george", "label": "George (natural, British man)", "language": "en_GB"},
    {"name": "hf_alpha", "label": "Alpha (natural, Indian accent, woman)", "language": "en_IN"},
    {"name": "hm_omega", "label": "Omega (natural, Indian accent, man)", "language": "en_IN"},
    *({"name": f"ta_{i}", "label": f"Tamil voice {i + 1} (natural)", "language": "ta_IN"} for i in range(6)),
]
NAMES = {v["name"] for v in VOICES}


class NeuralVoice:
    def __init__(self) -> None:
        self._engines: dict[str, object] = {}
        self._lock = threading.Lock()
        self._downloads: dict[str, asyncio.Task] = {}

    @staticmethod
    def folder() -> Path:
        path = data_dir() / "models" / "voices"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def ready(self, language: str) -> bool:
        return all((self.folder() / name).exists() for name in FILES[language])

    def fetch(self, language: str) -> None:
        """Start the download if it is needed and not already running."""
        task = self._downloads.get(language)
        if not self.ready(language) and (task is None or task.done()):
            self._downloads[language] = asyncio.create_task(self._fetch(language))

    async def _fetch(self, language: str) -> None:
        title = "Tamil" if language == "ta" else "English"
        bus.publish("notice", text=f"Downloading the natural {title} voice once. I'll use the basic voice until it's ready.")
        try:
            for name, (url, digest) in FILES[language].items():
                if not (self.folder() / name).exists():
                    await self._download(url, self.folder() / name, digest)
            await asyncio.to_thread(self.load, language)
            bus.publish("notice", text=f"My natural {title} voice is ready, Chief.")
        except (httpx.HTTPError, OSError, ValueError) as exc:
            log.warning("Voice download failed: %s", exc)
            bus.publish("notice", text=f"The {title} voice download stopped. I'll continue it next time I speak.")

    @staticmethod
    async def _download(url: str, target: Path, digest: str) -> None:
        part = target.with_name(target.name + ".part")
        for attempt in range(6):  # resume after dropped connections
            have = part.stat().st_size if part.exists() else 0
            try:
                async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
                    async with client.stream("GET", url, headers={"Range": f"bytes={have}-"} if have else {}) as response:
                        if response.status_code != 416:  # 416: we already have every byte
                            response.raise_for_status()
                            with part.open("ab" if response.status_code == 206 else "wb") as file:
                                async for chunk in response.aiter_bytes(1 << 18):
                                    file.write(chunk)
                break
            except httpx.HTTPError:
                if attempt == 5:
                    raise
                await asyncio.sleep(2)
        actual = await asyncio.to_thread(lambda: hashlib.sha256(part.read_bytes()).hexdigest())
        if actual != digest:
            part.unlink()
            raise ValueError(f"{target.name} did not match its expected hash")
        part.replace(target)

    def load(self, language: str):
        with self._lock:
            if language not in self._engines:
                import espeakng_loader
                from phonemizer.backend.espeak.wrapper import EspeakWrapper
                EspeakWrapper.set_library(espeakng_loader.get_library_path())
                EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
                if language == "en":
                    from kokoro_onnx import Kokoro
                    self._engines["en"] = Kokoro(*(str(self.folder() / n) for n in FILES["en"]))
                else:
                    import onnxruntime
                    from phonemizer.backend import EspeakBackend
                    model, config = (self.folder() / n for n in FILES["ta"])
                    self._engines["ta"] = (onnxruntime.InferenceSession(str(model), providers=["CPUExecutionProvider"]),
                                           json.loads(config.read_text(encoding="utf-8")),
                                           EspeakBackend("ta", with_stress=True, preserve_punctuation=True))
            return self._engines[language]

    def synthesize(self, text: str, voice: str, speed: float, path: Path) -> None:
        tamil = voice.startswith("ta_")
        engine = self.load("ta" if tamil else "en")
        with self._lock:
            if tamil:
                audio, rate = self._tamil(engine, text, int(voice[3:]), speed)
            else:
                audio, rate = engine.create(text, voice=voice, speed=speed, lang="en-gb" if voice[0] == "b" else "en-us")
        if not len(audio):
            raise RuntimeError("Nothing to say")
        audio = np.clip(audio / max(float(np.abs(audio).max()), 0.01) * 0.85, -1, 1)
        with wave.open(str(path), "wb") as file:
            file.setparams((1, 2, rate, 0, "NONE", ""))
            file.writeframes((audio * 32767).astype(np.int16).tobytes())

    @staticmethod
    def _tamil(engine, text: str, speaker: int, speed: float) -> tuple[np.ndarray, int]:
        session, config, espeak = engine
        ids, rate = config["phoneme_id_map"], config["audio"]["sample_rate"]
        spoken = re.sub(r"\bChief\b", "சீஃப்", text, flags=re.IGNORECASE)
        phonemes = re.sub(r"\([a-z-]+\)", "", espeak.phonemize([spoken])[0]).strip()  # drop language-switch marks
        sequence = ids["^"] + ids["_"] + [i for p in phonemes if p in ids for i in ids[p] + ids["_"]] + ids["$"]
        inputs = {"input": np.array([sequence], np.int64), "input_lengths": np.array([len(sequence)], np.int64),
                  "scales": np.array([0.5, 1 / speed, 0.333], np.float32)}
        if config["num_speakers"] > 1:
            inputs["sid"] = np.array([speaker], np.int64)
        return session.run(None, inputs)[0].squeeze(), rate


neural = NeuralVoice()
