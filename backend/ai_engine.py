"""
JARVIS AI Engine
Integrates OpenAI API for intelligent conversation, context management, and reasoning.
"""

import re
from typing import List, Dict, Any, Optional
import openai
from utils.logger import logger
from utils.config import config, sanitize_api_key, validate_api_key
from database.db_manager import db

JARVIS_SYSTEM_PROMPT = """You are JARVIS, an advanced, highly intelligent desktop AI assistant.
Your characteristics:
1. Tone: Refined, polite, confident, concise, and helpful (inspired by J.A.R.V.I.S.).
2. When answering voice commands: Keep explanations clear, well-structured, and directly to the point.
3. When providing code or technical explanations: Format neatly with clean markdown and concise guidance.
4. Always prioritize user safety and accuracy.
5. If the user asks about system state or desktop actions, acknowledge the action clearly.
"""

_KEY_REDACTION_RE = re.compile(r"(sk-[a-zA-Z0-9_\-]{8,})|(Bearer\s+[a-zA-Z0-9_\-\.]{8,})", re.IGNORECASE)


def _redact_secrets(text: str) -> str:
    """Removes any accidental API key or bearer token from error strings."""
    return _KEY_REDACTION_RE.sub("[REDACTED_API_KEY]", text or "")


class AIEngine:
    """Manages LLM completions, conversation memory, and API status."""

    def __init__(self):
        self._client: Optional[openai.OpenAI] = None
        self._init_client()

    def _init_client(self):
        """Initializes OpenAI client if key is configured and valid."""
        is_valid, _, _ = config.get_api_key_validation()
        if is_valid:
            try:
                clean_key = sanitize_api_key(config.openai_api_key)
                self._client = openai.OpenAI(api_key=clean_key)
                logger.info("OpenAI client initialized.")
            except Exception as e:
                logger.error(f"Failed to initialize OpenAI client: {_redact_secrets(str(e))}")
                self._client = None
        else:
            self._client = None

    def refresh_client(self):
        """Re-initializes client after API key change in settings."""
        self._init_client()

    def test_connection(self, api_key: Optional[str] = None, model: Optional[str] = None) -> Dict[str, Any]:
        """Tests the OpenAI API connection and returns structured status."""
        key_to_test = sanitize_api_key(api_key if api_key is not None else config.openai_api_key)
        model_to_test = (model if model is not None else config.openai_model).strip() or "gpt-4.1-mini"

        is_valid, code, validation_msg = validate_api_key(key_to_test)
        if not is_valid:
            return {
                "success": False,
                "code": code,
                "message": validation_msg,
            }

        try:
            client = openai.OpenAI(api_key=key_to_test)
            # Minimal test request using the configured model
            client.chat.completions.create(
                model=model_to_test,
                messages=[{"role": "user", "content": "Ping"}],
                max_tokens=5,
            )
            return {
                "success": True,
                "code": "connected",
                "message": f"API Connected Successfully ({model_to_test}).",
            }
        except openai.AuthenticationError:
            return {
                "success": False,
                "code": "invalid_key",
                "message": "Invalid API Key: OpenAI rejected the API key (HTTP 401).",
            }
        except openai.PermissionDeniedError:
            return {
                "success": False,
                "code": "permission_denied",
                "message": "API Permission Error: Your key lacks permission for this model or organization (HTTP 403).",
            }
        except openai.RateLimitError:
            return {
                "success": False,
                "code": "rate_limit",
                "message": "API Rate Limit Reached: Quota exceeded or rate limit hit (HTTP 429).",
            }
        except (openai.APIConnectionError, openai.APITimeoutError):
            return {
                "success": False,
                "code": "connection_failed",
                "message": "Internet Connection Failed: Unable to reach OpenAI servers.",
            }
        except openai.InternalServerError:
            return {
                "success": False,
                "code": "service_unavailable",
                "message": "OpenAI Service Temporarily Unavailable (HTTP 5xx).",
            }
        except openai.APIStatusError as e:
            if getattr(e, "status_code", 0) >= 500:
                return {
                    "success": False,
                    "code": "service_unavailable",
                    "message": "OpenAI Service Temporarily Unavailable.",
                }
            return {
                "success": False,
                "code": "api_error",
                "message": f"OpenAI API Error ({getattr(e, 'status_code', 'unknown')}): {_redact_secrets(str(e))}",
            }
        except Exception as e:
            return {
                "success": False,
                "code": "unknown_error",
                "message": f"Connection error: {_redact_secrets(str(e))}",
            }

    def generate_response(self, user_message: str, conversation_id: Optional[str] = None) -> str:
        """Generates an intelligent response using OpenAI API, maintaining conversation context."""
        is_valid, code, validation_msg = config.get_api_key_validation()
        if not is_valid:
            if code == "url_detected":
                return (
                    "API Key Appears to Be a URL. Please replace the URL in Settings or .env "
                    "with your actual OpenAI secret key (starting with 'sk-')."
                )
            if code == "malformed":
                return (
                    "Invalid API Key format detected. Please verify your OpenAI secret key "
                    "(starts with 'sk-', no spaces) in Settings or .env."
                )
            return (
                "API Key Missing. I am running in local offline mode because an OpenAI API key is not configured. "
                "You can still open applications, websites, check system status, and control desktop automation. "
                "To enable OpenAI conversational intelligence, enter your OpenAI API key in Settings or .env."
            )

        if not self._client:
            self._init_client()
            if not self._client:
                return "AI engine could not initialize. Please verify your OpenAI API key in Settings."

        # Build message history
        messages: List[Dict[str, str]] = [
            {"role": "system", "content": JARVIS_SYSTEM_PROMPT}
        ]

        if conversation_id:
            recent_msgs = db.get_conversation_messages(conversation_id, limit=8)
            for msg in recent_msgs:
                role = "assistant" if msg["sender"] == "jarvis" else "user"
                messages.append({"role": role, "content": msg["content"]})

        # Append current user prompt
        messages.append({"role": "user", "content": user_message})

        try:
            response = self._client.chat.completions.create(
                model=config.openai_model,
                messages=messages,
                temperature=config.temperature,
                max_tokens=config.max_tokens,
            )
            reply = response.choices[0].message.content.strip()
            return reply

        except openai.AuthenticationError:
            logger.error("OpenAI Authentication error (401).")
            return "Invalid API Key: OpenAI rejected the configured API key (HTTP 401). Please update it in Settings."
        except openai.PermissionDeniedError:
            logger.error("OpenAI Permission denied (403).")
            return "API Permission Error: Your OpenAI key does not have access to the selected model."
        except openai.RateLimitError:
            logger.error("OpenAI Rate limit exceeded (429).")
            return "API Rate Limit Reached. Please check your OpenAI plan quota or try again shortly."
        except (openai.APIConnectionError, openai.APITimeoutError) as e:
            logger.error(f"OpenAI Connection error: {_redact_secrets(str(e))}")
            return "Internet Connection Failed: Unable to connect to OpenAI servers."
        except openai.InternalServerError:
            logger.error("OpenAI Internal Server Error (5xx).")
            return "OpenAI Service Temporarily Unavailable. Please try again in a moment."
        except Exception as e:
            logger.error(f"AI generation failed: {_redact_secrets(str(e))}")
            return f"An unexpected error occurred while communicating with OpenAI: {_redact_secrets(str(e))}"


# Global AI Engine instance
ai_engine = AIEngine()
