"""Deterministic Bitey Core fallback and bounded diagnostic guard."""
from __future__ import annotations
from typing import Any, Dict
import unicodedata
import re


def _text(value: Any) -> str:
    return str(value or "").strip().lower()


def _history_text(context: Dict[str, Any]) -> str:
    history = context.get("history") or []
    parts = []
    if isinstance(history, list):
        for item in history[-12:]:
            if isinstance(item, dict):
                role = _text(item.get("role") or item.get("sender_type"))
                content = _text(item.get("content") or item.get("message") or item.get("text") or item.get("message_content") or item.get("ai_response"))
                if content:
                    parts.append(f"{role}: {content}")
            else:
                parts.append(_text(item))
    return " ".join(p for p in parts if p)


def _user_history_text(context: Dict[str, Any]) -> str:
    history = context.get("history") or []
    parts = []
    if isinstance(history, list):
        for item in history[-12:]:
            if not isinstance(item, dict):
                continue
            role = _text(item.get("role") or item.get("sender_type"))
            if role in {"user", "customer"}:
                content = _text(item.get("content") or item.get("message") or item.get("text") or item.get("message_content"))
                if content:
                    parts.append(content)
    return " ".join(parts)


def _active_problem(context: Dict[str, Any]) -> Dict[str, Any]:
    state = context.get("contextual_state") or {}
    problem = context.get("conversation_problem") or {}
    merged = dict(problem) if isinstance(problem, dict) else {}
    for key, value in state.items():
        if value not in (None, "", [], {}):
            merged[key] = value
    history = _history_text(context)
    if history:
        merged["history_text"] = history
    return merged


def _business_context_relevant(message: str, context: Dict[str, Any]) -> bool:
    m = _text(message)
    markers = ("bitefix", "empresa", "servicio", "presupuesto", "cotización", "cotizacion", "ticket", "cliente", "técnico", "tecnico", "reparar", "reparación", "reparacion", "consertar", "conserto", "instalar", "impresora", "impresoras", "impressora", "impressoras", "printer", "printers", "computadora", "computador", "ordenador", "pc", "laptop", "notebook", "celular", "móvil", "movil", "cctv", "cámara", "camara", "wifi", "red")
    return any(marker in m for marker in markers) or bool(_active_problem(context).get("active_problem"))


def _has_printer_service(context: Dict[str, Any]) -> bool:
    """Check only the supplied tenant service catalog; never infer availability."""
    business = context.get("business_context") if isinstance(context.get("business_context"), dict) else {}
    services = context.get("services") or business.get("services") or []
    terms = ("impresora", "impressora", "printer", "printing")
    for service in services if isinstance(services, list) else []:
        if isinstance(service, dict):
            searchable = " ".join(
                str(service.get(key) or "")
                for key in ("name", "title", "service_name", "description", "category", "slug")
            ).casefold()
        else:
            searchable = str(service or "").casefold()
        if any(term in searchable for term in terms):
            return True
    return False


def _known_no_power(problem: Dict[str, Any], message: str) -> bool:
    combined = " ".join([
        _text(message),
        _text(problem.get("active_problem")),
        _text(problem.get("category")),
        _text(problem.get("device")),
        _text(problem.get("device_kind")),
        _text(problem.get("history_text")),
    ])
    entities = problem.get("entities") if isinstance(problem.get("entities"), dict) else {}
    combined += " " + " ".join(_text(v) for v in entities.values() if isinstance(v, (str, int)))
    no_power = any(x in combined for x in ("no enciende", "no prende", "no arranca", "no inicia"))
    pc = any(x in combined for x in ("pc", "computadora", "ordenador", "desktop", "escritorio", "computer"))
    return no_power and pc


def _user_power_facts(context: Dict[str, Any]) -> tuple[bool, bool, bool, bool]:
    """Return confirmed light/no-light and noise/no-noise facts from user turns only."""
    user_text = _user_history_text(context)
    light_yes = any(x in user_text for x in (
        "se enciende una luz", "se enciende la luz", "se prende una luz", "se prende la luz",
        "hay una luz", "hay luz", "una luz encendida", "luz encendida", "led encendido",
    ))
    light_no = any(x in user_text for x in (
        "ninguna luz", "sin ninguna luz", "sin luz", "no hay luz", "no prende ninguna luz",
        "no enciende ninguna luz", "no se enciende ninguna luz", "no se prende ninguna luz",
    ))
    noise_yes = any(x in user_text for x in (
        "se escucha un ruido", "escucho un ruido", "hay ruido", "hace ruido", "se escucha ruido",
        "se oye un ruido", "oigo un ruido", "se escucha un sonido", "hay sonido",
    ))
    noise_no = any(x in user_text for x in (
        "ningún ruido", "ningun ruido", "sin ruido", "no hace ruido", "no hace ningún ruido",
        "no hace ningun ruido", "no se escucha ningún ruido", "no se escucha ningun ruido",
        "no escucho ningún ruido", "no escucho ningun ruido", "no se escucha ruido",
    ))
    return light_yes, light_no, noise_yes, noise_no


def bounded_diagnostic_answer(message: str, *, language: str = "es", context: Dict[str, Any] | None = None) -> Dict[str, Any] | None:
    """Return a safe deterministic diagnostic step when the state is unambiguous."""
    context = context or {}
    problem = _active_problem(context)
    if not _known_no_power(problem, message):
        return None
    light_yes, light_no, noise_yes, noise_no = _user_power_facts(context)
    lang = _text(language) or "es"

    # Never infer facts from Bitey's own previous questions or answers.
    if lang.startswith("pt"):
        if not (light_yes or light_no):
            answer = "Entendido. Já sabemos que é um computador de mesa e que ele não liga. Não vou assumir se há luzes ou ruídos. Ao pressionar o botão de ligar, alguma luz acende?"
        elif not (noise_yes or noise_no):
            light_state = "há uma luz indicadora acesa" if light_yes else "não há luzes indicadoras"
            answer = f"Entendido. Já confirmamos que {light_state}. Sem assumir outros sintomas: ao pressionar o botão de ligar, você ouve algum ruído, como ventilador ou clique?"
        elif light_yes and noise_no:
            answer = "Entendido. Já confirmamos que há uma luz indicadora, mas nenhum ruído e nenhum ventilador gira. O cabo de alimentação está firmemente conectado à PC e à tomada? Se puder, teste outra tomada. Não abra a fonte de alimentação."
        elif light_no and noise_no:
            answer = "Entendido. Já confirmamos que não há luzes, não há ruído e nenhum ventilador gira. O cabo de alimentação está firmemente conectado à PC e à tomada? Se puder, teste outra tomada. Não abra a fonte de alimentação."
        else:
            answer = "Entendido. Já temos os sintomas básicos confirmados. O cabo de alimentação está firmemente conectado à PC e à tomada? Se puder, teste outra tomada. Não abra a fonte de alimentação."
    elif lang.startswith("en"):
        if not (light_yes or light_no):
            answer = "Understood. We know it is a desktop PC and that it does not turn on. I will not assume whether there are lights or sounds. When you press the power button, does any light come on?"
        elif not (noise_yes or noise_no):
            light_state = "there is an indicator light on" if light_yes else "there are no indicator lights"
            answer = f"Understood. We have confirmed that {light_state}. Without assuming other symptoms: when you press the power button, do you hear any sound, such as a fan or click?"
        elif light_yes and noise_no:
            answer = "Understood. We have confirmed an indicator light, but no sound and no fan movement. Is the power cable firmly connected to the PC and the outlet? If possible, test another outlet. Do not open the power supply."
        elif light_no and noise_no:
            answer = "Understood. We have confirmed no lights, no sound and no fan movement. Is the power cable firmly connected to the PC and the outlet? If possible, test another outlet. Do not open the power supply."
        else:
            answer = "Understood. We have confirmed the basic symptoms. Is the power cable firmly connected to the PC and the outlet? If possible, test another outlet. Do not open the power supply."
    else:
        if not (light_yes or light_no):
            answer = "Entendido. Ya sabemos que es una PC de escritorio y que no enciende. No voy a asumir si hay luces o ruidos. Al presionar el botón de encendido, ¿se enciende alguna luz?"
        elif not (noise_yes or noise_no):
            light_state = "hay una luz indicadora encendida" if light_yes else "no hay luces indicadoras"
            answer = f"Entendido. Ya confirmamos que {light_state}. Sin asumir otros síntomas: al presionar el botón de encendido, ¿escuchas algún ruido, como un ventilador o un clic?"
        elif light_yes and noise_no:
            answer = "Entendido. Ya confirmamos que hay una luz indicadora, pero no hay ruido y ningún ventilador gira. ¿El cable de alimentación está firmemente conectado a la PC y al tomacorriente? Si puedes, prueba otro tomacorriente. No abras todavía la fuente de alimentación."
        elif light_no and noise_no:
            answer = "Entendido. Ya confirmamos que no hay luces, no hay ruido y ningún ventilador gira. ¿El cable de alimentación está firmemente conectado a la PC y al tomacorriente? Si puedes, prueba otro tomacorriente. No abras todavía la fuente de alimentación."
        else:
            answer = "Entendido. Ya tenemos confirmados los síntomas básicos. ¿El cable de alimentación está firmemente conectado a la PC y al tomacorriente? Si puedes, prueba otro tomacorriente. No abras todavía la fuente de alimentación."
    return {"answer": answer, "provider": "bitey-core-diagnostic-guard", "mode": "bounded_diagnostic", "business_context_applied": _business_context_relevant(message, context)}


def fallback_answer(message: str, *, language: str = "es", context: Dict[str, Any] | None = None) -> Dict[str, Any] | None:
    """Last-resort local reasoning. External AI remains authoritative when usable."""
    context = context or {}
    bounded = bounded_diagnostic_answer(message, language=language, context=context)
    if bounded:
        return bounded
    problem = _active_problem(context)
    lang = _text(language) or "es"
    # Basic, low-risk general-knowledge questions must remain answerable even
    # when every external model is unavailable. Keep this allow-listed and
    # deterministic instead of turning a known fact into a confidence error.
    # Normalize accents and punctuation so natural Spanish questions such as
    # "¿Qué es una computadora?" hit the local knowledge path reliably.
    normalized_question = unicodedata.normalize("NFKD", _text(message))
    normalized_question = "".join(ch for ch in normalized_question if not unicodedata.combining(ch))
    normalized_question = re.sub(r"[^a-z0-9\s]", " ", normalized_question)
    normalized_question = " ".join(normalized_question.split())
    computer_question = bool(re.match(
        r"^(?:(?:y )?para que sirve|que es|que significa|define|explica|what is|what are|o que e|para que serve)\s+(?:(?:una?|el|la|um|uma|the|a|an)\s+)?(?:computadora|computador|ordenador|pc|computer)(?:\b|$)",
        normalized_question,
    ))
    if computer_question:
        if lang.startswith("pt"):
            answer = "Um computador é um dispositivo eletrônico que recebe dados, processa informações seguindo instruções de programas, armazena dados e apresenta resultados. Ele pode ser usado para estudar, trabalhar, navegar na internet, criar documentos e executar aplicativos."
        elif lang.startswith("en"):
            answer = "A computer is an electronic device that receives data, processes it according to program instructions, stores information, and produces results. It can be used for studying, working, browsing the internet, creating documents, and running applications."
        else:
            answer = "Una computadora es un dispositivo electrónico que recibe datos, los procesa siguiendo instrucciones de programas, almacena información y presenta resultados. Sirve, por ejemplo, para estudiar, trabajar, navegar por internet, crear documentos y ejecutar aplicaciones."
        return {"answer": answer, "provider": "bitey-core-local", "mode": "basic_knowledge_fallback", "business_context_applied": False}

    # Do not answer a service question with the generic greeting when external AI
    # is unavailable. Be transparent about unconfirmed service availability.
    message_lower = _text(message)
    printer_question = (
        any(term in message_lower for term in ("impresora", "impresoras", "impressora", "impressoras", "printer", "printers"))
        and any(term in message_lower for term in (
            "arregl", "arrgl", "repar", "servicio", "hacen", "tienen", "ofrecen",
            "pueden", "atienden", "trabajan", "disponible", "cuesta", "precio", "?"
        ))
    )
    if printer_question:
        service_confirmed = _has_printer_service(context)
        if lang.startswith("pt"):
            answer = (
                "Sim. A BiteFixes oferece reparo e manutenção de impressoras. Para orientar você corretamente, qual é a marca, o modelo e o problema ou código de erro apresentado?"
                if service_confirmed else
                "Posso orientar você com suporte técnico para impressoras, mas não tenho confirmação de que a BiteFixes ofereça reparo. Qual é a marca e o modelo, e qual problema ela apresenta?"
            )
        elif lang.startswith("en"):
            answer = (
                "Yes. BiteFixes offers printer repair and maintenance. To guide you correctly, what are the brand, model, and problem or error code?"
                if service_confirmed else
                "I can help troubleshoot printer issues, but I can't confirm that BiteFixes currently offers printer repairs. What are the brand and model, and what problem are you experiencing?"
            )
        else:
            answer = (
                "Sí. BiteFixes ofrece reparación y mantenimiento de impresoras. Para orientarte correctamente, ¿qué marca, modelo y problema o código de error presenta?"
                if service_confirmed else
                "Puedo orientarte con soporte técnico de impresoras, pero no tengo confirmado que BiteFixes ofrezca reparación de impresoras. ¿Qué marca y modelo tienes y qué problema presenta?"
            )
        return {"answer": answer, "provider": "bitey-core-local", "mode": "service_availability_fallback", "business_context_applied": True}


    if problem.get("active_problem") or problem.get("category") or problem.get("history_text"):
        if lang.startswith("pt"):
            answer = "Vou manter o contexto já identificado e continuar sem reiniciar a conversa. Qual é o próximo detalhe ou sintoma que você quer verificar?"
        elif lang.startswith("en"):
            answer = "I'll keep the context already established and continue without restarting the conversation. What is the next detail or symptom you want to check?"
        else:
            answer = "Mantendré el contexto ya establecido y continuaré sin reiniciar la conversación. ¿Cuál es el próximo detalle o síntoma que quieres comprobar?"
        return {"answer": answer, "provider": "bitey-core-local", "mode": "continuity_fallback", "business_context_applied": _business_context_relevant(message, context)}

    # External channels such as Telegram must never become silent when the
    # external AI council is temporarily unavailable. Only actual greetings
    # should receive a greeting; other messages must not be reset to hello.
    if not problem.get("active_problem"):
        is_greeting = bool(__import__("re").fullmatch(
            r"\s*(?:(?:hola|hello|hi|hey|oi|olá|ola|buenas(?:\s+(?:tardes|noches|días|dias))?|buenos\s+(?:días|dias|días|dias)|bom dia|boa tarde|boa noite)(?:\s+bitey)?[!.?\s]*)",
            message_lower,
            flags=__import__("re").I,
        ))
        if is_greeting:
            if lang.startswith("pt"):
                answer = "Olá! Sou a Bitey, assistente de IA da BiteFixes. Estou aqui. Como posso ajudar?"
            elif lang.startswith("en"):
                answer = "Hello! I'm Bitey, the BiteFixes AI assistant. I'm here. How can I help?"
            else:
                answer = "¡Hola! Soy Bitey, la asistente de IA de BiteFixes. Estoy aquí. ¿Cómo puedo ayudarte?"
            mode = "general_conversation_fallback"
        elif lang.startswith("pt"):
            answer = "Não consegui responder com segurança à sua consulta agora. Pode reformular a pergunta ou dizer qual serviço ou problema precisa resolver?"
            mode = "non_greeting_fallback"
        elif lang.startswith("en"):
            answer = "I couldn't answer your question reliably right now. Could you rephrase it or tell me which service or problem you need help with?"
            mode = "non_greeting_fallback"
        else:
            answer = "No pude responder con suficiente certeza a tu consulta en este momento. ¿Puedes reformularla o decirme qué servicio o problema necesitas resolver?"
            mode = "non_greeting_fallback"
        return {"answer": answer, "provider": "bitey-core-local", "mode": mode, "business_context_applied": _business_context_relevant(message, context)}

    return None
