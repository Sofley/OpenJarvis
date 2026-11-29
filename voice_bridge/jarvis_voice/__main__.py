"""Entry point: ``python -m jarvis_voice``.

Modes:
  (no arguments)        listen to the microphone forever
  --say "текст"         speak a sentence and exit (checks the voice)
  --text "фраза"        handle a phrase as if it had been heard (no mic)
  --check               check microphone, models and the OpenJarvis API
"""

from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import queue
import sys
import time
import urllib.request

from .assistant import Assistant
from .config import load_settings
from .llm import Brain
from .tts import Speaker

log = logging.getLogger("jarvis_voice")


def setup_logging(settings, name: str = "jarvis_voice.log") -> None:
    settings.logs_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        settings.logs_dir / name, maxBytes=2_000_000, backupCount=3,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(settings.log_level)
    root.addHandler(handler)
    if sys.stderr is not None and sys.stderr.isatty():
        root.addHandler(logging.StreamHandler())


def single_instance() -> bool:
    """Only one listener per user (Windows named mutex)."""
    if sys.platform != "win32":
        return True
    import ctypes

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    single_instance.handle = kernel32.CreateMutexW(None, False, "Local\\JarvisVoiceBridge")
    return kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def load_vosk(settings):
    from vosk import KaldiRecognizer, Model, SetLogLevel

    SetLogLevel(-1)
    path = settings.models_dir / settings.vosk_model
    if not path.is_dir():
        raise SystemExit(f"Vosk model not found: {path} (run install.ps1)")
    model = Model(str(path))
    rec = KaldiRecognizer(model, settings.sample_rate)
    return rec


def listen_forever(settings, assistant: Assistant, speaker: Speaker) -> None:
    import sounddevice as sd

    rec = load_vosk(settings)
    audio: "queue.Queue[bytes]" = queue.Queue(maxsize=200)

    def callback(indata, frames, t, status):  # noqa: ARG001
        try:
            audio.put_nowait(bytes(indata))
        except queue.Full:
            pass

    device = settings.input_device or None
    with sd.RawInputStream(samplerate=settings.sample_rate, blocksize=4000, dtype="int16",
                           channels=1, callback=callback, device=device):
        log.info("Listening (wake words: %s)", ", ".join(settings.wake_words[:3]))
        assistant.speak("Джарвис на связи, сэр.", followup=False)
        was_speaking = False
        while True:
            assistant.tick()
            try:
                chunk = audio.get(timeout=0.2)
            except queue.Empty:
                continue
            if speaker.other_speaking():
                # A test run ("--say"/"--text") is talking: don't hear it.
                rec.Reset()
                continue
            speaking = speaker.speaking.is_set()
            if was_speaking and not speaking:
                # Drop the tail of our own voice picked up by the microphone.
                rec.Reset()
                while not audio.empty():
                    audio.get_nowait()
            was_speaking = speaking
            if rec.AcceptWaveform(chunk):
                text = json.loads(rec.Result()).get("text", "")
                if text:
                    assistant.hear(text)


def check(settings) -> int:
    ok = True
    try:
        import sounddevice as sd

        dev = sd.query_devices(kind="input")
        print("Микрофон:", dev["name"])
    except Exception as exc:
        ok = False
        print("Микрофон: ОШИБКА", exc)
    vosk_dir = settings.models_dir / settings.vosk_model
    print("Модель Vosk:", "есть" if vosk_dir.is_dir() else f"НЕТ ({vosk_dir})")
    ok &= vosk_dir.is_dir()
    piper = settings.models_dir / "piper" / f"{settings.piper_voice}.onnx"
    print("Голос Piper:", "есть" if piper.is_file() else f"НЕТ ({piper})")
    ok &= piper.is_file()
    try:
        base = settings.api_url.split("/v1/")[0]
        with urllib.request.urlopen(base + "/v1/models", timeout=5) as resp:
            print("OpenJarvis API:", resp.status)
    except Exception as exc:
        print("OpenJarvis API: недоступен —", exc, "(простые команды всё равно работают)")
    return 0 if ok else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="jarvis_voice")
    parser.add_argument("--say")
    parser.add_argument("--text")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--dry-run", action="store_true",
                        help="with --text: describe actions instead of doing them")
    args = parser.parse_args(argv)

    settings = load_settings()
    # Test runs log separately so the live bridge's log stays readable.
    live = not (args.say or args.text or args.check)
    setup_logging(settings, "jarvis_voice.log" if live else "jarvis_voice_cli.log")
    if args.check:
        return check(settings)

    speaker = Speaker(settings)
    if args.say:
        speaker.say(args.say)
        return 0

    from .actions import Actions

    brain = Brain(settings)
    # --dry-run prints what would be said instead of speaking it.
    say = (lambda t: print("Джарвис:", t)) if args.dry_run else speaker.say
    assistant = Assistant(
        settings, say=say, stop_speaking=speaker.stop, ask=brain.ask,
        actions=Actions(settings, dry_run=args.dry_run), background=not args.text,
    )
    if args.text:
        assistant.hear(args.text)
        if assistant.pending:  # --text "... да" style testing is not supported
            print("Ждёт подтверждения:", assistant.pending.intent.kind)
        print("\n".join(assistant.actions.done))
        return 0

    if not single_instance():
        log.info("Another Jarvis voice bridge is already running")
        return 0
    while True:
        try:
            listen_forever(settings, assistant, speaker)
        except KeyboardInterrupt:
            return 0
        except SystemExit:
            raise
        except Exception:
            # Microphone unplugged, driver hiccup... wait and start over.
            log.exception("Listener crashed, restarting in 5 s")
            time.sleep(5)


if __name__ == "__main__":
    sys.exit(main())
