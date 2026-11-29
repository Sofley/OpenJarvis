"""The conversation logic, independent of microphone and speakers.

``Assistant.hear(text)`` is called with every phrase Vosk recognises. It
decides whether the phrase is for Jarvis (wake word or follow-up window),
runs whitelisted commands, asks for a spoken "да" before risky ones, and
sends everything else to the AI in a background thread.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

from .actions import Actions, cancel_shutdown
from .commands import Intent, normalize, parse, parse_confirmation, split_wake
from .config import Settings

log = logging.getLogger(__name__)

WAIT_PHRASES = ("Минуту, сэр.", "Секунду, сэр, уточняю.", "Сейчас узнаю, сэр.")


@dataclass
class _Pending:
    intent: Intent
    deadline: float


class Assistant:
    def __init__(
        self,
        settings: Settings,
        *,
        say: Callable[[str], None],
        stop_speaking: Callable[[], None],
        ask: Callable[[str], str],
        actions: Optional[Actions] = None,
        clock: Callable[[], float] = time.monotonic,
        background: bool = True,
    ) -> None:
        self.s = settings
        self._say = say
        self._stop_speaking = stop_speaking
        self._ask = ask
        self.actions = actions or Actions(settings)
        self.clock = clock
        self.background = background
        self.speaking = False
        self.listen_until = 0.0  # follow-up / command window end
        self.pending: Optional[_Pending] = None
        self._speech: "queue.Queue[tuple[str, bool]]" = queue.Queue()
        self._thinking = threading.Event()
        self._wait_idx = 0
        if background:
            threading.Thread(target=self._speech_loop, daemon=True, name="speech").start()

    # -- speech ----------------------------------------------------------

    def speak(self, text: str, *, followup: bool = True) -> None:
        if not text:
            return
        if self.background:
            self._speech.put((text, followup))
        else:
            self._speak_now(text, followup)

    def _speak_now(self, text: str, followup: bool) -> None:
        self.speaking = True
        try:
            self._say(text)
        finally:
            self.speaking = False
            if followup:
                self.listen_until = self.clock() + self.s.followup_seconds

    def _speech_loop(self) -> None:
        while True:
            text, followup = self._speech.get()
            try:
                self._speak_now(text, followup)
            except Exception:
                log.exception("Speaking failed")

    # -- input -----------------------------------------------------------

    def tick(self) -> None:
        """Expire a confirmation nobody answered."""
        if self.pending and self.clock() > self.pending.deadline:
            log.info("Confirmation timed out: %s", self.pending.intent.kind)
            self.pending = None
            self.speak("Отменяю, сэр.", followup=False)

    def hear(self, text: str) -> None:
        text = normalize(text)
        if not text:
            return
        log.info("Heard: %s", text)
        self.tick()

        found, rest = split_wake(text, self.s.wake_words, self.s.wake_max_position)

        if self.speaking:
            # Only "Джарвис, стоп" interrupts; anything else is probably our
            # own voice coming back through the microphone.
            if found and (not rest or parse(rest, {}, {}) == Intent("stop")):
                self._stop_speaking()
            return

        if self.pending:
            answer = parse_confirmation(rest if found else text)
            if answer is True:
                intent, self.pending = self.pending.intent, None
                self.speak(self.actions.run(intent), followup=False)
            elif answer is False:
                self.pending = None
                self.speak("Хорошо, отменяю, сэр.")
            return

        if not found:
            if self.clock() <= self.listen_until:
                rest = text  # follow-up without the wake word
            else:
                return
        if not rest:
            # "+3": the window starts while "Да, сэр?" is still being spoken.
            self.speak("Да, сэр?", followup=False)
            self.listen_until = self.clock() + self.s.command_timeout_seconds + 3
            return
        self.listen_until = 0.0
        self.command(rest)

    def command(self, text: str) -> None:
        intent = parse(text, self.s.apps, self.s.sites)
        if intent is None:
            self._think(text)
            return
        if intent.kind == "stop":
            self._stop_speaking()
            if "отмен" in text:
                cancel_shutdown()
            return
        if intent.confirm:
            self.pending = _Pending(intent, self.clock() + self.s.confirm_timeout_seconds + 4)
            self.speak(f"{intent.say} Скажите «да» или «нет».", followup=False)
            return
        reply = self.actions.run(intent)
        self.speak(reply)

    def _think(self, question: str) -> None:
        if self._thinking.is_set():
            self.speak("Я ещё думаю над прошлым вопросом, сэр.", followup=False)
            return
        self._thinking.set()
        self.speak(WAIT_PHRASES[self._wait_idx % len(WAIT_PHRASES)], followup=False)
        self._wait_idx += 1

        def work() -> None:
            try:
                self.speak(self._ask(question))
            except Exception:
                log.exception("AI request failed")
                self.speak("Простите, сэр, что-то пошло не так.")
            finally:
                self._thinking.clear()

        if self.background:
            threading.Thread(target=work, daemon=True, name="brain").start()
        else:
            work()
