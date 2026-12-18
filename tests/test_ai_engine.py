import pytest
from backend.ai_engine import ai_engine
from utils.config import config, sanitize_api_key, validate_api_key


def test_sanitize_api_key():
    assert sanitize_api_key('  "sk-test1234567890abcdef"\n\r  ') == "sk-test1234567890abcdef"
    assert sanitize_api_key("  'sk-proj-abc1234567890xyz'\n") == "sk-proj-abc1234567890xyz"
    assert sanitize_api_key(None) == ""


def test_validate_api_key_rejects_url():
    ok, code, msg = validate_api_key("https://platform.openai.com/chat/edit?models=gpt")
    assert ok is False
    assert code == "url_detected"
    assert "URL" in msg

    ok2, code2, _ = validate_api_key("http://example.com")
    assert ok2 is False
    assert code2 == "url_detected"


def test_validate_api_key_rejects_missing_and_malformed():
    ok, code, msg = validate_api_key("")
    assert ok is False
    assert code == "missing"
    assert "Missing" in msg

    ok2, code2, msg2 = validate_api_key("not_a_valid_key")
    assert ok2 is False
    assert code2 == "malformed"
    assert "Invalid API Key" in msg2


def test_ai_engine_offline_fallback():
    old_key = config.openai_api_key
    config.openai_api_key = ""
    try:
        response = ai_engine.generate_response("Explain quantum computing")
        assert "API Key Missing" in response or "local offline mode" in response
    finally:
        config.openai_api_key = old_key


def test_ai_engine_url_key_blocked_before_request():
    old_key = config.openai_api_key
    config.openai_api_key = "https://platform.openai.com/api-keys"
    try:
        status = ai_engine.test_connection()
        assert status["success"] is False
        assert status["code"] == "url_detected"
        assert "URL" in status["message"]

        reply = ai_engine.generate_response("Hello")
        assert "Appears to Be a URL" in reply
    finally:
        config.openai_api_key = old_key


def test_ai_engine_test_connection_no_key():
    old_key = config.openai_api_key
    config.openai_api_key = ""
    try:
        status = ai_engine.test_connection()
        assert status["success"] is False
        assert status["code"] == "missing"
        assert "missing" in status["message"].lower()
    finally:
        config.openai_api_key = old_key


def test_ai_engine_invalid_key_real_api_call():
    """Tests an actually malformed-but-sk-prefixed key against OpenAI (or handles offline cleanly)."""
    fake_sk = "sk-invalidtestkey1234567890abcdef1234"
    status = ai_engine.test_connection(api_key=fake_sk, model="gpt-4.1-mini")
    assert status["success"] is False
    assert status["code"] in ("invalid_key", "connection_failed")
    assert fake_sk not in status["message"]
