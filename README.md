# JARVIS Personal AI

A futuristic personal assistant with text chat, voice input, memory, tools, and
an installable browser interface.

## Run the browser app

Windows:

```powershell
.\run_jarvis_web.bat
```

The launcher asks for your Google Gemini API key, starts the local server, and opens
the JARVIS interface in your browser. The app can be installed as a PWA from the
browser's install menu.

Browser replies use the closest available British English voice, with a calm,
lower-pitched presentation. The exact film voice cannot be reproduced by the
browser's built-in speech engine.

## Run text mode

```powershell
.\run_jarvis.bat
```

For status only, without an API key:

```powershell
.\run_jarvis.bat -Status
```

## Manual setup

Install Python 3.10 or newer, then install dependencies:

```powershell
pip install -r requirements.txt
```

Set your Google Gemini API key:

```powershell
$env:GEMINI_API_KEY="your-key"
```

To keep the key across Git updates, create a `.env` file next to `jarvis.py`:

```text
GEMINI_API_KEY=your-key
```

The `.env` file is ignored by Git and loaded automatically by the Windows
launchers.

Start the browser app:

```powershell
python web_app.py
```

Open `http://127.0.0.1:5000`.

## Project work

The Windows launcher connects JARVIS to `Z:\Ingodspresence-main`. JARVIS can
list, read, and search project files, inspect Git status, and prepare edits or
commands. Edits and commands require a confirmation code before they run.

For another project, set `JARVIS_PROJECT_ROOT` before starting JARVIS:

```powershell
$env:JARVIS_PROJECT_ROOT="Z:\YourProject"
.\run_jarvis_web.bat
```

The configured project is now a Git repository on `main` with the
`Ingodspresence` GitHub repository as `origin`. JARVIS can prepare Git commit
and push commands, but each command requires a confirmation code.
