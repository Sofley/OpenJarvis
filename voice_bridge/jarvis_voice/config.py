"""Settings for the Jarvis voice bridge.

Defaults live here; ``<home>/config.json`` (written by install.ps1, editable
by hand) overrides any of them. ``<home>`` is ``JARVIS_VOICE_HOME`` or the
folder above this package (``D:\\OpenJarvis\\voice`` after install).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Dict, List


def voice_home() -> Path:
    env = os.environ.get("JARVIS_VOICE_HOME", "").strip()
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent


@dataclass
class Settings:
    # Wake word: any of these words in what Vosk heard starts a command.
    # Vosk's small Russian model hears "Джарвис" in a few spellings.
    wake_words: List[str] = field(
        default_factory=lambda: [
            "джарвис", "джарвиз", "жарвис", "джервис", "джарвес", "дарвис", "джаврис",
        ]
    )
    # The wake word counts only among the first N words of a phrase
    # (2 = «Джарвис, ...» or «Эй, Джарвис, ...»), not mid-sentence.
    wake_max_position: int = 2
    # After a reply, a command without the wake word is accepted for this long.
    followup_seconds: float = 8.0
    # After the bare wake word, how long to wait for the command itself.
    command_timeout_seconds: float = 7.0
    # How long to wait for "да"/"нет" before a risky action is cancelled.
    confirm_timeout_seconds: float = 7.0

    vosk_model: str = "vosk-model-small-ru-0.22"
    sample_rate: int = 16000
    input_device: str = ""  # empty = system default microphone

    # Speech output.
    tts: str = "piper"  # "piper" or "elevenlabs" (needs ELEVENLABS_API_KEY)
    piper_voice: str = "ru_RU-dmitri-medium"
    voice_speed: float = 1.0
    elevenlabs_voice_id: str = ""  # a voice from the user's ElevenLabs library
    elevenlabs_model: str = "eleven_multilingual_v2"

    # OpenJarvis (or any OpenAI-compatible) chat endpoint for free questions.
    api_url: str = "http://127.0.0.1:8000/v1/chat/completions"
    api_model: str = "qwen3.5:2b"
    api_timeout_seconds: float = 180.0
    history_turns: int = 4
    persona: str = (
        "Ты — Джарвис, вежливый и остроумный цифровой дворецкий. "
        "Обращайся к пользователю «сэр». Отвечай только по-русски, "
        "коротко — одно-три предложения, без списков, markdown и эмодзи: "
        "твой ответ произносится вслух. Ты не можешь сам выполнять команды "
        "на компьютере; если просят что-то сделать, предложи сказать "
        "простую команду, например «Джарвис, открой браузер»."
    )

    # Whitelisted programs and sites. Values are run with os.startfile, never
    # through a shell. Edit config.json to add your own.
    apps: Dict[str, str] = field(
        default_factory=lambda: {
            "блокнот": "notepad.exe",
            "калькулятор": "calc.exe",
            "проводник": "explorer.exe",
            "паинт": "mspaint.exe",
            "пейнт": "mspaint.exe",
            "диспетчер задач": "taskmgr.exe",
            "параметры": "ms-settings:",
            "настройки": "ms-settings:",
            "браузер": "https://www.google.com",
            "экранная клавиатура": "osk.exe",
            "телеграм": "tg://",
        }
    )
    sites: Dict[str, str] = field(
        default_factory=lambda: {
            "ютуб": "https://www.youtube.com",
            "youtube": "https://www.youtube.com",
            "гугл": "https://www.google.com",
            "яндекс": "https://ya.ru",
            "почта": "https://mail.google.com",
            "почту": "https://mail.google.com",
            "погода": "https://yandex.ru/pogoda",
            "погоду": "https://yandex.ru/pogoda",
            "карты": "https://yandex.ru/maps",
            "переводчик": "https://translate.google.com",
            "вконтакте": "https://vk.com",
            "википедия": "https://ru.wikipedia.org",
            "википедию": "https://ru.wikipedia.org",
        }
    )
    search_url: str = "https://www.google.com/search?q={query}"

    log_level: str = "INFO"

    # Paths (derived, not usually set in config.json).
    home: str = ""

    @property
    def home_path(self) -> Path:
        return Path(self.home) if self.home else voice_home()

    @property
    def models_dir(self) -> Path:
        return self.home_path / "models"

    @property
    def logs_dir(self) -> Path:
        return self.home_path / "logs"


def load_settings(path: Path | None = None) -> Settings:
    settings = Settings()
    cfg = path or (voice_home() / "config.json")
    if cfg.is_file():
        data = json.loads(cfg.read_text(encoding="utf-8-sig"))
        known = {f.name for f in fields(Settings)}
        for key, value in data.items():
            if key not in known:
                continue
            current = getattr(settings, key)
            if isinstance(current, dict) and isinstance(value, dict):
                merged = dict(current)
                merged.update({str(k).lower(): v for k, v in value.items()})
                value = merged
            setattr(settings, key, value)
    return settings
