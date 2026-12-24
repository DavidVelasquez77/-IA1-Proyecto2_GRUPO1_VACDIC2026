from __future__ import annotations

import asyncio
import os
import time
import uuid
from typing import Any

import jwt
import streamlit as st
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from robotin.agent import create_chat_model, final_text, is_transient_turn, run_turn_with_timeout
from robotin.audit import AuditLogger, sanitize
from robotin.auth import (
    AuthenticatedSession,
    AuthenticationError,
    SessionExpired,
    authenticate_user,
    verify_jwt,
)
from robotin.confirmations import ConfirmationError, PendingActionStore
from robotin.mcp_gateway import (
    CardSnapshot,
    MCPGateway,
    render_resource_uri,
    template_arguments,
)
from robotin.memory import ConversationStore
from robotin.ui import apply_styles, brand, chat_intro, service_card


_PENDING_ACTIONS_KEY = "robotin_pending_actions"


def _audit(settings: Any) -> AuditLogger:
    return AuditLogger(settings.audit_log)


def _reset_user_state() -> None:
    keys = (
        "robotin_session",
        "robotin_snapshot",
        "robotin_snapshot_error",
        "robotin_transcript",
        "robotin_langchain_messages",
        "robotin_trace_events",
        "robotin_pending_context",
        "robotin_action_notice",
        "robotin_action_result",
        "robotin_conversation_id",
        "robotin_memory_identity",
        "robotin_memory_notice",
        "robotin_memory_pending_turn",
        "robotin_memory_context_tainted",
        _PENDING_ACTIONS_KEY,
        "robotin_test_model",
        "robotin_selected_provider",
    )
    for key in keys:
        st.session_state.pop(key, None)


def _logout() -> None:
    session = st.session_state.get("robotin_session")
    if isinstance(session, AuthenticatedSession):
        pending = st.session_state.get(_PENDING_ACTIONS_KEY)
        if isinstance(pending, PendingActionStore):
            pending.discard_session(session.session_id)
        _audit(st.session_state.robotin_settings).write({
            "event": "logout",
            "subject": session.identity.sub,
            "role": session.identity.role,
        })
    _reset_user_state()


def _pending_actions_for_session() -> PendingActionStore:
    pending = st.session_state.get(_PENDING_ACTIONS_KEY)
    if not isinstance(pending, PendingActionStore):
        pending = PendingActionStore(ttl_seconds=120)
        st.session_state[_PENDING_ACTIONS_KEY] = pending
    return pending


def _memory_store(settings: Any) -> ConversationStore:
    store = st.session_state.get("robotin_memory_store")
    if not isinstance(store, ConversationStore):
        store = ConversationStore(
            settings.memory_db_path,
            retention_days=settings.memory_retention_days,
            max_turns=settings.memory_max_turns,
            dataset_id=settings.memory_dataset_id,
        )
        st.session_state.robotin_memory_store = store
    return store


def _restore_memory(settings: Any, session: AuthenticatedSession) -> None:
    identity_key = (session.identity.sub, session.identity.role, session.session_id)
    previous_identity = st.session_state.get("robotin_memory_identity")
    if previous_identity == identity_key:
        return

    # A changed authenticated identity or role starts with only that scope's history.
    if previous_identity is not None:
        pending = st.session_state.get(_PENDING_ACTIONS_KEY)
        if isinstance(pending, PendingActionStore):
            pending.discard_session(previous_identity[2])
        st.session_state.robotin_trace_events = []
        st.session_state.robotin_pending_context = ""
        st.session_state.pop("robotin_action_notice", None)
        st.session_state.pop("robotin_action_result", None)
        st.session_state.pop("robotin_memory_pending_turn", None)
        st.session_state.pop("robotin_snapshot", None)
        st.session_state.pop("robotin_snapshot_error", None)
    st.session_state.robotin_transcript = []
    st.session_state.robotin_langchain_messages = []
    st.session_state.robotin_conversation_id = None
    st.session_state.robotin_memory_identity = identity_key
    st.session_state.robotin_memory_notice = ""
    st.session_state.robotin_memory_context_tainted = False
    try:
        store = _memory_store(settings)
        conversation_id = store.open_for_session(session)
        turns = store.load_turns(session, conversation_id)
        st.session_state.robotin_conversation_id = conversation_id
        for turn in turns:
            st.session_state.robotin_transcript.extend((
                {"role": "user", "content": turn.user_text},
                {"role": "assistant", "content": turn.assistant_text},
            ))
            st.session_state.robotin_langchain_messages.extend((
                HumanMessage(content=turn.user_text),
                AIMessage(content=turn.assistant_text),
            ))
    except Exception:
        # Chat remains usable for this session when persistent storage is unavailable.
        st.session_state.robotin_memory_notice = (
            "El historial guardado no está disponible. Este chat seguirá funcionando "
            "solo durante la sesión actual."
        )


def _login_callback(settings: Any) -> None:
    username = st.session_state.get("robotin_username", "")
    password = st.session_state.get("robotin_password", "")
    try:
        authenticated = authenticate_user(
            settings.auth_dsn,
            username,
            password,
            settings.jwt_secret,
            settings.session_ttl_minutes,
        )
        _reset_user_state()
        st.session_state.robotin_session = authenticated
        st.session_state.robotin_transcript = []
        st.session_state.robotin_langchain_messages = []
        st.session_state.robotin_trace_events = []
        st.session_state.robotin_pending_context = ""
        st.session_state.robotin_login_error = ""
    except AuthenticationError as exc:
        # The exception text is an application-safe message. It contains no DSN or query.
        st.session_state.robotin_login_error = str(exc)
    except Exception:
        st.session_state.robotin_login_error = "No fue posible iniciar sesión con la configuración local."
    finally:
        # Streamlit invokes this callback before rerunning the page.
        st.session_state["robotin_password"] = ""


def _check_session(settings: Any) -> AuthenticatedSession | None:
    session = st.session_state.get("robotin_session")
    if not isinstance(session, AuthenticatedSession):
        return None
    try:
        if time.time() >= session.session_expires_at:
            raise SessionExpired("Sesión vencida")
        try:
            claims = verify_jwt(session.token, settings.jwt_secret)
        except jwt.ExpiredSignatureError:
            session.token = ""
            session.token_expires_at = 0
            session.ensure_token(settings.jwt_secret)
            claims = verify_jwt(session.token, settings.jwt_secret)
        expected = (session.identity.sub, session.identity.role)
        actual = (claims.get("sub"), claims.get("rol"))
        if actual != expected:
            raise SessionExpired("Claims de sesión inválidos")
        if session.identity.role == "cliente" and claims.get("cliente_id") != session.identity.cliente_id:
            raise SessionExpired("Alcance de cliente inválido")
        if session.identity.role == "farmaceutico" and claims.get("sucursal_id") != session.identity.sucursal_id:
            raise SessionExpired("Alcance de sucursal inválido")
        return session
    except Exception:
        pending = st.session_state.get(_PENDING_ACTIONS_KEY)
        if isinstance(pending, PendingActionStore):
            pending.discard_session(session.session_id)
        _reset_user_state()
        st.session_state.robotin_login_error = "La sesión venció o dejó de ser válida. Inicia sesión de nuevo."
        return None


def _append_context(text: str) -> None:
    previous = st.session_state.get("robotin_pending_context", "")
    st.session_state.robotin_pending_context = (previous + "\n\n" + text).strip()
    st.session_state.robotin_memory_context_tainted = True


def _snapshot_for(gateway: MCPGateway, session: AuthenticatedSession) -> dict[str, CardSnapshot]:
    if st.session_state.get("robotin_snapshot") is not None:
        return st.session_state.robotin_snapshot
    try:
        snapshot = asyncio.run(gateway.discover_all(session))
        st.session_state.robotin_snapshot = snapshot
        st.session_state.robotin_snapshot_error = ""
        return snapshot
    except Exception:
        st.session_state.robotin_snapshot_error = "No fue posible actualizar las capacidades MCP."
        return {}


def _template_uri(template: Any) -> str:
    value = getattr(template, "uri_template", None)
    if value is None and isinstance(template, dict):
        value = template.get("uriTemplate", template.get("uri_template", ""))
    return str(value or "")


def _chat_model(settings: Any) -> Any:
    if os.environ.get("ROBOTIN_TEST_MODE") == "1":
        test_model = st.session_state.get("robotin_test_model")
        if test_model is not None:
            return test_model
    provider = st.session_state.get("robotin_selected_provider")
    return create_chat_model(settings, provider=provider)


def _render_model_selector(settings: Any) -> None:
    options = ["ollama"]
    if settings.anthropic_api_key:
        options.insert(0, "claude")
    if settings.groq_api_key:
        options.append("groq")
    preferred = settings.llm_provider if settings.llm_provider in options else "ollama"
    labels = {"claude": "Claude", "ollama": "Ollama", "groq": "Groq"}
    selected = st.selectbox(
        "Modelo de IA", options, index=options.index(preferred),
        format_func=lambda value: labels[value], key="robotin_selected_provider",
    )
    models = {
        "claude": getattr(settings, "anthropic_model", ""),
        "ollama": settings.ollama_model,
        "groq": settings.llm_model,
    }
    st.caption(f"Modelo seleccionado · {models[selected]}")
    if selected == "claude":
        st.caption("Claude procesa la conversación mediante la API de Anthropic.")
    elif selected == "ollama":
        st.caption("Ollama utiliza el servidor configurado por el equipo.")
    if not settings.anthropic_api_key:
        st.caption("Claude requiere una clave API configurada.")


def _render_login(settings: Any) -> None:
    st.subheader("Iniciar sesión")
    st.caption("Accede con tu cuenta de prueba para ver los servicios disponibles para tu rol.")
    if not settings.auth_dsn or not settings.jwt_secret:
        st.error("Falta configurar ROBOTIN_AUTH_DSN o ROBOTIN_JWT_SECRET en el entorno local.")
    with st.form("robotin_login", clear_on_submit=False):
        st.text_input("Usuario", key="robotin_username", autocomplete="username")
        st.text_input("Contraseña", type="password", key="robotin_password", autocomplete="current-password")
        st.form_submit_button(
            "Iniciar sesión",
            on_click=_login_callback,
            args=(settings,),
            disabled=not (settings.auth_dsn and settings.jwt_secret),
            type="primary",
        )
    error = st.session_state.get("robotin_login_error", "")
    if error:
        st.error(error)
    st.caption("¿Necesitas acceso? Utiliza una cuenta de prueba habilitada en Farmacia.")


def _render_server_status(snapshot: dict[str, CardSnapshot], gateway: MCPGateway, session: AuthenticatedSession) -> None:
    with st.sidebar:
        st.subheader("Servicios")
        st.caption("Disponibilidad según tu sesión y rol.")
        if st.button("Actualizar estado", use_container_width=True):
            st.session_state.robotin_snapshot = None
            st.rerun()
        for card, config in gateway.settings.servers.items():
            item = snapshot.get(card)
            status = item.status if item else "sin consultar"
            service_card(card, status)
            if item and item.error_code:
                st.caption(f"Código de error: {item.error_code}")
            if item and item.http_status is not None:
                st.caption(f"Código HTTP: {item.http_status}")
        st.divider()
        _render_model_selector(gateway.settings)
        st.caption(f"Sesión vigente hasta {time.strftime('%H:%M', time.localtime(session.session_expires_at))}")
        if st.button("Cerrar sesión", use_container_width=True):
            _logout()
            st.rerun()


def _render_resources(gateway: MCPGateway, session: AuthenticatedSession, snapshot: dict[str, CardSnapshot]) -> None:
    static_choices = [
        (card, item)
        for card, state in snapshot.items()
        if state.status == "en línea"
        for item in state.capabilities.resources
    ]
    template_choices = [
        (card, item)
        for card, state in snapshot.items()
        if state.status == "en línea"
        for item in state.capabilities.resource_templates
    ]
    prompt_choices = [
        (card, item)
        for card, state in snapshot.items()
        if state.status == "en línea"
        for item in state.capabilities.prompts
    ]

    with st.expander("Recursos y plantillas MCP"):
        if static_choices:
            with st.form("robotin_static_resource"):
                selected_static = st.selectbox(
                    "Recurso permitido",
                    static_choices,
                    format_func=lambda item: f"{item[0]} · {getattr(item[1], 'uri', '')}",
                )
                read_static = st.form_submit_button("Consultar recurso")
            if read_static:
                card, resource = selected_static
                uri = str(getattr(resource, "uri", ""))
                try:
                    result = asyncio.run(gateway.read_resource(session, card, uri))
                    rendered = "\n".join(str(value) for value in result)
                    st.code(rendered)
                    _append_context(f"Recurso MCP {card} · {uri}\n{rendered}")
                    st.success("El contenido quedó disponible como contexto para el siguiente turno.")
                except Exception:
                    st.error("No fue posible consultar ese recurso.")
        else:
            st.caption("No hay recursos autorizados y disponibles en este momento.")

        if template_choices:
            selected_template = st.selectbox(
                "Plantilla de recurso",
                template_choices,
                format_func=lambda item: f"{item[0]} · {_template_uri(item[1])}",
                key="robotin_template_choice",
            )
            card, template = selected_template
            uri_template = _template_uri(template)
            keys = template_arguments(uri_template)
            with st.form("robotin_template_resource"):
                values = {key: st.text_input(key, key=f"resource_{card}_{key}") for key in keys}
                read_template = st.form_submit_button("Consultar plantilla")
            if read_template:
                try:
                    uri = render_resource_uri(uri_template, values)
                    result = asyncio.run(gateway.read_resource(session, card, uri))
                    rendered = "\n".join(str(value) for value in result)
                    st.code(rendered)
                    _append_context(f"Recurso MCP {card} · {uri}\n{rendered}")
                    st.success("El contenido quedó disponible como contexto para el siguiente turno.")
                except ValueError as exc:
                    st.error(str(exc))
                except Exception:
                    st.error("No fue posible consultar esa plantilla.")

    with st.expander("Prompts MCP"):
        if not prompt_choices:
            st.caption("No hay prompts autorizados y disponibles en este momento.")
            return
        selected_prompt = st.selectbox(
            "Prompt permitido",
            prompt_choices,
            format_func=lambda item: f"{item[0]} · {getattr(item[1], 'name', '')}",
        )
        card, prompt = selected_prompt
        prompt_name = str(getattr(prompt, "name", ""))
        declared = getattr(prompt, "arguments", None) or []
        with st.form("robotin_prompt_form"):
            prompt_arguments: dict[str, str] = {}
            for argument in declared:
                name = getattr(argument, "name", "")
                required = bool(getattr(argument, "required", False))
                label = f"{name}{' *' if required else ''}"
                prompt_arguments[name] = st.text_input(label, key=f"prompt_{card}_{prompt_name}_{name}")
            invoke_prompt = st.form_submit_button("Cargar prompt como contexto")
        if invoke_prompt:
            prompt_arguments = {key: value for key, value in prompt_arguments.items() if value != ""}
            try:
                text = asyncio.run(
                    gateway.get_prompt(
                        session,
                        card,
                        prompt_name,
                        prompt_arguments,
                        snapshot.get(card),
                    )
                )
                _append_context(f"Prompt MCP {card} · {prompt_name}\n{text}")
                st.code(text)
                st.success("El prompt quedó como contexto no confiable para el siguiente turno.")
            except ValueError as exc:
                st.error(str(exc))
            except Exception:
                st.error("No fue posible cargar ese prompt.")


def _render_pending_actions(gateway: MCPGateway, session: AuthenticatedSession) -> None:
    if gateway.pending_actions.expire_for_session(session.identity, session.session_id):
        st.warning("La solicitud de confirmación venció. No se ejecutó. Solicítala de nuevo si aún la necesitas.")
    actions = gateway.pending_actions.list_for_session(session.identity, session.session_id)
    if not actions:
        return
    st.subheader("Confirmación requerida")
    st.warning("Robotín no ejecutará estas acciones hasta que confirmes cada una. La confirmación vence en dos minutos.")
    for action in actions:
        with st.container(border=True):
            st.markdown(f"**{action.tool}** en la tarjeta **{action.card}**")
            st.json(sanitize(action.arguments))
            with st.form(f"write_confirmation_{action.action_id}"):
                confirm = st.form_submit_button("Confirmar acción", type="primary")
                cancel = st.form_submit_button("Cancelar")
            if confirm:
                try:
                    result = asyncio.run(gateway.confirm_write(session, action.action_id))
                    st.session_state.robotin_action_notice = "El servidor respondió a la acción confirmada."
                    st.session_state.robotin_action_result = sanitize(result)
                except ConfirmationError as exc:
                    st.session_state.robotin_action_notice = str(exc)
                    st.session_state.robotin_action_result = None
                except Exception:
                    st.session_state.robotin_action_notice = "La acción falló o su resultado quedó incierto. Robotín no la reintentó."
                    st.session_state.robotin_action_result = None
                _save_traces(gateway)
                st.rerun()
            if cancel:
                try:
                    gateway.cancel_write(session, action.action_id)
                    st.session_state.robotin_action_notice = "Acción cancelada. No se invocó la herramienta MCP."
                    st.session_state.robotin_action_result = None
                except ConfirmationError as exc:
                    st.session_state.robotin_action_notice = str(exc)
                    st.session_state.robotin_action_result = None
                st.rerun()


def _render_action_notice() -> None:
    notice = st.session_state.pop("robotin_action_notice", None)
    result = st.session_state.pop("robotin_action_result", None)
    if not notice:
        return
    st.info(notice)
    if result is not None:
        st.json(result)


def _save_traces(gateway: MCPGateway, turn_number: int | None = None) -> None:
    events = st.session_state.robotin_trace_events
    events.extend({**event, "turn_number": turn_number} for event in gateway.trace_events)
    gateway.trace_events.clear()


def _render_traces() -> None:
    with st.expander("Trazas de herramientas"):
        events = st.session_state.get("robotin_trace_events", [])
        if not events:
            st.caption("Todavía no se han usado herramientas, recursos ni prompts en esta sesión.")
        previous_turn = object()
        for event in events:
            turn_number = event.get("turn_number")
            if turn_number != previous_turn:
                st.markdown(f"**Turno {turn_number}**" if turn_number else "**Acciones desde la interfaz**")
                previous_turn = turn_number
            st.json({key: value for key, value in event.items() if key != "turn_number"})


def _render_chat(gateway: MCPGateway, session: AuthenticatedSession, snapshot: dict[str, CardSnapshot]) -> None:
    st.subheader("Conversación")
    st.caption("Consulta los servicios disponibles con tu rol.")
    transcript = st.session_state.setdefault("robotin_transcript", [])
    suggestion = None
    if not transcript:
        chat_intro()
        examples = {
            "cliente": (
                ("Consultar precio", "¿Cuál es el precio del acetaminofén?"),
                ("Ver servicios", "¿Qué servicios de citas están disponibles?"),
                ("Buscar producto", "Busca acetaminofén en el catálogo."),
            ),
            "farmaceutico": (
                ("Revisar inventario", "Consulta las existencias de acetaminofén en mi sucursal."),
                ("Ver interacciones", "¿Cómo puedo consultar interacciones entre medicamentos?"),
                ("Ver agenda", "Consulta la agenda de mi sucursal para mañana."),
            ),
            "gerente": (
                ("Analizar productos", "¿Qué productos suelen comprarse juntos con acetaminofén?"),
                ("Ver segmentación", "¿Qué segmentos de clientes conviene analizar?"),
                ("Explorar datos", "¿Qué vistas de Farmacia puedo consultar?"),
            ),
        }.get(session.identity.role, ())
        if examples:
            columns = st.columns(len(examples))
            for index, (label, text) in enumerate(examples):
                with columns[index]:
                    if st.button(label, key=f"robotin_example_{index}", use_container_width=True):
                        suggestion = text
    for entry in transcript:
        avatar = "🤖" if entry["role"] == "assistant" else "👤"
        with st.chat_message(entry["role"], avatar=avatar):
            st.markdown(entry["content"])

    typed_question = st.chat_input("Escribe una pregunta para Robotín")
    question = typed_question or suggestion
    if not question:
        return

    audit = gateway.audit
    turn_id = uuid.uuid4().hex
    turn_number = len(transcript) // 2 + 1
    audit.log_message(session.identity.sub, session.identity.role, question, turn_id=turn_id)
    transcript.append({"role": "user", "content": question})
    context = st.session_state.get("robotin_pending_context", "")
    st.session_state.robotin_pending_context = ""
    prior_messages = st.session_state.get("robotin_langchain_messages", [])
    prior_trace_activity = bool(st.session_state.get("robotin_trace_events", []))
    prior_context_tainted = (
        bool(st.session_state.get("robotin_memory_context_tainted", False))
        or any(
            isinstance(message, HumanMessage)
            and str(message.content).startswith("Contexto solicitado por el usuario desde MCP.")
            for message in prior_messages
        )
    )
    successful = False
    new_messages: list[Any] = []
    try:
        model = _chat_model(gateway.settings)
        tools = gateway.build_agent_tools(session, snapshot)
        new_messages = asyncio.run(
            run_turn_with_timeout(
                model,
                tools,
                prior_messages,
                question,
                context or None,
                gateway.settings.turn_timeout_seconds,
                role=session.identity.role,
            )
        )
        answer = final_text(new_messages)
        # Keep the visible reply without feeding a blocked or unverifiable turn back to the model.
        if not is_transient_turn(new_messages):
            st.session_state.robotin_langchain_messages = [
                message for message in new_messages if not isinstance(message, SystemMessage)
            ]
            successful = True
    except TimeoutError:
        audit.write({
            "event": "model_or_agent_error",
            "subject": session.identity.sub,
            "role": session.identity.role,
            "error_code": "model_timeout",
        })
        answer = "El modelo excedió el tiempo de espera. Puedes volver a intentarlo."
    except Exception:
        audit.write({
            "event": "model_or_agent_error",
            "subject": session.identity.sub,
            "role": session.identity.role,
            "error_code": "agent_run_failed",
        })
        answer = "No fue posible completar la respuesta. Revisa el estado de las tarjetas y del modelo configurado."
    audit.log_message(session.identity.sub, session.identity.role, answer, turn_id=turn_id, assistant=True)
    transcript.append({"role": "assistant", "content": answer})
    turn_messages = new_messages[len(prior_messages) + 1:]
    has_tool_activity = (
        prior_trace_activity
        or bool(gateway.trace_events)
        or any(
            isinstance(message, ToolMessage) or bool(getattr(message, "tool_calls", None))
            for message in [*prior_messages, *turn_messages]
        )
    )
    has_mcp_context = bool(context) or prior_context_tainted
    if has_tool_activity or has_mcp_context:
        st.session_state.robotin_memory_context_tainted = True
    if successful:
        try:
            store = _memory_store(gateway.settings)
            conversation_id = st.session_state.get("robotin_conversation_id")
            if conversation_id:
                pending_turn = st.session_state.get("robotin_memory_pending_turn")
                if not isinstance(pending_turn, dict) or pending_turn.get("question") != question:
                    pending_turn = {"turn_id": uuid.uuid4().hex, "question": question}
                    st.session_state.robotin_memory_pending_turn = pending_turn
                store.save_turn(
                    session,
                    conversation_id,
                    pending_turn["turn_id"],
                    question,
                    answer,
                    has_tool_activity=has_tool_activity,
                    has_mcp_context=has_mcp_context,
                )
            st.session_state.pop("robotin_memory_pending_turn", None)
        except Exception:
            st.session_state.robotin_memory_notice = (
                "No se pudo guardar el historial. El chat seguirá funcionando "
                "solo durante la sesión actual."
            )
    _save_traces(gateway, turn_number)
    st.rerun()


def main() -> None:
    st.set_page_config(page_title="Robotín", page_icon="✚", layout="wide")
    apply_styles()
    try:
        settings = st.session_state.get("robotin_settings")
        if settings is None:
            from robotin.config import load_settings

            settings = load_settings()
            st.session_state.robotin_settings = settings
    except Exception:
        st.error("No fue posible cargar la configuración local de Robotín.")
        st.stop()

    session = _check_session(settings)
    brand(session.identity.role if session else None)
    if session is None:
        _render_login(settings)
        return

    _restore_memory(settings, session)
    st.session_state.setdefault("robotin_transcript", [])
    st.session_state.setdefault("robotin_langchain_messages", [])
    st.session_state.setdefault("robotin_trace_events", [])
    st.session_state.setdefault("robotin_pending_context", "")
    gateway = MCPGateway(settings, _audit(settings), _pending_actions_for_session())
    snapshot = _snapshot_for(gateway, session)
    st.caption(f"Sesión activa · {session.identity.username}")
    if st.session_state.get("robotin_snapshot_error"):
        st.warning(st.session_state.robotin_snapshot_error)
    if st.session_state.get("robotin_memory_notice"):
        st.warning(st.session_state.robotin_memory_notice)
    _render_server_status(snapshot, gateway, session)
    _render_action_notice()
    _render_pending_actions(gateway, session)
    _render_chat(gateway, session, snapshot)
    _render_resources(gateway, session, snapshot)
    _save_traces(gateway)
    _render_traces()


if __name__ == "__main__":
    main()
