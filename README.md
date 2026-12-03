# KoriLoop

Local Web/PWA Korean speaking and listening coaching system built around closed-loop error tracking (`Error -> Root Cause -> Minimal Fix -> Retest Passed`) rather than passive study hours.

## Features

- **4-Step Daily Loop**:
  1. **Interleaved Retest**: Cross-lesson, cross-category spaced retrieval (`open -> retested_today -> scheduled -> mastered`).
  2. **Micro-Material Shadowing**: Worked-example chunks and micro-dialogues with Korean phonological previews, neural TTS (`edge-tts`) with local SHA-256 caching, and A/B playback comparing model audio and your recording.
  3. **AI Roleplay (L1–L3)**: Adaptive DeepSeek coach with 85%-rule difficulty calibration and 3-column error attribution (`phonetics`, `grammar_particle_honorific`, `naturalness`).
  4. **Same-Day Error Closure**: Re-speak today's open errors cleanly to close the loop before ending the session, plus 14-day Top-2 anti-fossilization drill generation.
- **Zero `ffmpeg` Dependency**: Browser captures microphone audio via Web Audio API and encodes 16 kHz mono 16-bit PCM WAV directly in JavaScript, with Web Speech API (`ko-KR`) and manual text fallbacks.
- **45 Built-in Textbook-Aligned Lessons**: Stage 0 (14 phonetic, dual-number, past/progressive & irregular conjugation lessons), Stage 1 (19 strictly L1→L2 daily conversation scenarios), and Stage 2 (12 TOPIK 3 listening/speaking core lessons covering indirect speech, conjecture, passives, and negotiation), aligned with *Seoul National University Korean* and *Standard Korean* and auto-seeded into SQLite on startup.

## Quick Start

### Windows (`start.bat`)

Double-click `start.bat` or run from a terminal:

```bat
start.bat
```

`start.bat` checks `.venv\Scripts\python.exe` (falling back to system `python` if dependencies are already installed, or creating `.venv` and running `pip install -r requirements.txt`), copies `.env.example` to `.env` if needed, and starts the local server on `http://127.0.0.1:8765`.

To create a Windows Desktop shortcut (`KoriLoop.lnk`):

```powershell
powershell -ExecutionPolicy Bypass -File create_desktop_shortcut.ps1
```

### Manual Setup

```powershell
pip install -r requirements.txt
copy .env.example .env
python -X utf8 run.py
```

Open `http://127.0.0.1:8765` in your browser and configure your `DEEPSEEK_API_KEY` either in `.env` or on the **设置 (Settings)** page.

## LAN Mobile Access (`--lan`)

To open KoriLoop on a phone or tablet on the same local network:

```powershell
python -X utf8 run.py --lan
```

`run.py` binds to `0.0.0.0` and prints both `http://127.0.0.1:8765` and your local LAN URL `http://<lan_ip>:8765`.

**Mobile Microphone Security Note**: Modern mobile browsers restrict `navigator.mediaDevices.getUserMedia` (raw WAV microphone recording) to secure contexts (`https://` or `http://localhost` / `http://127.0.0.1`). When accessing `http://<lan_ip>:8765` over plain HTTP on a phone:
- Use an HTTPS tunnel/reverse proxy (e.g., Tailscale Serve, Caddy, mkcert), **or**
- In Android Chrome, enable `chrome://flags/#unsafely-treat-insecure-origin-as-secure` for `http://<lan_ip>:8765`, **or**
- Use Web Speech (`ko-KR`) if available or the built-in manual Korean text input fallback.

## Hugging Face Mirror Toggle (`hf-mirror.com`)

`HF_ENDPOINT` is empty (`HF_ENDPOINT=`) by default in `.env.example` so Hugging Face defaults to the official endpoint. If downloading the `faster-whisper` (`small`, `int8`) model is slow in your region:
- Toggle **使用 hf-mirror.com 镜像** on the **设置 (Settings)** page (sets `HF_ENDPOINT=https://hf-mirror.com` at runtime), or
- Set `HF_ENDPOINT=https://hf-mirror.com` in your local `.env`.

## Cloud HTTPS Deployment (Phone Access Anywhere)

To use KoriLoop on your phone outside your home LAN with native HTTPS microphone support (e.g., on **Hugging Face Spaces** free 2 vCPU / 16 GB Docker tier, Render, Zeabur, or any VPS):
- Set `DEEPSEEK_API_KEY` and `KORILOOP_ACCESS_TOKEN` (personal unlock password) as deployment Secrets.
- Use **设置 → 学习进度备份与云端同步** to export/import your progress JSON (API key excluded) between desktop and cloud.
- See [DEPLOY.md](DEPLOY.md) for step-by-step instructions.

## Running Tests

```powershell
python -X utf8 -B -m pytest -v
```
