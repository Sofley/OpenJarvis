"""Tests for the voice bridge logic (no microphone, speakers or Windows)."""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_voice import commands as C  # noqa: E402
from jarvis_voice.actions import Actions, say_date, say_time  # noqa: E402
from jarvis_voice.assistant import Assistant  # noqa: E402
from jarvis_voice.config import Settings, load_settings  # noqa: E402
from jarvis_voice.llm import clean_for_speech  # noqa: E402
from jarvis_voice.tts import piper_url  # noqa: E402

S = Settings()


def p(text):
    return C.parse(text, S.apps, S.sites)


@pytest.mark.parametrize(
    "text,kind,arg",
    [
        ("который час", "time", ""),
        ("сколько времени", "time", ""),
        ("какое сегодня число", "date", ""),
        ("открой блокнот", "open_app", "блокнот"),
        ("запусти калькулятор пожалуйста", "open_app", "калькулятор"),
        ("открой ютуб", "open_site", "ютуб"),
        ("открой сайт википедия", "open_site", "википедия"),
        ("найди рецепт борща", "search", "рецепт борща"),
        ("сделай громче", "volume_up", ""),
        ("громче", "volume_up", ""),
        ("убавь звук", "volume_down", ""),
        ("выключи звук", "volume_mute", ""),
        ("сверни окно", "minimize", ""),
        ("сверни все окна", "show_desktop", ""),
        ("закрой окно", "close_window", ""),
        ("заблокируй компьютер", "lock", ""),
        ("стоп", "stop", ""),
    ],
)
def test_parse(text, kind, arg):
    intent = p(text)
    assert intent is not None and intent.kind == kind and intent.arg == arg


@pytest.mark.parametrize(
    "text,kind",
    [("выключи компьютер", "shutdown"), ("перезагрузи компьютер", "restart"),
     ("переведи компьютер в спящий режим", "sleep")],
)
def test_power_needs_confirmation(text, kind):
    intent = p(text)
    assert intent.kind == kind and intent.confirm


def test_unknown_goes_to_ai():
    assert p("расскажи анекдот про программистов") is None
    assert p("какая столица франции") is None


def test_unknown_program_is_refused_not_run():
    intent = p("открой фотошоп")
    assert intent.kind == "say" and "не знаю" in intent.say


def test_wake_word():
    assert C.split_wake("джарвис который час", S.wake_words) == (True, "который час")
    assert C.split_wake("привет джарвиз", S.wake_words) == (True, "")
    assert C.split_wake("Джарвис, открой блокнот!", S.wake_words) == (True, "открой блокнот")
    assert C.split_wake("который час", S.wake_words) == (False, "")
    assert C.split_wake("эй джарвис громче", S.wake_words) == (True, "громче")


def test_wake_word_mid_sentence_is_ignored():
    text = "записала слова слова слова джарвис журнале пока не все"
    assert C.split_wake(text, S.wake_words) == (False, "")
    a, said, asked, _, _ = make()
    a.hear(text)
    assert said == [] and asked == []


@pytest.mark.parametrize("text,ans", [("да", True), ("да давай", True), ("нет", False),
                                      ("не надо", False), ("что", None)])
def test_confirmation(text, ans):
    assert C.parse_confirmation(text) is ans


def test_russian_time_and_date():
    assert say_time(dt.datetime(2026, 1, 1, 21, 5)) == "Сейчас 21 час 5 минут, сэр."
    assert say_time(dt.datetime(2026, 1, 1, 3, 0)) == "Сейчас ровно 3 часа, сэр."
    assert say_time(dt.datetime(2026, 1, 1, 11, 12)) == "Сейчас 11 часов 12 минут, сэр."
    assert say_date(dt.datetime(2026, 11, 29)) == "Сегодня воскресенье, 29 ноября, сэр."


def test_clean_for_speech():
    assert clean_for_speech("<think>hmm</think>**Да**, сэр. https://x.y") == "Да , сэр. ссылка"
    assert clean_for_speech("<think>unfinished") == ""


def test_piper_url():
    assert piper_url("ru_RU-dmitri-medium", ".onnx").endswith(
        "/ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx?download=true")


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def make(ask=lambda q: "Ответ, сэр."):
    said, asked, stopped = [], [], []
    clock = Clock()

    def _ask(q):
        asked.append(q)
        return ask(q)

    a = Assistant(S, say=said.append, stop_speaking=lambda: stopped.append(1),
                  ask=_ask, actions=Actions(S, dry_run=True), clock=clock,
                  background=False)
    return a, said, asked, stopped, clock


def test_ignores_speech_without_wake_word():
    a, said, asked, _, _ = make()
    a.hear("открой блокнот")
    assert said == [] and a.actions.done == []


def test_simple_command_runs_without_ai():
    a, said, asked, _, _ = make()
    a.hear("джарвис открой блокнот")
    assert a.actions.done == ["start notepad.exe"]
    assert said == ["Открываю блокнот, сэр."] and asked == []


def test_bare_wake_word_then_command():
    a, said, _, _, clock = make()
    a.hear("джарвис")
    assert said == ["Да, сэр?"]
    clock.t += 3
    a.hear("открой ютуб")
    assert a.actions.done == ["browse https://www.youtube.com"]


def test_followup_window_then_expires():
    a, said, _, _, clock = make()
    a.hear("джарвис который час")
    clock.t += 2
    a.hear("громче")  # follow-up, no wake word
    assert a.actions.done == ["keys [175, 175, 175, 175, 175]"]
    clock.t += 60
    a.hear("тише")
    assert len(a.actions.done) == 1


def test_question_goes_to_ai_with_wait_phrase():
    a, said, asked, _, _ = make()
    a.hear("джарвис расскажи анекдот")
    assert asked == ["расскажи анекдот"]
    assert said == ["Минуту, сэр.", "Ответ, сэр."]


def test_shutdown_needs_yes():
    a, said, _, _, clock = make()
    a.hear("джарвис выключи компьютер")
    assert a.actions.done == [] and "да" in said[-1]
    clock.t += 2
    a.hear("да")
    assert a.actions.done == ["shutdown /s /t 10"]


def test_shutdown_cancelled_by_no_or_timeout():
    a, said, _, _, clock = make()
    a.hear("джарвис перезагрузи компьютер")
    a.hear("нет")
    assert a.actions.done == [] and a.pending is None
    a.hear("джарвис перезагрузи компьютер")
    clock.t += 60
    a.hear("да")  # too late
    assert a.actions.done == []


def test_stop_while_speaking_only_with_wake_word():
    a, said, _, stopped, _ = make()
    a.speaking = True
    a.hear("стоп")  # might be our own voice
    assert stopped == []
    a.hear("джарвис стоп")
    assert stopped == [1]


def test_config_json_merges_dicts(tmp_path):
    cfg = tmp_path / "config.json"
    cfg.write_text('{"apps": {"Steam": "steam://open/main"}, "voice_speed": 1.2}',
                   encoding="utf-8")
    s = load_settings(cfg)
    assert s.apps["steam"] == "steam://open/main" and "блокнот" in s.apps
    assert s.voice_speed == 1.2


def test_speaking_flag_is_seen_by_other_instances(tmp_path):
    from jarvis_voice.tts import Speaker

    s = Settings(home=str(tmp_path))
    me, other = Speaker(s), Speaker(s)
    assert other.other_speaking() is False
    me._flag(True, 5.0)
    assert other.other_speaking() is True
    me._flag(False)
    assert other.other_speaking() is False
