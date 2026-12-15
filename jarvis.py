"""
Jarvis starter: an LLM assistant with tools, memory, and optional voice.

Run text mode:   python jarvis.py
Run voice mode:  python jarvis.py --voice     (say "Jarvis, ..." to wake it)
"""

import json
import os
import platform
import shutil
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


TOOL_FUNCS = {
    "get_time": get_time,
    "get_system_status": get_system_status,
    "get_weather": get_weather,
    "set_timer": set_timer,
    "remember": remember,
    "recall": recall,
    "open_website": open_website,
}

# ----------------------------------------------------------------- brain ----
def _get_chat():
    global chat, client
    if chat is None:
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
def say(text: str) -> None:
    """Speak text aloud if voice mode is on."""
    global tts_engine
    if tts_engine is None:
        return
    with speak_lock:
        tts_engine.say(text)
        tts_engine.runAndWait()


def init_voice():
    import pyttsx3
    import speech_recognition as sr

    global tts_engine
    tts_engine = pyttsx3.init()
    tts_engine.setProperty("rate", 175)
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
                print(f"JARVIS: {think(text)}")


if __name__ == "__main__":
    main()
