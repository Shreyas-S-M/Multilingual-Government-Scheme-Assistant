"""
Regression tests for reliable hybrid scheme retrieval, state/demographic boundaries,
named scheme lookup, and multi-turn query drift prevention.
"""
import pytest
from fastapi.testclient import TestClient
from backend.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_health_reports_all_111_indexed_schemes(client):
    res = client.get("/api/v1/health").json()
    assert res["status"] == "healthy"
    assert res["components"]["vector_search"]["indexed_records"] >= 111


def test_senior_citizen_pension_retrieval_karnataka(client):
    res = client.post(
        "/api/v1/chat",
        json={
            "message": "I am a 65 year old senior citizen in Karnataka looking for pension",
            "language": "en",
        },
    ).json()
    ids = [s["scheme_id"] for s in res["recommended_schemes"]]
    assert "karnataka-sandhya-suraksha" in ids[:3]
    assert "pm-mudra-yojana" not in ids
    assert "stand-up-india" not in ids


def test_student_scholarship_retrieval_karnataka(client):
    res = client.post(
        "/api/v1/chat",
        json={
            "message": "I am a 20 year old college student in Karnataka with 1 lakh income",
            "language": "en",
        },
    ).json()
    ids = [s["scheme_id"] for s in res["recommended_schemes"]]
    assert "central-sector-scholarship" in ids or "national-means-cum-merit" in ids
    assert "arundhati-karnataka" not in ids


def test_woman_bpl_karnataka_excludes_tamil_nadu_and_student_noise(client):
    res = client.post(
        "/api/v1/chat",
        json={
            "message": "I am a 30 year old woman in Karnataka with BPL card",
            "language": "en",
        },
    ).json()
    ids = [s["scheme_id"] for s in res["recommended_schemes"]]
    assert "gruha-lakshmi-karnataka" in ids
    assert "shakti-scheme-karnataka" in ids
    assert "anna-bhagya-karnataka" in ids
    assert "free-bus-travel-women-tamil-nadu" not in ids


def test_named_scheme_lookup_ranks_first(client):
    res = client.post(
        "/api/v1/chat",
        json={"message": "Tell me about Gruha Lakshmi", "language": "en"},
    ).json()
    assert res["recommended_schemes"][0]["scheme_id"] == "gruha-lakshmi-karnataka"


def test_kerala_scheme_retrieval_works_past_100_limit(client):
    res = client.post(
        "/api/v1/chat",
        json={
            "message": "I am a 25 year old unmarried woman in Kerala looking for pension",
            "language": "en",
        },
    ).json()
    ids = [s["scheme_id"] for s in res["recommended_schemes"]]
    assert any(sid.endswith("-kerala") for sid in ids)


def test_multiturn_intake_preserves_original_intent(client):
    cid = "test-multiturn-reliability-suite"
    client.post("/api/v1/chat/reset", json={"conversation_id": cid})
    r1 = client.post(
        "/api/v1/chat",
        json={
            "message": "I am a 65 year old senior citizen looking for pension",
            "conversation_id": cid,
            "language": "en",
        },
    ).json()
    profile = r1["updated_profile"]
    profile.update(
        {
            "state": "Karnataka",
            "residence_type": "rural",
            "annual_income": 40000.0,
            "gender": "male",
            "social_category": "general",
            "has_bpl_card": True,
            "land_ownership_ha": 0,
        }
    )
    r2 = client.post(
        "/api/v1/chat",
        json={
            "message": "no",
            "conversation_id": cid,
            "language": "en",
            "current_profile": profile,
        },
    ).json()
    ids = [s["scheme_id"] for s in r2["recommended_schemes"]]
    assert "karnataka-sandhya-suraksha" in ids[:3]
    assert "indira-gandhi-national-old-age-pension" in ids[:3]
    client.post("/api/v1/chat/reset", json={"conversation_id": cid})
