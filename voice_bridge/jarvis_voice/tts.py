"""Speech output: offline Piper by default, ElevenLabs optionally.

Piper voice files are downloaded once into ``<home>/models/piper``. The
ElevenLabs path is used only when ``tts = "elevenlabs"`` and the
``ELEVENLABS_API_KEY`` environment variable is set; any failure falls back to
Piper so Jarvis never goes silent.
"""

from __future__ import annotations

import io
import json
import logging
import os
import threading
import time
import urllib.request
import wave
from pathlib import Path
from typing import Optional, Tuple

from .config import Settings

log = logging.getLogger(__name__)

PIPER_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"


def piper_url(voice: str, suffix: str) -> str:
    lang_region, name, quality = voice.split("-", 2)
    family = lang_region.split("_", 1)[0]
    return f"{PIPER_BASE}/{family}/{lang_region}/{name}/{quality}/{voice}{suffix}?download=true"


def download(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    with urllib.request.urlopen(url, timeout=60) as resp, open(part, "wb") as fh:
        while chunk := resp.read(1 << 16):
            fh.write(chunk)
    part.replace(target)


def ensure_piper_voice(models_dir: Path, voice: str) -> Tuple[Path, Path]:
    base = models_dir / "piper"
    onnx, cfg = base / f"{voice}.onnx", base / f"{voice}.onnx.json"
    for path, suffix in ((onnx, ".onnx"), (cfg, ".onnx.json")):
        if not (path.is_file() and path.stat().st_size > 0):
            log.info("Downloading Piper voice file %s", path.name)
            download(piper_url(voice, suffix), path)
    return onnx, cfg


class Speaker:
    """Turn text into sound and play it; ``stop()`` interrupts playback."""

    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self._piper = None
        self._lock = threading.Lock()
        self.speaking = threading.Event()
        # Shared with other instances (e.g. a "--say" test run) so the live
        # listener ignores the microphone while any Jarvis is talking.
        self.flag_file = settings.home_path / "logs" / "speaking.flag"

    # -- synthesis -------------------------------------------------------

    def _piper_voice(self):
        if self._piper is None:
            from piper import PiperVoice

            onnx, cfg = ensure_piper_voice(self.s.models_dir, self.s.piper_voice)
            self._piper = PiperVoice.load(str(onnx), config_path=str(cfg))
        return self._piper

    def synth_piper(self, text: str) -> Tuple[bytes, int]:
        from piper import SynthesisConfig

        voice = self._piper_voice()
        speed = self.s.voice_speed if self.s.voice_speed > 0 else 1.0
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            voice.synthesize_wav(text, wav, syn_config=SynthesisConfig(length_scale=1 / speed))
        buf.seek(0)
        with wave.open(buf, "rb") as wav:
            return wav.readframes(wav.getnframes()), wav.getframerate()

    def synth_elevenlabs(self, text: str) -> Optional[Tuple[bytes, int]]:
        key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
        if not key or not self.s.elevenlabs_voice_id:
            return None
        rate = 22050
        req = urllib.request.Request(
            f"https://api.elevenlabs.io/v1/text-to-speech/{self.s.elevenlabs_voice_id}"
            f"?output_format=pcm_{rate}",
            data=json.dumps({"text": text, "model_id": self.s.elevenlabs_model}).encode(),
            headers={"xi-api-key": key, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read(), rate

    def synth(self, text: str) -> Tuple[bytes, int]:
        if self.s.tts == "elevenlabs":
            try:
                out = self.synth_elevenlabs(text)
                if out:
                    return out
            except Exception:
                log.exception("ElevenLabs failed, using Piper")
        return self.synth_piper(text)

    # -- playback --------------------------------------------------------

    def say(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        log.info("Jarvis: %s", text)
        try:
            pcm, rate = self.synth(text)
        except Exception:
            log.exception("Speech synthesis failed")
            return
        import numpy as np
        import sounddevice as sd

        audio = np.frombuffer(pcm, dtype=np.int16)
        with self._lock:
            self.speaking.set()
            self._flag(True, len(audio) / rate)
            try:
                sd.play(audio, rate)
                sd.wait()
            finally:
                self.speaking.clear()
                self._flag(False)

    def _flag(self, on: bool, seconds: float = 0.0) -> None:
        try:
            if on:
                self.flag_file.parent.mkdir(parents=True, exist_ok=True)
                # Content = time until which the speech lasts (+1 s of echo).
                self.flag_file.write_text(str(time.time() + seconds + 1.0))
            else:
                self.flag_file.unlink(missing_ok=True)
        except OSError:
            pass

    def other_speaking(self) -> bool:
        """True while another instance is speaking (flag file still valid)."""
        if self.speaking.is_set():
            return False
        try:
            until = float(self.flag_file.read_text() or 0)
        except (OSError, ValueError):
            return False
        return time.time() < until

    def stop(self) -> None:
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass
