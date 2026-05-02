# Keyword Listener

Local web app that listens to your microphone via OpenAI Whisper and plays a user-uploaded sound whenever a configured keyword is spoken. Everything runs locally — no cloud, no audio leaves your machine.

## Setup

Requires Python 3.11+ and `ffmpeg` (Whisper depends on it).

```bash
brew install ffmpeg                   # macOS
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade 'pip' 'setuptools<81' wheel
pip install -r requirements.txt --no-build-isolation
```

`setuptools<81` and `--no-build-isolation` are needed because `openai-whisper`'s build script imports `pkg_resources`, which was removed in setuptools 81.

First run downloads the Whisper `small` model (~500MB) into `~/.cache/whisper/`. Set `WHISPER_MODEL=base` to use the smaller, faster, less-accurate model instead.

## Run

```bash
source .venv/bin/activate
uvicorn app.main:app --host 127.0.0.1 --port 8000

# Or with a different model:
WHISPER_MODEL=base uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 in a Chromium-based browser (Chrome, Edge, Brave) — Safari's AudioWorklet behavior with mic input is patchy. Grant mic access when prompted.

## Adding starter mappings (manual)

1. Drop sound files into `data/sounds/` (any of `.mp3`, `.wav`, `.ogg`, `.m4a`).
2. Edit `data/config.json`:
   ```json
   {
     "mappings": [
       { "id": "starter-1", "keyword": "hello", "sound_file": "chime.mp3", "original_filename": "chime.mp3" }
     ]
   }
   ```
3. Refresh the browser — no restart needed.

## Tests

```bash
pytest
```
