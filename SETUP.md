# How to run Vox Sentinel on your laptop (Windows)

Follow the steps in order. Type every command in **PowerShell**, one line at a time.

## 1. Install these programs

| Program | Where to get it |
|---|---|
| Git | https://git-scm.com/download/win |
| Python 3.12 | https://www.python.org/downloads/ (tick "Add python.exe to PATH") |
| MongoDB Community Server 7.0 | https://www.mongodb.com/try/download/community (keep "Install as a Service" ticked) |
| mongosh | https://www.mongodb.com/try/download/shell |
| FFmpeg | run `winget install Gyan.FFmpeg` |

Close PowerShell and open it again after installing.

## 2. Download the project

```powershell
git clone https://github.com/aleezaprojects123-rgb/vox-sentinel
cd vox-sentinel
```

Run all the commands below inside this `vox-sentinel` folder.

## 3. Install the Python packages

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-ai.txt
Copy-Item .env.example .env
```

## 4. Set up the database (once)

```powershell
mongosh --file db/seed/00_setup.js
mongosh --file db/seed/01_seed.js
mongosh --file db/seed/03_extra_patterns.js
mongosh --file db/schemas/01_apply_validators.js
mongosh --file db/schemas/02_create_indexes.js
```

This creates the `VoxSentinel` database with sample users, recordings and the scam patterns.
Each laptop has its own database.

## 5. Turn on real analysis

1. Get the trained model files from the group's Google Drive:
   `config.json`, `preprocessor_config.json`, `model.safetensors`.
2. Make the folder `models\voice-round1` inside the project and put the three files in it.
3. Open the file `.env` in Notepad and change these three lines:

```
ANALYSIS_MODE=real
VOICE_DETECTOR_MODEL=models/voice-round1
VOICE_DETECTOR_SECOND_MODEL=garystafford/wav2vec2-deepfake-voice-detector
```

No trained model? Change only `ANALYSIS_MODE=real`. The app then uses the original model alone.

## 6. Start the app

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app
```

Keep this window open and go to http://127.0.0.1:8000

The first analysis needs the internet and takes several minutes, because the speech and voice
models are downloaded. Later ones are faster.

To start the app another day, only step 6 is needed.

## If something goes wrong

| Problem | Fix |
|---|---|
| `mongosh` or `ffmpeg` is "not recognized" | Close and reopen PowerShell, or add the program to PATH |
| The app cannot reach the database | Open Windows "Services" and start **MongoDB** |
| "Address already in use" | The app is already running in another window |
| The page looks old | Press Ctrl + F5 |
