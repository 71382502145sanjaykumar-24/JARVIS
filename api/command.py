"""
Dedicated Serverless Handler for /api/command
Handles natural language intents, web navigation/search actions, math,
knowledge queries (Wikipedia fallback), and OpenAI GPT multi-turn conversation.
"""

import os
import re
import json
import random
import datetime
import urllib.parse
import urllib.request
from pathlib import Path
import sys
from flask import Flask, request, jsonify

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from utils.config import sanitize_api_key, validate_api_key

app = Flask(__name__)

SITE_SHORTCUTS = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "github": "https://www.github.com",
    "gmail": "https://mail.google.com",
    "stackoverflow": "https://stackoverflow.com",
    "reddit": "https://www.reddit.com",
    "wikipedia": "https://www.wikipedia.org",
    "chatgpt": "https://chat.openai.com",
    "openai": "https://platform.openai.com",
}

JOKES = [
    "Why do programmers prefer dark mode? Because light attracts bugs.",
    "There are only 10 kinds of people in the world: those who understand binary, and those who don't.",
    "A SQL query walks into a bar, walks up to two tables, and asks: 'Can I join you?'",
    "Why did the developer go broke? Because he used up all his cache.",
    "Debugging is like being the detective in a crime movie where you are also the murderer.",
]

KNOWLEDGE_BASE = {
    "artificial intelligence": (
        "Artificial Intelligence (AI) is the simulation of human intelligence in machines "
        "programmed to learn, reason, perceive, and solve problems. It encompasses machine learning, "
        "natural language processing, computer vision, and robotics."
    ),
    "machine learning": (
        "Machine Learning is a subset of AI where systems automatically learn patterns and improve "
        "from data without being explicitly programmed for every rule."
    ),
    "python": (
        "Python is a high-level, interpreted programming language known for its clean readability "
        "and vast ecosystem in AI, data science, web development, and automation."
    ),
}


def _safe_eval_math(expr: str):
    """Safely evaluates simple arithmetic expressions (+, -, *, /, **, parentheses)."""
    cleaned = expr.replace("x", "*").replace("×", "*").replace("÷", "/")
    if not re.fullmatch(r"[\d\s\.\+\-\*\/\(\)%]+", cleaned):
        return None
    try:
        result = eval(cleaned, {"__builtins__": {}}, {})
        if isinstance(result, (int, float)):
            if isinstance(result, float) and result.is_integer():
                return int(result)
            return round(result, 6)
    except Exception:
        return None
    return None


LANG_CODES = {
    "tamil": "ta",
    "hindi": "hi",
    "telugu": "te",
    "malayalam": "ml",
    "kannada": "kn",
    "spanish": "es",
    "french": "fr",
    "german": "de",
    "japanese": "ja",
    "chinese": "zh",
}


def _extract_language_and_topic(query: str):
    """Extracts target language code (if requested) and clean topic from natural queries."""
    text = query.strip()
    target_lang = None
    for lang_name, code in LANG_CODES.items():
        pattern = rf"\b(?:explain\s+(?:me\s+)?|tell\s+(?:me\s+)?|answer\s+|translate\s+(?:to\s+)?)?in\s+{lang_name}\b"
        if re.search(pattern, text, re.IGNORECASE):
            target_lang = code
            text = re.sub(pattern, "", text, flags=re.IGNORECASE).strip()
            break

    # Strip conversational filler prefixes & suffixes
    text = re.sub(
        r"^(?:what\s+is|what\s+are|who\s+is|explain\s+me|explain|tell\s+me\s+about|define|describe|how\s+does)\s+(?:a|an|the)?\s*",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\b(?:explain\s+me|explain|please|in\s+detail|simply)\b", "", text, flags=re.IGNORECASE)
    clean_topic = re.sub(r"\s+", " ", text).strip(" ?.!\"',")
    return clean_topic, target_lang


def _translate_text(text: str, target_lang: str) -> str:
    """Translates concise English text into target_lang via MyMemory public API."""
    if not text or not target_lang or target_lang == "en":
        return text
    try:
        snippet = text[:450]
        q_enc = urllib.parse.quote(snippet)
        url = f"https://api.mymemory.translated.net/get?q={q_enc}&langpair=en|{target_lang}"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "JARVIS-Web-Assistant/2.0 (https://github.com/71382502145sanjaykumar-24/JARVIS)"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            if resp.status == 200:
                payload = json.loads(resp.read().decode("utf-8"))
                translated = payload.get("responseData", {}).get("translatedText", "").strip()
                if translated and "MYMEMORY WARNING" not in translated.upper():
                    return translated
    except Exception:
        pass
    return text


def _fetch_wikipedia_summary(topic: str) -> str:
    """Fetches a concise summary from Wikipedia REST API or OpenSearch fallback."""
    headers = {"User-Agent": "JARVIS-Web-Assistant/2.0 (https://github.com/71382502145sanjaykumar-24/JARVIS)"}
    clean_topic = topic.strip(" ?.!\"'")
    if not clean_topic or len(clean_topic) < 2:
        return ""

    candidates = [clean_topic]
    # Also try Wikipedia OpenSearch to resolve natural phrasing or typos
    try:
        q_enc = urllib.parse.quote(clean_topic)
        search_url = f"https://en.wikipedia.org/w/api.php?action=opensearch&search={q_enc}&limit=3&namespace=0&format=json"
        req = urllib.request.Request(search_url, headers=headers)
        with urllib.request.urlopen(req, timeout=4) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                for t in (data[1] if len(data) > 1 else []):
                    if t and t not in candidates:
                        candidates.append(t)
    except Exception:
        pass

    for title in candidates:
        try:
            encoded = urllib.parse.quote(title.replace(" ", "_"))
            url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{encoded}"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=4) as resp:
                if resp.status == 200:
                    payload = json.loads(resp.read().decode("utf-8"))
                    if payload.get("type") == "disambiguation":
                        continue
                    extract = payload.get("extract", "").strip()
                    if extract:
                        sentences = re.split(r"(?<=[.!?])\s+", extract)
                        return " ".join(sentences[:2])
        except Exception:
            continue
    return ""


@app.route("/", methods=["POST", "OPTIONS"])
@app.route("/api/command", methods=["POST", "OPTIONS"])
@app.route("/command", methods=["POST", "OPTIONS"])
def handle_command():
    if request.method == "OPTIONS":
        return ("", 204)

    data = request.get_json(silent=True) or {}
    raw_cmd = data.get("command", "").strip()
    history = data.get("history", [])

    if not raw_cmd:
        return jsonify({"intent": "empty", "response": "", "action_taken": False})

    cleaned = re.sub(r"^(?:hey\s+)?jarvis[,:\s]*", "", raw_cmd, flags=re.IGNORECASE).strip()
    if not cleaned:
        cleaned = raw_cmd
    now = datetime.datetime.now()

    # 1. Web Search Intent (e.g. "Search AI news on Google", "Google Python tutorials", "Search music on YouTube")
    search_match = re.match(
        r"^(?:search|look up|google|find)\s+(?:for\s+)?(.+?)(?:\s+on\s+(google|youtube|wikipedia))?$",
        cleaned,
        re.IGNORECASE,
    )
    if search_match:
        query = search_match.group(1).strip()
        engine = (search_match.group(2) or "google").lower()
        q_enc = urllib.parse.quote_plus(query)
        if engine == "youtube":
            url = f"https://www.youtube.com/results?search_query={q_enc}"
            label = "YouTube"
        elif engine == "wikipedia":
            url = f"https://en.wikipedia.org/wiki/Special:Search?search={q_enc}"
            label = "Wikipedia"
        else:
            url = f"https://www.google.com/search?q={q_enc}"
            label = "Google"
        return jsonify({
            "intent": "web_search",
            "response": f"Searching {label} for '{query}'. Opening results in a new tab.",
            "action_taken": True,
            "action": {"type": "open_url", "url": url},
        })

    # 2. Open Website / App Intent
    open_match = re.match(r"^(?:open|launch|start|go to|visit)\s+(?:the\s+)?([a-zA-Z0-9\.\-\_\s]+)$", cleaned, re.IGNORECASE)
    if open_match:
        target = open_match.group(1).strip().lower()
        if target in SITE_SHORTCUTS:
            url = SITE_SHORTCUTS[target]
            return jsonify({
                "intent": "open_browser",
                "response": f"Opening {target.capitalize()} in a new tab.",
                "action_taken": True,
                "action": {"type": "open_url", "url": url},
            })
        if "." in target and " " not in target:
            url = target if target.startswith("http") else f"https://{target}"
            return jsonify({
                "intent": "open_browser",
                "response": f"Opening {target} in a new tab.",
                "action_taken": True,
                "action": {"type": "open_url", "url": url},
            })
        if target in ("notepad", "notes", "scratchpad"):
            return jsonify({
                "intent": "open_app",
                "response": "Opening the built-in JARVIS Web Scratchpad for your notes. (For native Windows Notepad, run `python main.py` locally.)",
                "action_taken": True,
                "action": {"type": "open_scratchpad"},
            })
        if target in ("calculator", "calc"):
            return jsonify({
                "intent": "open_app",
                "response": "You can calculate expressions directly here—just type something like 'calculate 25 * 14'. (Native Windows Calculator requires running `python main.py` locally.)",
                "action_taken": False,
            })

    # 3. Time & Date Queries
    if re.search(r"\b(what time is it|current time|tell me the time|what's the time)\b", cleaned, re.IGNORECASE):
        return jsonify({
            "intent": "time_info",
            "response": f"The current UTC server time is {now.strftime('%I:%M %p')}.",
            "action_taken": False,
            "action": {"type": "local_time"},
        })

    if re.search(r"\b(what date is today|current date|what's the date|tell me today's date|today's date)\b", cleaned, re.IGNORECASE):
        return jsonify({
            "intent": "date_info",
            "response": f"Today is {now.strftime('%A, %B %d, %Y')}.",
            "action_taken": False,
            "action": {"type": "local_date"},
        })

    # 4. System Status
    if re.search(r"\b(system status|system health|system diagnostics|status|diagnostics)\b", cleaned, re.IGNORECASE):
        return jsonify({
            "intent": "system_info",
            "response": "All JARVIS Web Intelligence systems are online and operating nominally.",
            "action_taken": False,
        })

    # 5. OpenAI GPT API (strictly from backend environment variable, validated before sending)
    api_key = sanitize_api_key(os.environ.get("OPENAI_API_KEY", ""))
    key_ok, key_code, _ = validate_api_key(api_key)
    if key_ok:
        try:
            import openai
            client = openai.OpenAI(api_key=api_key)
            model_name = os.environ.get("OPENAI_MODEL", "gpt-4.1-mini").strip() or "gpt-4.1-mini"
            messages = [
                {
                    "role": "system",
                    "content": (
                        "You are J.A.R.V.I.S., a sophisticated, articulate, polite, and brilliant "
                        "AI virtual assistant inspired by Tony Stark's system. Deliver concise, "
                        "insightful, and helpful answers suitable for voice playback."
                    ),
                }
            ]
            if isinstance(history, list):
                for item in history[-8:]:
                    role = item.get("role")
                    content = item.get("content")
                    if role in ("user", "assistant") and isinstance(content, str):
                        messages.append({"role": role, "content": content})
            messages.append({"role": "user", "content": cleaned})

            completion = client.chat.completions.create(
                model=model_name,
                messages=messages,
                max_tokens=600,
                temperature=0.7,
            )
            reply = completion.choices[0].message.content.strip()
            return jsonify({
                "intent": "ai_conversation",
                "response": reply,
                "action_taken": False,
            })
        except openai.AuthenticationError:
            return jsonify({
                "intent": "ai_error",
                "response": "Invalid API Key: OpenAI rejected the configured backend API key (HTTP 401).",
                "action_taken": False,
            })
        except openai.PermissionDeniedError:
            return jsonify({
                "intent": "ai_error",
                "response": "API Permission Error: Backend key lacks permission for the selected model (HTTP 403).",
                "action_taken": False,
            })
        except openai.RateLimitError:
            return jsonify({
                "intent": "ai_error",
                "response": "API Rate Limit Reached: Quota exceeded or rate limit hit (HTTP 429).",
                "action_taken": False,
            })
        except (openai.APIConnectionError, openai.APITimeoutError):
            return jsonify({
                "intent": "ai_error",
                "response": "Internet Connection Failed: Unable to reach OpenAI servers.",
                "action_taken": False,
            })
        except Exception as e:
            safe_err = re.sub(r"(sk-[a-zA-Z0-9_\-]{8,})|(Bearer\s+[a-zA-Z0-9_\-\.]{8,})", "[REDACTED_API_KEY]", str(e))
            return jsonify({
                "intent": "ai_error",
                "response": f"OpenAI API Notice: {safe_err}",
                "action_taken": False,
            })

    # 6. Math Calculation
    math_match = re.match(r"^(?:calculate|compute|what is|solve)?\s*([\d\.\s\+\-\*\/\(\)%x×÷]+)\??$", cleaned, re.IGNORECASE)
    if math_match and any(op in math_match.group(1) for op in ["+", "-", "*", "/", "x", "×", "÷"]):
        val = _safe_eval_math(math_match.group(1))
        if val is not None:
            return jsonify({
                "intent": "calculation",
                "response": f"The result is {val}.",
                "action_taken": False,
            })

    # 7. Jokes
    if re.search(r"\b(joke|make me laugh|funny)\b", cleaned, re.IGNORECASE):
        return jsonify({
            "intent": "entertainment",
            "response": random.choice(JOKES),
            "action_taken": False,
        })

    # 8. Greetings & Identity
    if re.search(r"^(?:hello|hi|hey|greetings|good morning|good afternoon|good evening)\b", cleaned, re.IGNORECASE):
        return jsonify({
            "intent": "greeting",
            "response": "Good day, sir. I am J.A.R.V.I.S., your AI assistant. How may I be of service?",
            "action_taken": False,
        })

    if re.search(r"\b(how are you|how's it going)\b", cleaned, re.IGNORECASE):
        return jsonify({
            "intent": "conversation",
            "response": "All systems are operating at peak efficiency, sir. Thank you for asking. What can I help you with?",
            "action_taken": False,
        })

    if re.search(r"\b(who are you|what are you|what can you do|help)\b", cleaned, re.IGNORECASE):
        return jsonify({
            "intent": "capabilities",
            "response": (
                "I am J.A.R.V.I.S. I can open websites like YouTube, Google, and GitHub, "
                "run web searches, perform calculations, answer knowledge questions, and hold full "
                "GPT conversations when you connect an OpenAI API key."
            ),
            "action_taken": False,
        })

    # 9. Built-in Knowledge Base & Wikipedia + Multilingual Translation Fallback
    clean_topic, target_lang = _extract_language_and_topic(cleaned)
    lower_topic = clean_topic.lower()

    answer = None
    for key, val in KNOWLEDGE_BASE.items():
        if key in lower_topic or key in cleaned.lower():
            answer = val
            break

    if not answer:
        answer = _fetch_wikipedia_summary(clean_topic or cleaned)

    if answer:
        if target_lang:
            translated = _translate_text(answer, target_lang)
            if translated != answer:
                answer = f"{translated}\n\n_(English: {answer})_"
        return jsonify({
            "intent": "knowledge",
            "response": answer,
            "action_taken": False,
        })

    return jsonify({
        "intent": "assistant_notice",
        "response": (
            f"I could not find a verified summary for '{cleaned}' while running without an OpenAI API key. "
            "Configure `OPENAI_API_KEY` in the backend environment for full open-ended AI reasoning, "
            "or try asking a specific topic like 'What is data explain me in Tamil' or 'Open YouTube'."
        ),
        "action_taken": False,
    })


if __name__ == "__main__":
    app.run(port=8082)
