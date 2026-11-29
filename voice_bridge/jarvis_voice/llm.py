"""Ask the OpenJarvis API (OpenAI-compatible chat completions).

The answer is only ever spoken — it is never executed.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from collections import deque
from typing import Deque, Dict, List

from .config import Settings

log = logging.getLogger(__name__)

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_MD = re.compile(r"[*_#`>|]+")


def clean_for_speech(text: str) -> str:
    text = _THINK.sub("", text or "")
    text = re.sub(r"<think>.*", "", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"https?://\S+", "ссылка", text)
    text = _MD.sub(" ", text)
    text = re.sub(r"^\s*[-•\d]+[.)]?\s+", "", text, flags=re.MULTILINE)
    return " ".join(text.split())


class Brain:
    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self.history: Deque[Dict[str, str]] = deque(maxlen=max(0, settings.history_turns) * 2)

    def messages(self, question: str) -> List[Dict[str, str]]:
        return [
            {"role": "system", "content": self.s.persona},
            *self.history,
            {"role": "user", "content": question},
        ]

    def ask(self, question: str) -> str:
        body = {
            "model": self.s.api_model,
            "messages": self.messages(question),
            "stream": False,
            "temperature": 0.6,
            "max_tokens": 300,
        }
        req = urllib.request.Request(
            self.s.api_url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.s.api_timeout_seconds) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            log.warning("OpenJarvis API unavailable: %s", exc)
            return "Сэр, мой разум сейчас недоступен. Проверьте, что OpenJarvis запущен."
        except ValueError:
            log.exception("Bad API response")
            return "Сэр, я получил непонятный ответ."
        try:
            answer = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            log.warning("Unexpected API response: %s", str(data)[:500])
            return "Сэр, я получил непонятный ответ."
        answer = clean_for_speech(answer) or "Затрудняюсь ответить, сэр."
        self.history.append({"role": "user", "content": question})
        self.history.append({"role": "assistant", "content": answer})
        return answer
