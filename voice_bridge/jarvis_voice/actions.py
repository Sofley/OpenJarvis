"""Carry out whitelisted intents on Windows.

Programs and sites come only from the whitelists in the settings and are
started with ``os.startfile`` (no shell). Keys are sent with ``keybd_event``,
windows are handled with user32 — nothing here runs text from the AI.
"""

from __future__ import annotations

import datetime as _dt
import logging
import os
import subprocess
import sys
import urllib.parse
import webbrowser
from typing import Callable, Dict

from .commands import Intent
from .config import Settings

log = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_LWIN = 0x5B
VK_MENU = 0x12  # Alt
VK_TAB = 0x09
VK_D = 0x44
KEYEVENTF_KEYUP = 0x0002
SW_MINIMIZE = 6
SW_MAXIMIZE = 3
WM_CLOSE = 0x0010

_MONTHS = (
    "января", "февраля", "марта", "апреля", "мая", "июня", "июля",
    "августа", "сентября", "октября", "ноября", "декабря",
)
_WEEKDAYS = (
    "понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье",
)


def _plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def say_time(now: _dt.datetime) -> str:
    h, m = now.hour, now.minute
    hours = f"{h} {_plural(h, 'час', 'часа', 'часов')}"
    if m == 0:
        return f"Сейчас ровно {hours}, сэр."
    return f"Сейчас {hours} {m} {_plural(m, 'минута', 'минуты', 'минут')}, сэр."


def say_date(now: _dt.datetime) -> str:
    return (
        f"Сегодня {_WEEKDAYS[now.weekday()]}, {now.day} {_MONTHS[now.month - 1]}, сэр."
    )


class Actions:
    """Run intents. Returns the sentence to speak afterwards."""

    def __init__(self, settings: Settings, *, dry_run: bool = False) -> None:
        self.settings = settings
        self.dry_run = dry_run or not _IS_WINDOWS
        self.done: list[str] = []  # for tests and the log
        self._handlers: Dict[str, Callable[[Intent], str]] = {
            "time": lambda i: say_time(_dt.datetime.now()),
            "date": lambda i: say_date(_dt.datetime.now()),
            "say": lambda i: i.say,
            "open_app": self._open_app,
            "open_site": self._open_site,
            "search": self._search,
            "volume_up": lambda i: self._keys([VK_VOLUME_UP] * 5, "Громче, сэр."),
            "volume_down": lambda i: self._keys([VK_VOLUME_DOWN] * 5, "Тише, сэр."),
            "volume_mute": lambda i: self._keys([VK_VOLUME_MUTE], "Готово, сэр."),
            "show_desktop": lambda i: self._combo([VK_LWIN, VK_D], "Рабочий стол, сэр."),
            "switch_window": lambda i: self._combo([VK_MENU, VK_TAB], ""),
            "minimize": lambda i: self._window(SW_MINIMIZE, "Свернул, сэр."),
            "maximize": lambda i: self._window(SW_MAXIMIZE, "Развернул, сэр."),
            "close_window": self._close_window,
            "lock": self._lock,
            "shutdown": lambda i: self._power(["/s", "/t", "10"],
                                              "Выключаю компьютер через десять секунд, сэр."),
            "restart": lambda i: self._power(["/r", "/t", "10"],
                                             "Перезагружаю через десять секунд, сэр."),
            "sleep": self._sleep,
        }

    def run(self, intent: Intent) -> str:
        handler = self._handlers.get(intent.kind)
        if handler is None:
            log.warning("No handler for intent %s", intent)
            return ""
        log.info("Action %s %s", intent.kind, intent.arg)
        try:
            return handler(intent)
        except Exception:
            log.exception("Action %s failed", intent.kind)
            return "Не получилось, сэр. Подробности в журнале."

    # -- helpers ---------------------------------------------------------

    def _record(self, what: str) -> bool:
        self.done.append(what)
        return not self.dry_run

    def _start(self, target: str) -> None:
        if self._record(f"start {target}"):
            os.startfile(target)  # type: ignore[attr-defined]  # Windows only

    def _open_app(self, intent: Intent) -> str:
        self._start(self.settings.apps[intent.arg])
        return f"Открываю {intent.arg}, сэр."

    def _open_site(self, intent: Intent) -> str:
        url = self.settings.sites[intent.arg]
        if self._record(f"browse {url}"):
            webbrowser.open(url)
        return f"Открываю {intent.arg}, сэр."

    def _search(self, intent: Intent) -> str:
        url = self.settings.search_url.format(query=urllib.parse.quote_plus(intent.arg))
        if self._record(f"browse {url}"):
            webbrowser.open(url)
        return "Ищу, сэр."

    def _user32(self):
        import ctypes

        return ctypes.windll.user32  # type: ignore[attr-defined]

    def _keys(self, keys: list[int], reply: str) -> str:
        if self._record(f"keys {keys}"):
            u = self._user32()
            for vk in keys:
                u.keybd_event(vk, 0, 0, 0)
                u.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
        return reply

    def _combo(self, keys: list[int], reply: str) -> str:
        if self._record(f"combo {keys}"):
            u = self._user32()
            for vk in keys:
                u.keybd_event(vk, 0, 0, 0)
            for vk in reversed(keys):
                u.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
        return reply

    def _window(self, cmd: int, reply: str) -> str:
        if self._record(f"window {cmd}"):
            u = self._user32()
            hwnd = u.GetForegroundWindow()
            if not hwnd:
                return "Не вижу активного окна, сэр."
            u.ShowWindow(hwnd, cmd)
        return reply

    def _close_window(self, intent: Intent) -> str:
        # WM_CLOSE is the same as clicking the cross: programs still ask to
        # save unsaved work.
        if self._record("close window"):
            u = self._user32()
            hwnd = u.GetForegroundWindow()
            if not hwnd:
                return "Не вижу активного окна, сэр."
            u.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        return "Закрываю, сэр."

    def _lock(self, intent: Intent) -> str:
        if self._record("lock"):
            self._user32().LockWorkStation()
        return "Блокирую, сэр."

    def _power(self, args: list[str], reply: str) -> str:
        if self._record(f"shutdown {' '.join(args)}"):
            exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                               "System32", "shutdown.exe")
            subprocess.Popen([exe, *args], close_fds=True)
        return reply

    def _sleep(self, intent: Intent) -> str:
        if self._record("sleep"):
            import ctypes

            # SetSuspendState(hibernate=False, force=False, wakeupEventsDisabled=False)
            ctypes.windll.powrprof.SetSuspendState(0, 0, 0)  # type: ignore[attr-defined]
        return "Спокойной ночи, сэр."


def cancel_shutdown() -> None:
    """Abort a pending shutdown/restart ("Джарвис, отмена")."""
    if _IS_WINDOWS:
        exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32",
                           "shutdown.exe")
        subprocess.run([exe, "/a"], check=False)
