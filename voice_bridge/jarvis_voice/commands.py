"""Understanding what was said — pure text logic, no Windows calls.

Vosk returns lower-case words without punctuation. Everything here maps that
text to an :class:`Intent`; :mod:`jarvis_voice.actions` carries intents out.
Only intents listed here can touch the computer: there is no path from the
language model to a shell.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

_PUNCT = re.compile(r"[^\w\s-]", re.UNICODE)


def normalize(text: str) -> str:
    text = (text or "").lower().replace("ё", "е")
    text = _PUNCT.sub(" ", text)
    return " ".join(text.split())


def split_wake(
    text: str, wake_words: Iterable[str], max_position: int = 2
) -> Tuple[bool, str]:
    """Find the wake word near the start; return ``(found, words after it)``.

    Only the first *max_position* words count (so «эй, Джарвис» and «привет,
    Джарвис» work), which stops «...слова Джарвис журнале...» in the middle
    of an ordinary sentence from waking Jarvis.
    """
    words = normalize(text).split()
    wakes = {normalize(w) for w in wake_words}
    for i, word in enumerate(words[: max(1, max_position)]):
        if word in wakes or word.startswith("джарв") or word.startswith("жарвис"):
            return True, " ".join(words[i + 1 :])
    return False, ""


@dataclass(frozen=True)
class Intent:
    kind: str
    arg: str = ""
    # Risky actions wait for a spoken "да" first.
    confirm: bool = False
    # What to say before or instead of acting.
    say: str = ""


YES = ("да", "давай", "подтверждаю", "конечно", "выполняй", "делай", "ага", "угу")
NO = ("нет", "отмена", "отмени", "не надо", "не нужно", "стоп")


def parse_confirmation(text: str) -> Optional[bool]:
    t = normalize(text)
    if not t:
        return None
    words = t.split()
    if any(phrase in t for phrase in ("не надо", "не нужно")) or (
        words and words[0] in ("нет", "отмена", "отмени", "стоп")
    ):
        return False
    if any(w in YES for w in words):
        return True
    return None


def _has(t: str, *phrases: str) -> bool:
    return any(p in t for p in phrases)


_OPEN_VERBS = ("открой", "запусти", "включи", "покажи", "открыть", "запустить", "зайди на")
_SEARCH_VERBS = ("найди", "поищи", "загугли", "найти")


def _strip_verb(t: str, verbs: Iterable[str]) -> Optional[str]:
    for verb in verbs:
        if t == verb:
            return ""
        if t.startswith(verb + " "):
            return t[len(verb) + 1 :].strip()
    return None


def _lookup(target: str, table: Dict[str, str]) -> Optional[str]:
    target = target.removeprefix("сайт ").removeprefix("программу ").strip()
    if not target:
        return None
    if target in table:
        return target
    # Longest key contained in the phrase ("открой мне ютуб пожалуйста").
    for key in sorted(table, key=len, reverse=True):
        if re.search(rf"(^|\s){re.escape(key)}(\s|$)", target):
            return key
    return None


def parse(text: str, apps: Dict[str, str], sites: Dict[str, str]) -> Optional[Intent]:
    """Return the intent for *text*, or None to hand it to the AI."""
    t = normalize(text)
    if not t:
        return None
    words = t.split()

    if t in ("стоп", "хватит", "замолчи", "тихо", "помолчи", "отмена") or (
        len(words) <= 3 and _has(t, "замолчи", "хватит говорить")
    ):
        return Intent("stop")
    if len(words) <= 3 and _has(t, "спасибо", "благодарю"):
        return Intent("say", say="Всегда к вашим услугам, сэр.")
    if t in ("привет", "ты тут", "ты здесь", "ты слышишь", "") or _has(
        t, "ты меня слышишь"
    ):
        return Intent("say", say="К вашим услугам, сэр.")

    # Power. Checked before "выключи звук" can match the open verbs.
    if _has(t, "звук", "громкост"):
        if _has(t, "выключи", "отключи", "убери звук", "без звука", "заглуши"):
            return Intent("volume_mute")
        if _has(t, "включи звук", "верни звук"):
            return Intent("volume_mute")
        if _has(t, "тише", "убав", "уменьш", "пониз", "меньше"):
            return Intent("volume_down")
        if _has(t, "громче", "прибав", "увелич", "повыс", "больше"):
            return Intent("volume_up")
    if len(words) <= 3 and words[-1] in ("громче", "погромче"):
        return Intent("volume_up")
    if len(words) <= 3 and words[-1] in ("тише", "потише"):
        return Intent("volume_down")

    if _has(t, "компьютер", "компьютера", "систему", "пк"):
        if _has(t, "перезагру"):
            return Intent("restart", confirm=True, say="Перезагрузить компьютер, сэр?")
        if _has(t, "выключи", "выключить", "заверши работу", "отключи"):
            return Intent("shutdown", confirm=True, say="Выключить компьютер, сэр?")
        if _has(t, "заблокируй", "заблокировать", "блокир"):
            return Intent("lock")
        if _has(t, "спящ", "усыпи", "сон"):
            return Intent("sleep", confirm=True, say="Перевести компьютер в сон, сэр?")
    if t in ("перезагрузка", "перезагрузись"):
        return Intent("restart", confirm=True, say="Перезагрузить компьютер, сэр?")
    if t in ("выключение", "выключись", "выключайся"):
        return Intent("shutdown", confirm=True, say="Выключить компьютер, сэр?")
    if t in ("блокировка", "заблокируй", "заблокируй экран"):
        return Intent("lock")

    # Windows.
    if _has(t, "сверни все", "покажи рабочий стол", "рабочий стол"):
        return Intent("show_desktop")
    if _has(t, "сверни"):
        return Intent("minimize")
    if _has(t, "разверни"):
        return Intent("maximize")
    if _has(t, "закрой окно", "закрой это", "закрой программу") or t == "закрой":
        return Intent("close_window")
    if _has(t, "переключи окно", "следующее окно", "другое окно"):
        return Intent("switch_window")

    # Time and date.
    if _has(t, "который час", "сколько времени", "сколько сейчас времени") or t in (
        "время",
        "какое время",
    ):
        return Intent("time")
    if _has(t, "какое сегодня число", "какой сегодня день", "какое число", "какая дата",
            "какой день недели") or t == "дата":
        return Intent("date")

    # Search the web.
    rest = _strip_verb(t, _SEARCH_VERBS)
    if rest is not None:
        rest = rest.removeprefix("в интернете ").removeprefix("в гугле ").strip()
        if rest:
            return Intent("search", rest)

    # Open a whitelisted program or site.
    rest = _strip_verb(t, _OPEN_VERBS)
    if rest is not None:
        key = _lookup(rest, apps)
        if key:
            return Intent("open_app", key)
        key = _lookup(rest, sites)
        if key:
            return Intent("open_site", key)
        if rest:
            return Intent(
                "say",
                say=f"Я не знаю, как открыть «{rest}», сэр. "
                "Добавьте это в список программ в настройках.",
            )
    return None


def known_targets(apps: Dict[str, str], sites: Dict[str, str]) -> List[str]:
    return sorted(set(apps) | set(sites))
