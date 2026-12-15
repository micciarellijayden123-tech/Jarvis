"""Local Flask server for the Jarvis browser PWA."""

import os
import sys
import threading
import webbrowser

from flask import Flask, jsonify, render_template, request

import jarvis


app = Flask(__name__, static_folder="static", template_folder="templates")
jarvis_lock = threading.Lock()


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/status")
def status():
    return jsonify({"status": jarvis.get_system_status()})


@app.post("/api/chat")
def chat():
    data = request.get_json(silent=True) or {}
    message = str(data.get("message", "")).strip()
    if not message:
        return jsonify({"error": "Message is required."}), 400

    try:
        with jarvis_lock:
            reply = jarvis.think(message)
        return jsonify({"reply": reply})
    except Exception as error:
        return jsonify({"error": f"Jarvis could not respond: {error}"}), 500


def main():
    host = "127.0.0.1"
    port = 5000
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(f"http://{host}:{port}/")).start()
    app.run(host=host, port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
