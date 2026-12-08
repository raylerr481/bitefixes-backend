"""Regression tests for Bitey chat resilience and Brazilian language defaults."""

from app.services import bitey_gateway as gateway
from app.services.company_service import _include_bitefixes_printer_service


def test_auto_language_defaults_to_brazilian_portuguese():
    assert gateway.resolve_language("Quero consertar meu computador", "auto") == "pt-BR"


def test_auto_language_detects_spanish():
    assert gateway.resolve_language("Hola, necesito reparar mi computadora", "auto") == "es"


def test_explicit_language_preference_wins():
    assert gateway.resolve_language("Hola, necesito ayuda", "pt-BR") == "pt-BR"


def test_printer_service_is_added_only_to_bitefixes_context():
    company = {"id": 1, "name": "BiteFixes"}
    services = _include_bitefixes_printer_service(1, company, None, [])
    assert any(item.get("slug") == "printer-repair-maintenance" for item in services)

    other_company = {"id": 2, "name": "Outra Empresa"}
    other_services = _include_bitefixes_printer_service(2, other_company, None, [])
    assert other_services == []


def test_existing_printer_service_is_not_duplicated():
    company = {"id": 1, "name": "BiteFixes"}
    existing = [{"id": 9, "name": "Reparo de impressoras", "is_active": True}]
    result = _include_bitefixes_printer_service(1, company, None, existing)
    assert result == existing


def test_ai_turn_continues_when_customer_persistence_is_unavailable(monkeypatch):
    captured = {}

    monkeypatch.setattr(gateway, "get_or_create_customer", lambda **kwargs: None)
    monkeypatch.setattr(gateway, "get_or_create_conversation", lambda **kwargs: (_ for _ in ()).throw(AssertionError("DB conversation must not be queried without customer id")))
    monkeypatch.setattr(gateway, "choose_action", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Q-learning must not require persistence")))
    monkeypatch.setattr(gateway, "_website_context", lambda *args, **kwargs: None)

    monkeypatch.setattr(
        gateway,
        "build_problem_state",
        lambda history, message: {},
    )
    monkeypatch.setattr(
        gateway,
        "resolve_context",
        lambda raw_state, message, history: {
            "state": "OPEN",
            "interpretation": {},
            "recent_turns": [],
            "confirmed_facts": [],
            "active_category": None,
            "active_object": None,
            "active_model": None,
            "active_problem": None,
            "active_goal": None,
            "active_location": None,
            "symptoms": [],
            "hypotheses": [],
            "customer_goal": None,
            "confidence": 0.5,
            "is_follow_up": False,
            "website_diagnostic_requested": False,
        },
    )

    def fake_decision(**kwargs):
        captured.update(kwargs)
        return {"action": "conversation", "response": "Resposta inteligente disponível."}

    monkeypatch.setattr(gateway, "ai_first_decision", fake_decision)

    result = gateway._try_external_ai(
        company_id=1,
        message="Explique como funciona uma impressora laser",
        channel="website",
        phone="",
        email="",
        customer_name="Visitante",
        last_name="",
        conversation_id="web-session-1",
        language="pt-BR",
        preferred_contact_channel=None,
    )

    assert result["response"] == "Resposta inteligente disponível."
    assert captured["customer"]["id"] is None
    assert result["customer_id"] is None
    assert result["continuity_available"] is False
    assert result["learning_status"]["linked"] is False



def test_portuguese_printer_question_is_business_relevant():
    from app.services.decision_engine_v29 import _business_context_relevant

    assert _business_context_relevant("Vocês consertam impressoras?", {}, {}, {})


def test_portuguese_printer_fallback_uses_authoritative_service_catalog():
    from app.ai.bitey_core_fallback import fallback_answer

    result = fallback_answer(
        "Vocês consertam impressoras?",
        language="pt-BR",
        context={"services": [{"name": "Printer repair and maintenance"}]},
    )
    assert result is not None
    assert "oferece reparo e manutenção" in result["answer"]
    assert "não tenho confirmação" not in result["answer"]


def test_portuguese_printer_fallback_does_not_invent_service_availability():
    from app.ai.bitey_core_fallback import fallback_answer

    result = fallback_answer("Vocês consertam impressoras?", language="pt-BR")
    assert result is not None
    assert "não tenho confirmação" in result["answer"]
