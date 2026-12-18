from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from langchain.mcp import MCPAdapter
from langchain_core.tools import BaseTool, StructuredTool

from robotin.audit import AuditLogger
from robotin.auth import AuthenticatedSession
from robotin.confirmations import ConfirmationError, PendingAction, PendingActionStore
from robotin.permissions import (
    CapabilityDenied,
    FilteredCapabilities,
    filter_capabilities,
    require_allowed,
    write_actions,
)


@dataclass
class CardSnapshot:
    card: str
    owner: str
    status: str
    capabilities: FilteredCapabilities = field(
        default_factory=lambda: FilteredCapabilities((), (), (), ())
    )
    error_code: str | None = None


def _attribute(value: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if name == "uriTemplate" and not isinstance(value, dict):
            continue
        result = getattr(value, name, None)
        if result is None and isinstance(value, dict):
            result = value.get(name)
        if result is not None:
            return result
    return default


def _mcp_result_value(result: Any) -> Any:
    if bool(_attribute(result, "is_error", "isError", default=False)):
        raise RuntimeError("MCP_TOOL_ERROR")
    structured = _attribute(result, "structured_content", "structuredContent", "data")
    if structured is not None:
        return structured
    content = _attribute(result, "content", default=[])
    converted: list[Any] = []
    for block in content or []:
        text = _attribute(block, "text")
        if text is not None:
            converted.append(text)
        else:
            converted.append(str(block))
    return converted[0] if len(converted) == 1 else converted


def _prompt_text(prompt_result: Any) -> str:
    messages = _attribute(prompt_result, "messages", default=[]) or []
    chunks: list[str] = []
    for message in messages:
        content = _attribute(message, "content", default="")
        text = _attribute(content, "text")
        if text is not None:
            chunks.append(str(text))
        elif isinstance(content, str):
            chunks.append(content)
        else:
            chunks.append(str(content))
    return "\n".join(chunks)


def template_arguments(uri_template: str) -> tuple[str, ...]:
    return tuple(re.findall(r"\{([^{}]+)\}", uri_template))


def render_resource_uri(uri_template: str, arguments: dict[str, str]) -> str:
    expected = set(template_arguments(uri_template))
    if set(arguments) != expected:
        missing = sorted(expected - set(arguments))
        extra = sorted(set(arguments) - expected)
        raise ValueError(f"Argumentos de recurso inválidos. Faltan {missing}. Sobran {extra}.")
    if any(not value.strip() for value in arguments.values()):
        raise ValueError("Todos los argumentos de la plantilla deben tener valor")
    rendered = uri_template
    for key, value in arguments.items():
        rendered = rendered.replace("{" + key + "}", quote(value.strip(), safe=""))
    return rendered


def validate_prompt_arguments(prompt: Any, arguments: dict[str, Any]) -> None:
    declared = _attribute(prompt, "arguments", default=[]) or []
    required: set[str] = set()
    allowed: set[str] = set()
    for argument in declared:
        name = _attribute(argument, "name")
        if not isinstance(name, str):
            continue
        allowed.add(name)
        if bool(_attribute(argument, "required", default=False)):
            required.add(name)
    missing = sorted(name for name in required if not arguments.get(name))
    extra = sorted(set(arguments) - allowed)
    if missing or extra:
        raise ValueError(f"Argumentos de prompt inválidos. Faltan {missing}. Sobran {extra}.")
    if any(not isinstance(value, str) for value in arguments.values()):
        raise ValueError("Los argumentos de prompt MCP deben ser texto")


class MCPGateway:
    def __init__(
        self,
        settings: Any,
        audit: AuditLogger,
        pending_actions: PendingActionStore | None = None,
    ):
        self.settings = settings
        self.audit = audit
        self.pending_actions = pending_actions or PendingActionStore()
        self.trace_events: list[dict[str, Any]] = []
        self.snapshots: dict[str, CardSnapshot] = {}

    def _new_client(self, card: str, session: AuthenticatedSession) -> Client:
        token = session.ensure_token(self.settings.jwt_secret)
        config = self.settings.servers[card]
        transport = StreamableHttpTransport(
            config["url"],
            headers={
                "Authorization": f"Bearer {token}",
                "Origin": self.settings.origin,
            },
        )
        return Client(transport, timeout=self.settings.mcp_timeout_seconds)

    def _record(
        self,
        session: AuthenticatedSession,
        kind: str,
        card: str,
        name: str,
        arguments: dict[str, Any] | None,
        result: Any,
        outcome: str,
        started: float,
        error_code: str | None = None,
    ) -> dict[str, Any]:
        event = self.audit.log_capability(
            session.identity.sub,
            session.identity.role,
            kind,
            card,
            name,
            arguments,
            result,
            outcome,
            (time.perf_counter() - started) * 1000,
            error_code,
        )
        self.trace_events.append(event)
        return event

    async def discover_all(self, session: AuthenticatedSession) -> dict[str, CardSnapshot]:
        role_cards = self.settings.roles.get("roles", {}).get(session.identity.role, {}).get("cards", {})
        results: dict[str, CardSnapshot] = {}
        tasks = []
        for card, config in self.settings.servers.items():
            if card not in role_cards:
                results[card] = CardSnapshot(card, str(config.get("owner", "")), "sin_acceso")
            else:
                tasks.append((card, self.discover_card(session, card)))
        if tasks:
            discovered = await asyncio.gather(*(task for _, task in tasks), return_exceptions=True)
            for (card, _), value in zip(tasks, discovered, strict=True):
                config = self.settings.servers[card]
                if isinstance(value, BaseException):
                    results[card] = CardSnapshot(
                        card,
                        str(config.get("owner", "")),
                        "caído",
                        error_code=self._error_code(value),
                    )
                else:
                    results[card] = value
        self.snapshots = results
        return results

    async def discover_card(self, session: AuthenticatedSession, card: str) -> CardSnapshot:
        config = self.settings.servers[card]
        client = self._new_client(card, session)
        async with MCPAdapter(client) as adapter:
            discovered_tools = await adapter.list_tools()
        async with client:
            resources = await client.list_resources()
            templates = await client.list_resource_templates()
            prompts = await client.list_prompts()
        filtered = filter_capabilities(
            self.settings.roles,
            session.identity.role,
            card,
            discovered_tools,
            resources,
            templates,
            prompts,
        )
        return CardSnapshot(card, str(config.get("owner", "")), "en línea", filtered)

    def build_agent_tools(
        self,
        session: AuthenticatedSession,
        snapshots: dict[str, CardSnapshot] | None = None,
    ) -> list[StructuredTool]:
        source = snapshots or self.snapshots
        tools: list[StructuredTool] = []
        writes = write_actions(self.settings.roles)
        for card, snapshot in source.items():
            if snapshot.status != "en línea":
                continue
            for discovered in snapshot.capabilities.tools:
                original_name = str(_attribute(discovered, "name", default=""))
                if not original_name:
                    continue
                require_allowed(self.settings.roles, session.identity.role, card, "tool", original_name)

                async def invoke(
                    _card: str = card,
                    _name: str = original_name,
                    **arguments: Any,
                ) -> Any:
                    return await self.invoke_tool(session, _card, _name, arguments, writes)

                tools.append(
                    StructuredTool(
                        name=f"{card}__{original_name}",
                        description=(
                            f"Tarjeta MCP {card}. Capacidad MCP original {original_name}; "
                            f"{_attribute(discovered, 'description', default='')}"
                        ).strip(),
                        args_schema=discovered.args_schema,
                        coroutine=invoke,
                    )
                )
        return tools

    async def invoke_tool(
        self,
        session: AuthenticatedSession,
        card: str,
        tool: str,
        arguments: dict[str, Any],
        writes: frozenset[tuple[str, str]] | None = None,
    ) -> Any:
        started = time.perf_counter()
        try:
            require_allowed(self.settings.roles, session.identity.role, card, "tool", tool)
        except CapabilityDenied:
            self._record(session, "tool", card, tool, arguments, None, "denegado", started, "permission_denied")
            raise
        if (card, tool) in (writes if writes is not None else write_actions(self.settings.roles)):
            pending = self.pending_actions.create(session.identity, session.session_id, card, tool, arguments)
            result = {"estado": "pendiente_confirmacion", "accion_id": pending.action_id}
            self._record(session, "tool", card, tool, arguments, {"estado": "pendiente_confirmacion"}, "pendiente_confirmacion", started)
            return "La acción quedó pendiente. Robotín espera confirmación explícita antes de invocarla."
        return await self._execute_tool(session, card, tool, arguments, started)

    async def _execute_tool(
        self,
        session: AuthenticatedSession,
        card: str,
        tool: str,
        arguments: dict[str, Any],
        started: float | None = None,
    ) -> Any:
        began = time.perf_counter() if started is None else started
        try:
            client = self._new_client(card, session)
            async with client:
                response = await client.call_tool(tool, arguments, raise_on_error=True)
            value = _mcp_result_value(response)
            self._record(session, "tool", card, tool, arguments, value, "ok", began)
            return value
        except (TimeoutError, asyncio.TimeoutError):
            self._record(session, "tool", card, tool, arguments, None, "fallo", began, "timeout")
            if (card, tool) in write_actions(self.settings.roles):
                raise RuntimeError("Resultado incierto tras timeout. La acción no se reintentó.") from None
            raise RuntimeError(f"La tarjeta {card} no respondió a tiempo") from None
        except Exception as exc:
            code = self._error_code(exc)
            self._record(session, "tool", card, tool, arguments, None, "fallo", began, code)
            if code == "timeout" and (card, tool) in write_actions(self.settings.roles):
                raise RuntimeError("Resultado incierto tras timeout. La acción no se reintentó.") from None
            if code == "timeout":
                raise RuntimeError(f"La tarjeta {card} no respondió a tiempo") from None
            raise RuntimeError(f"No se pudo completar {card}.{tool} ({code})") from None

    async def confirm_write(self, session: AuthenticatedSession, action_id: str) -> Any:
        pending = self.pending_actions.get(action_id, session.identity, session.session_id)
        require_allowed(self.settings.roles, session.identity.role, pending.card, "tool", pending.tool)
        if (pending.card, pending.tool) not in write_actions(self.settings.roles):
            raise ConfirmationError("La acción ya no está marcada como escritura")
        action = self.pending_actions.consume(
            action_id,
            session.identity,
            session.session_id,
            pending.card,
            pending.tool,
            pending.arguments,
        )
        self.audit.write({
            "event": "write_confirmation",
            "subject": session.identity.sub,
            "role": session.identity.role,
            "card": action.card,
            "capability": action.tool,
            "outcome": "confirmed_once",
        })
        return await self._execute_tool(session, action.card, action.tool, action.arguments)

    def cancel_write(self, session: AuthenticatedSession, action_id: str) -> None:
        action = self.pending_actions.get(action_id, session.identity, session.session_id)
        self.pending_actions.cancel(action_id, session.identity, session.session_id)
        self.audit.write({
            "event": "write_confirmation",
            "subject": session.identity.sub,
            "role": session.identity.role,
            "card": action.card,
            "capability": action.tool,
            "outcome": "cancelled",
        })

    async def read_resource(
        self,
        session: AuthenticatedSession,
        card: str,
        uri: str,
    ) -> Any:
        started = time.perf_counter()
        require_allowed(self.settings.roles, session.identity.role, card, "resource", uri)
        try:
            client = self._new_client(card, session)
            async with client:
                result = await client.read_resource(uri)
            value = [
                _attribute(item, "text", default="[contenido binario]")
                for item in result
            ]
            self._record(session, "resource", card, uri, {}, value, "ok", started)
            return value
        except Exception as exc:
            code = self._error_code(exc)
            self._record(session, "resource", card, uri, {}, None, "fallo", started, code)
            raise RuntimeError(f"No se pudo consultar el recurso {card} ({code})") from None

    async def get_prompt(
        self,
        session: AuthenticatedSession,
        card: str,
        name: str,
        arguments: dict[str, Any],
        snapshot: CardSnapshot | None = None,
    ) -> str:
        started = time.perf_counter()
        require_allowed(self.settings.roles, session.identity.role, card, "prompt", name)
        active = snapshot or self.snapshots.get(card)
        prompt = next(
            (item for item in active.capabilities.prompts if _attribute(item, "name") == name),
            None,
        ) if active else None
        if prompt is None:
            raise ValueError("La plantilla no fue descubierta o no está disponible para este rol")
        validate_prompt_arguments(prompt, arguments)
        try:
            client = self._new_client(card, session)
            async with client:
                result = await client.get_prompt(name, arguments)
            value = _prompt_text(result)
            self._record(session, "prompt", card, name, arguments, value, "ok", started)
            return value
        except Exception as exc:
            code = self._error_code(exc)
            self._record(session, "prompt", card, name, arguments, None, "fallo", started, code)
            raise RuntimeError(f"No se pudo cargar el prompt {card}.{name} ({code})") from None

    @staticmethod
    def _error_code(error: BaseException) -> str:
        name = type(error).__name__.lower()
        if "timeout" in name:
            return "timeout"
        if "permission" in name or "auth" in name:
            return "rechazo_autenticacion"
        if "connect" in name or "http" in name or "transport" in name:
            return "tarjeta_indisponible"
        return "error_mcp"
