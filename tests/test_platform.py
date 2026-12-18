import pytest
from fastapi.testclient import TestClient

from backend.fastapi_app import app
from backend.rag_engine import rag_engine
from backend.web_search import search_web_sources

client = TestClient(app)


def test_auth_register_login_and_isolation():
    import uuid
    u1 = f"alice_{uuid.uuid4().hex[:6]}"
    u2 = f"bob_{uuid.uuid4().hex[:6]}"

    r1 = client.post("/api/auth/register", json={"username": u1, "password": "Password123!"})
    assert r1.status_code == 200
    tok1 = r1.json()["token"]

    r2 = client.post("/api/auth/register", json={"username": u2, "password": "Password123!"})
    assert r2.status_code == 200
    tok2 = r2.json()["token"]

    # Bad password rejected
    bad = client.post("/api/auth/login", json={"username": u1, "password": "WrongPassword"})
    assert bad.status_code == 401

    # Alice creates a conversation
    c1 = client.post("/api/conversations", headers={"Authorization": f"Bearer {tok1}"})
    assert c1.status_code == 200
    conv_id = c1.json()["id"]

    # Bob cannot access Alice's conversation
    bob_get = client.get(f"/api/conversations/{conv_id}", headers={"Authorization": f"Bearer {tok2}"})
    assert bob_get.status_code == 403

    bob_del = client.delete(f"/api/conversations/{conv_id}", headers={"Authorization": f"Bearer {tok2}"})
    assert bob_del.status_code == 404

    # Alice can delete her own conversation
    alice_del = client.delete(f"/api/conversations/{conv_id}", headers={"Authorization": f"Bearer {tok1}"})
    assert alice_del.status_code == 200


def test_rag_document_upload_retrieval_and_isolation():
    import uuid
    u1 = f"docuser1_{uuid.uuid4().hex[:6]}"
    u2 = f"docuser2_{uuid.uuid4().hex[:6]}"
    tok1 = client.post("/api/auth/register", json={"username": u1, "password": "Password123!"}).json()["token"]
    tok2 = client.post("/api/auth/register", json={"username": u2, "password": "Password123!"}).json()["token"]

    sample_text = (
        "Experiment 4: Ohm's Law verification.\n"
        "Experiment 5: Determination of gravitational acceleration g using a simple pendulum. "
        "The time period T = 2 * pi * sqrt(L / g).\n"
    ).encode("utf-8")

    up = client.post(
        "/api/documents/upload",
        headers={"Authorization": f"Bearer {tok1}"},
        files={"file": ("physics_lab.txt", sample_text, "text/plain")},
    )
    assert up.status_code == 200
    doc_id = up.json()["document"]["document_id"]

    # User 1 sees the document; User 2 does not
    docs1 = client.get("/api/documents", headers={"Authorization": f"Bearer {tok1}"}).json()["documents"]
    docs2 = client.get("/api/documents", headers={"Authorization": f"Bearer {tok2}"}).json()["documents"]
    assert any(d["id"] == doc_id for d in docs1)
    assert not any(d["id"] == doc_id for d in docs2)

    # Retrieval accuracy
    user1_id = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok1}"}).json()["user"]["id"]
    user2_id = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok2}"}).json()["user"]["id"]

    hits1 = rag_engine.retrieve(user1_id, "Explain experiment number 5 pendulum")
    hits2 = rag_engine.retrieve(user2_id, "Explain experiment number 5 pendulum")
    assert len(hits1) >= 1
    assert "pendulum" in hits1[0]["content"].lower()
    assert len(hits2) == 0

    # Unsupported extension rejected
    bad_up = client.post(
        "/api/documents/upload",
        headers={"Authorization": f"Bearer {tok1}"},
        files={"file": ("malware.exe", b"MZ", "application/octet-stream")},
    )
    assert bad_up.status_code == 400


def test_user_preferences_memory():
    import uuid
    u = f"mem_{uuid.uuid4().hex[:6]}"
    tok = client.post("/api/auth/register", json={"username": u, "password": "Password123!"}).json()["token"]

    put_res = client.put(
        "/api/memory/preferences",
        headers={"Authorization": f"Bearer {tok}"},
        json={"preferred_language": "Tamil", "explanation_style": "detailed", "interests": "Python, AI"},
    )
    assert put_res.status_code == 200
    prefs = put_res.json()["preferences"]
    assert prefs["preferred_language"] == "Tamil"
    assert prefs["explanation_style"] == "detailed"


def test_streaming_chat_and_ai_status():
    st = client.get("/api/ai/status")
    assert st.status_code == 200
    assert "configured" in st.json()

    tel = client.get("/api/telemetry")
    assert tel.status_code == 200
    assert tel.json()["status"] == "online"

    res = client.post("/api/chat/stream", json={"message": "What is Python?", "stream_id": "test_s1"})
    assert res.status_code == 200
    assert "data:" in res.text


def test_web_search_live_or_graceful():
    res = search_web_sources("Python programming language", max_results=2)
    assert isinstance(res, dict)
    assert "success" in res
    if res["success"]:
        assert len(res["results"]) >= 1
        assert res["results"][0]["url"].startswith("http")


def test_domain_expert_calculus_medical_and_programming():
    from backend.domain_expert import (
        solve_calculus_or_math,
        solve_engineering_or_medical,
        solve_programming_query,
    )

    d = solve_calculus_or_math("differentiate x^3 + 2*x")
    assert d is not None
    assert "3*x**2 + 2" in d["response"]

    integ = solve_calculus_or_math("integrate x^2 from 0 to 3")
    assert integ is not None
    assert "9" in integ["response"]

    lim = solve_calculus_or_math("limit of sin(x)/x as x approaches 0")
    assert lim is not None
    assert "`1`" in lim["response"]

    eq = solve_calculus_or_math("solve x^2 - 5*x + 6 = 0")
    assert eq is not None
    assert "2" in eq["response"] and "3" in eq["response"]

    bmi = solve_engineering_or_medical("bmi weight 70 height 1.75")
    assert bmi is not None
    assert "22.86" in bmi["response"]

    code = solve_programming_query("write a python program for binary search")
    assert code is not None
    assert "def binary_search" in code["response"]
