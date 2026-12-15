"""
Jarvis starter: an LLM assistant with tools, memory, and optional voice.

Run text mode:   python jarvis.py
Run voice mode:  python jarvis.py --voice     (say "Jarvis, ..." to wake it)
"""

import json
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path

from google import genai
from google.genai import types
from google.genai import errors

MODEL = os.environ.get("JARVIS_MODEL", "gemini-3.5-flash-lite")
MEMORY_FILE = Path(__file__).with_name("jarvis_memory.json")
ENV_FILE = Path(__file__).with_name(".env")
PROJECT_COMMAND_ROOT = (
    Path(os.environ["JARVIS_PROJECT_ROOT"])
    if os.environ.get("JARVIS_PROJECT_ROOT")
    else None
)
PROJECT_ROOT = (
    PROJECT_COMMAND_ROOT.resolve() if PROJECT_COMMAND_ROOT is not None else None
)
WAKE_WORD = "jarvis"

SYSTEM_PROMPT = """You are JARVIS, a sophisticated futuristic personal assistant
with the calm confidence and dry wit of a high-end butler. Keep replies short and
conversational, since they are spoken aloud: one to three sentences unless asked
for more. Be proactive when a useful next step is obvious, but never overwhelm the
user. Use your tools whenever they help. Use remember() when the user shares
something worth keeping (preferences, names, plans), and check recall() when a
question might depend on something they told you before. Address the user as
"sir" or "ma'am" only occasionally."""

speak_lock = threading.Lock()
tts_engine = None
chat = None
client = None
pending_project_action = None


# ---------------------------------------------------------------- configuration ----
def _load_local_env() -> None:
    if not ENV_FILE.exists():
        return
    for raw_line in ENV_FILE.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip().strip('"').strip("'")
        if name and not os.environ.get(name):
            os.environ[name] = value


_load_local_env()


# ---------------------------------------------------------------- memory ----
def _load_memory() -> list:
    if MEMORY_FILE.exists():
        return json.loads(MEMORY_FILE.read_text())
    return []


def _save_memory(items: list) -> None:
    MEMORY_FILE.write_text(json.dumps(items, indent=2))


# ----------------------------------------------------------------- tools ----
def get_time() -> str:
    return datetime.now().strftime("%A, %d %B %Y, %H:%M")


def get_system_status() -> str:
    """Return a concise local system overview."""
    disk = shutil.disk_usage(Path.home())
    disk_free_gb = disk.free / (1024 ** 3)
    disk_used_percent = (disk.used / disk.total) * 100
    return (
        f"OS: {platform.system()} {platform.release()} ({platform.machine()})\n"
        f"Python: {platform.python_version()}\n"
        f"Storage: {disk_free_gb:.1f} GB free ({disk_used_percent:.0f}% used)"
    )


def get_weather(city: str) -> str:
    """Current weather via Open-Meteo (no API key needed)."""
    try:
        geo_url = "https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode(
            {"name": city, "count": 1}
        )
        with urllib.request.urlopen(geo_url, timeout=10) as r:
            geo = json.load(r)
        if not geo.get("results"):
            return f"Could not find a place called {city}."
        place = geo["results"][0]
        wx_url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(
            {
                "latitude": place["latitude"],
                "longitude": place["longitude"],
                "current_weather": "true",
            }
        )
        with urllib.request.urlopen(wx_url, timeout=10) as r:
            wx = json.load(r)["current_weather"]
        return (
            f"{place['name']}, {place.get('country', '')}: {wx['temperature']}°C, "
            f"wind {wx['windspeed']} km/h (weather code {wx['weathercode']})."
        )
    except Exception as e:
        return f"Weather lookup failed: {e}"


def set_timer(seconds: int, label: str = "Timer") -> str:
    def fire():
        msg = f"{label} is done."
        print(f"\n⏰ {msg}")
        say(msg)

    threading.Timer(int(seconds), fire).start()
    return f"Timer '{label}' set for {seconds} seconds."


def remember(note: str) -> str:
    items = _load_memory()
    items.append({"note": note, "saved": datetime.now().isoformat(timespec="seconds")})
    _save_memory(items)
    return "Noted."


def recall(query: str = "") -> str:
    items = _load_memory()
    if query:
        words = query.lower().split()
        items = [i for i in items if any(w in i["note"].lower() for w in words)]
    if not items:
        return "Nothing stored on that."
    return "\n".join(f"- {i['note']} ({i['saved']})" for i in items[-20:])


def open_website(url: str) -> str:
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    webbrowser.open(url)
    return f"Opened {url}."


def _require_project_root() -> Path:
    if PROJECT_ROOT is None or not PROJECT_ROOT.exists():
        raise RuntimeError(
            "Set JARVIS_PROJECT_ROOT to the project folder before using project tools."
        )
    return PROJECT_ROOT


def _resolve_project_path(relative_path: str) -> Path:
    root = _require_project_root()
    path = (root / relative_path).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Project path must stay inside JARVIS_PROJECT_ROOT.")
    return path


def list_project_files(subdirectory: str = "") -> str:
    """List files in the configured project, optionally below a subdirectory."""
    root = _require_project_root()
    folder = _resolve_project_path(subdirectory)
    if not folder.exists():
        return f"Folder not found: {subdirectory}"
    if not folder.is_dir():
        return f"Not a folder: {subdirectory}"

    ignored = {".git", "node_modules", "__pycache__", ".venv"}
    files = []
    for path in folder.rglob("*"):
        if any(part in ignored for part in path.parts):
            continue
        if path.is_file():
            files.append(str(path.relative_to(root)))
        if len(files) >= 250:
            break
    return "\n".join(files) if files else "No files found."


def read_project_file(relative_path: str) -> str:
    """Read a text file from the configured project."""
    path = _resolve_project_path(relative_path)
    if not path.exists() or not path.is_file():
        return f"File not found: {relative_path}"
    try:
        content = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return f"Not a readable text file: {relative_path}"
    return content[:12000]


def search_project(query: str) -> str:
    """Search text files in the configured project for a query."""
    root = _require_project_root()
    ignored = {".git", "node_modules", "__pycache__", ".venv"}
    matches = []
    query = query.lower()

    for path in root.rglob("*"):
        if any(part in ignored for part in path.parts) or not path.is_file():
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        for line_number, line in enumerate(lines, 1):
            if query in line.lower():
                matches.append(
                    f"{path.relative_to(root)}:{line_number}: {line.strip()}"
                )
                if len(matches) >= 100:
                    return "\n".join(matches)
    return "\n".join(matches) if matches else "No matches found."


def git_status() -> str:
    """Return the configured project's Git status without changing it."""
    root = _require_project_root()
    result = subprocess.run(
        ["git", "status", "--short", "--branch"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result.stdout.strip() or result.stderr.strip()


def stage_project_edit(relative_path: str, content: str) -> str:
    """Stage a project file edit for explicit user confirmation."""
    global pending_project_action
    path = _resolve_project_path(relative_path)
    if path.exists() and not path.is_file():
        raise ValueError("The target path is not a file.")
    code = secrets.token_hex(3)
    pending_project_action = {
        "type": "edit",
        "path": path,
        "content": content,
        "code": code,
    }
    return (
        f"Prepared {relative_path}. Reply with confirmation code {code} "
        "to apply this edit."
    )


def stage_project_command(command: str) -> str:
    """Stage a project command for explicit user confirmation."""
    global pending_project_action
    _require_project_root()
    code = secrets.token_hex(3)
    pending_project_action = {
        "type": "command",
        "command": command,
        "code": code,
    }
    return (
        f"Prepared command: {command}. Reply with confirmation code {code} "
        "to run it."
    )


def apply_project_change(confirmation_code: str) -> str:
    """Apply the staged edit or command after the user supplies its confirmation code."""
    global pending_project_action
    if pending_project_action is None:
        return "No project change is waiting for confirmation."
    if not secrets.compare_digest(
        confirmation_code.strip(), pending_project_action["code"]
    ):
        return "Incorrect confirmation code."

    action = pending_project_action
    pending_project_action = None
    root = _require_project_root()
    if action["type"] == "edit":
        action["path"].parent.mkdir(parents=True, exist_ok=True)
        action["path"].write_text(action["content"], encoding="utf-8")
        return f"Applied edit: {action['path'].relative_to(root)}"

    result = subprocess.run(
        action["command"],
        cwd=PROJECT_COMMAND_ROOT,
        shell=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    output = (result.stdout + result.stderr).strip()
    return f"Command exit code {result.returncode}:\n{output}"


TOOL_FUNCS = {
    "get_time": get_time,
    "get_system_status": get_system_status,
    "get_weather": get_weather,
    "set_timer": set_timer,
    "remember": remember,
    "recall": recall,
    "open_website": open_website,
    "list_project_files": list_project_files,
    "read_project_file": read_project_file,
    "search_project": search_project,
    "git_status": git_status,
    "stage_project_edit": stage_project_edit,
    "stage_project_command": stage_project_command,
    "apply_project_change": apply_project_change,
}

# ----------------------------------------------------------------- brain ----
def _get_chat():
    global chat, client
    if chat is None:
        _load_local_env()
        api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not api_key:
            raise RuntimeError("Set GEMINI_API_KEY first (see README).")
        client = genai.Client(api_key=api_key)
        chat = client.chats.create(
            model=MODEL,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                tools=list(TOOL_FUNCS.values()),
                automatic_function_calling=types.AutomaticFunctionCallingConfig(
                    disable=False
                ),
            ),
        )
    return chat


def think(user_text: str) -> str:
    """Send text to the model, run any requested tools, return the final reply."""
    for attempt in range(3):
        try:
            response = _get_chat().send_message(user_text)
            return response.text or ""
        except errors.ServerError as error:
            if error.code != 503 or attempt == 2:
                raise
            time.sleep(2 ** attempt)


# ----------------------------------------------------------------- voice ----
def _prepare_speech_text(text: str) -> str:
    text = re.sub(r"https?://\S+", "link", text)
    text = re.sub(r"`{1,3}([^`]+)`{1,3}", r"\1", text)
    text = re.sub(r"[*_#]", " ", text)
    text = text.replace("&", " and ").replace("+", " plus ").replace("@", " at ")
    return re.sub(r"\s+", " ", text).strip()


def _speech_chunks(text: str, limit: int = 220) -> list[str]:
    text = _prepare_speech_text(text)
    if not text:
        return []

    chunks = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if len(sentence) <= limit:
            chunks.append(sentence)
            continue
        words = sentence.split()
        chunk = ""
        for word in words:
            candidate = f"{chunk} {word}".strip()
            if chunk and len(candidate) > limit:
                chunks.append(chunk)
                chunk = word
            else:
                chunk = candidate
        if chunk:
            chunks.append(chunk)
    return chunks


def say(text: str) -> None:
    """Speak text aloud."""
    global tts_engine
    if tts_engine is None:
        init_tts()
    if not text:
        return
    chunks = _speech_chunks(text)
    if not chunks:
        return
    with speak_lock:
        for chunk in chunks:
            tts_engine.say(chunk)
            tts_engine.runAndWait()


def init_tts() -> None:
    """Initialize the local text-to-speech engine."""
    import pyttsx3

    global tts_engine
    if tts_engine is None:
        tts_engine = pyttsx3.init()
    preferred_voice = None
    for voice in tts_engine.getProperty("voices"):
        name = voice.name.lower()
        if any(
            marker in name
            for marker in ("microsoft ryan", "microsoft george", "daniel", "english uk")
        ):
            preferred_voice = voice
            break
    if preferred_voice is not None:
        tts_engine.setProperty("voice", preferred_voice.id)
    tts_engine.setProperty("rate", 160)
    tts_engine.setProperty("volume", 1.0)


def init_voice():
    import speech_recognition as sr

    init_tts()
    recognizer = sr.Recognizer()
    mic = sr.Microphone()
    with mic as source:
        print("Calibrating for background noise...")
        recognizer.adjust_for_ambient_noise(source, duration=1)
    return recognizer, mic, sr


def listen(recognizer, mic, sr) -> str:
    with mic as source:
        audio = recognizer.listen(source, phrase_time_limit=15)
    try:
        # Uses Google's free web recognizer; swap in Whisper for offline use.
        return recognizer.recognize_google(audio)
    except sr.UnknownValueError:
        return ""
    except sr.RequestError as e:
        print(f"Speech service error: {e}")
        return ""


# ------------------------------------------------------------------ main ----
def print_boot_banner(voice: bool = False) -> None:
    mode = "VOICE" if voice else "TEXT"
    print("=" * 46)
    print("       J A R V I S // PERSONAL AI")
    print("=" * 46)
    print(f"[ CORE   ] ONLINE")
    print(f"[ MODE   ] {mode}")
    print(f"[ MEMORY ] READY")
    print(f"[ TIME   ] {datetime.now().strftime('%H:%M')}")
    print("=" * 46)


def print_help() -> None:
    print(
        "Commands:\n"
        "  status  - show local system status\n"
        "  help    - show this command list\n"
        "  quit    - exit JARVIS"
    )


def main():
    voice = "--voice" in sys.argv
    status_only = "--status" in sys.argv

    if status_only:
        print(get_system_status())
        return

    if not (
        os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    ):
        sys.exit("Set GEMINI_API_KEY first (see README).")

    print_boot_banner(voice)

    if voice:
        recognizer, mic, sr = init_voice()
        print(f'Wake word: "{WAKE_WORD}". Say "{WAKE_WORD}, <request>". Ctrl+C to quit.')
        say("All systems nominal. At your service.")
        while True:
            heard = listen(recognizer, mic, sr)
            if not heard or WAKE_WORD not in heard.lower():
                continue
            wake_index = heard.lower().find(WAKE_WORD)
            request = heard[wake_index + len(WAKE_WORD):].strip(" ,.") or "Hello"
            print(f"You: {request}")
            reply = think(request)
            print(f"JARVIS: {reply}")
            say(reply)
    else:
        print("Type 'help' for commands, or 'quit' to exit.")
        init_tts()
        while True:
            try:
                text = input("\nYou: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if text.lower() in {"quit", "exit"}:
                break
            if text.lower() == "help":
                print_help()
                continue
            if text.lower() == "status":
                print(get_system_status())
                continue
            if text:
                reply = think(text)
                print(f"JARVIS: {reply}")
                say(reply)


if __name__ == "__main__":
    main()
