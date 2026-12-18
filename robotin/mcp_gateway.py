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
