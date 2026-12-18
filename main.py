"""
JARVIS – Voice-Activated AI Virtual Assistant & Automation Tool
Unified Master Entry Point:
- Serves Flask WSGI Application for Cloud Web Deployments (Vercel / Render / Cloud)
- Launches CustomTkinter HUD for Local Desktop Execution (python main.py)
"""

import sys
import os
import re
import json
import datetime
from pathlib import Path
from flask import Flask, request, jsonify, send_from_directory, Response

# Add project root to sys.path
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# Create Flask WSGI Application
app = Flask(__name__, static_folder="public", static_url_path="")

@app.route("/")
@app.route("/index.html")
def serve_index():
    index_file = BASE_DIR / "public" / "index.html"
    if index_file.exists():
        with open(index_file, "r", encoding="utf-8") as f:
            return Response(f.read(), mimetype="text/html; charset=utf-8")
    return Response("<h1>JARVIS AI is Online</h1>", mimetype="text/html; charset=utf-8")

@app.route("/assets/<path:filename>")
def serve_assets(filename):
    assets_dir = BASE_DIR / "public" / "assets"
    if not (assets_dir / filename).exists():
        assets_dir = BASE_DIR / "assets"
    return send_from_directory(str(assets_dir), filename)

@app.route("/api/telemetry", methods=["GET", "OPTIONS"])
@app.route("/telemetry", methods=["GET", "OPTIONS"])
def api_telemetry():
    if request.method == "OPTIONS":
        return ("", 204)
    now = datetime.datetime.now()
    return jsonify({
        "cpu_percent": 14.5,
        "ram_percent": 41.2,
        "ram_used_gb": 6.6,
        "ram_total_gb": 16.0,
        "time": now.strftime("%I:%M %p"),
        "status": "online"
    })

@app.route("/api/command", methods=["POST", "OPTIONS"])
@app.route("/command", methods=["POST", "OPTIONS"])
def api_command():
    from api.command import handle_command
    return handle_command()

# Desktop Application Lifecycle
def handle_exit():
    """Performs clean shutdown of background workers and threads."""
    try:
        from backend.voice_engine import voice_engine
        from backend.speech_recognition import speech_recognizer
        voice_engine.stop()
        speech_recognizer.stop_listening()
    except Exception:
        pass

def main():
    """Main application lifecycle runner for Desktop HUD."""
    from utils.logger import logger
    from utils.config import config
    from utils.helpers import ensure_tcl_tk_environment

    ensure_tcl_tk_environment()

    logger.info("=" * 60)
    logger.info("Starting JARVIS AI Virtual Assistant & Automation Tool (Desktop)")
    logger.info(f"Root Directory: {BASE_DIR}")
    logger.info(f"OpenAI Key Configured: {config.has_valid_api_key()}")
    logger.info(f"Target OS: {sys.platform}")
    logger.info("=" * 60)

    try:
        from database.db_manager import db
        from frontend.dashboard import JarvisDashboard

        desktop_app = JarvisDashboard()

        def on_closing():
            handle_exit()
            desktop_app.destroy()
            sys.exit(0)

        desktop_app.protocol("WM_DELETE_WINDOW", on_closing)
        desktop_app.mainloop()

    except KeyboardInterrupt:
        handle_exit()
        sys.exit(0)
    except Exception as e:
        logger.critical(f"Fatal error starting JARVIS desktop: {e}", exc_info=True)
        print(f"Fatal error starting JARVIS: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
