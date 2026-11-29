# Jarvis voice bridge (Windows)

A separate background process that adds hands-free voice control on top of
OpenJarvis. It does not change OpenJarvis itself.

- **Wake word, offline.** Vosk `vosk-model-small-ru-0.22` listens all the time
  for «Джарвис». «Джарвис, который час?» works in one phrase; a bare
  «Джарвис» answers «Да, сэр?» and waits ~10 s for the command. After each
  answer there is an 8-second follow-up window where the wake word is not
  needed.
- **Simple commands without AI** (instant, from a whitelist):
  time, date, open a program or site from the lists in `config.json`, web
  search («найди …»), volume up/down/mute, minimize/maximize/close the active
  window, show desktop, switch window, lock.
  Shutdown, restart and sleep ask «Скажите да или нет» first.
  «Джарвис, стоп» stops speech; «Джарвис, отмена» also cancels a pending
  shutdown.
- **Everything else goes to OpenJarvis** (`http://127.0.0.1:8000/v1/chat/completions`,
  model `qwen3.5:2b`). Jarvis says «Минуту, сэр.» while waiting, then speaks
  the answer. Answers are only spoken, never executed: the AI cannot run
  commands.
- **Voice.** Offline Piper `ru_RU-dmitri-medium` (Russian male), butler style,
  «сэр». Optional ElevenLabs: set `"tts": "elevenlabs"` and
  `"elevenlabs_voice_id"` in `config.json` and the `ELEVENLABS_API_KEY`
  environment variable; Piper is used whenever ElevenLabs fails. Use a voice
  from your own ElevenLabs library — not a clone of a real actor's voice.

## Install

From a checkout of this repository (branch `claude/jarvis-windows-ru`):

```powershell
powershell -ExecutionPolicy Bypass -File voice_bridge\install.ps1
```

It installs into `D:\OpenJarvis\voice` (override with `JARVIS_VOICE_HOME`),
reusing OpenJarvis' `uv` from `D:\OpenJarvis\uv`, creates a Python 3.12 venv
there, downloads the Vosk model and the Piper voice into
`D:\OpenJarvis\voice\models`, adds `Jarvis Voice.lnk` to the Startup folder and
starts listening. Options: `-NoStartup`, `-NoStart`, `-Uninstall`.

## Check and test

```powershell
cd D:\OpenJarvis\voice
.venv\Scripts\python.exe -m jarvis_voice --check
.venv\Scripts\python.exe -m jarvis_voice --say "Добрый вечер, сэр."
.venv\Scripts\python.exe -m jarvis_voice --text "джарвис открой блокнот" --dry-run
```

Log: `D:\OpenJarvis\voice\logs\jarvis_voice.log` (every phrase heard, every
action, every error).

## Adding programs and sites

`D:\OpenJarvis\voice\config.json`:

```json
{
  "apps":  { "стим": "steam://open/main", "ворд": "winword.exe" },
  "sites": { "кинопоиск": "https://www.kinopoisk.ru" }
}
```

Entries are merged with the built-in lists. Say «Джарвис, открой стим».
Restart the bridge after editing (log off/on, or `install.ps1 -NoStartup`).

## Tests

```bash
python -m pytest voice_bridge/tests
```
