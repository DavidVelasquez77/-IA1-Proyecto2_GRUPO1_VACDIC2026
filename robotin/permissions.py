from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable


CAPABILITY_KEYS = {"tool": "tools", "resource": "resources", "prompt": "prompts"}


class CapabilityDenied(PermissionError):
    pass


@dataclass(frozen=True)
class FilteredCapabilities:
    tools: tuple[Any, ...]
    resources: tuple[Any, ...]
    resource_templates: tuple[Any, ...]
    prompts: tuple[Any, ...]


def _name(capability: Any, kind: str) -> str:
    candidates = {
        "tool": ("name",),
        "resource": ("uri", "name"),
        "resource_template": ("uriTemplate", "uri_template", "name"),
        "prompt": ("name",),
    }[kind]
    for candidate in candidates:
        # FastMCP exposes `uriTemplate` as a deprecated compatibility property.
        # Prefer the current snake_case attribute and only use the wire key for dict fixtures.
        if candidate == "uriTemplate" and not isinstance(capability, dict):
            continue
        value = getattr(capability, candidate, None) if not isinstance(capability, dict) else capability.get(candidate)
        if isinstance(value, str):
            return value
    return ""


def _matches(pattern: str, value: str) -> bool:
    if pattern == value:
        return True
    expression = re.escape(pattern)
    expression = re.sub(r"\\\{[^{}]+\\\}", r"[^/]+", expression)
    return re.fullmatch(expression, value) is not None


def allowed_names(roles: dict[str, Any], role: str, card: str, kind: str) -> tuple[str, ...]:
    key = CAPABILITY_KEYS[kind]
    role_config = roles.get("roles", {}).get(role, {})
    card_config = role_config.get("cards", {}).get(card, {})
    values = card_config.get(key, [])
    return tuple(value for value in values if isinstance(value, str))


def is_allowed(roles: dict[str, Any], role: str, card: str, kind: str, name: str) -> bool:
    return any(_matches(pattern, name) for pattern in allowed_names(roles, role, card, kind))


def require_allowed(roles: dict[str, Any], role: str, card: str, kind: str, name: str) -> None:
    if not is_allowed(roles, role, card, kind, name):
        raise CapabilityDenied(f"Acceso denegado a {card}.{name} para el rol {role}")


def filter_capabilities(
    roles: dict[str, Any],
    role: str,
    card: str,
    tools: Iterable[Any],
    resources: Iterable[Any],
    resource_templates: Iterable[Any],
    prompts: Iterable[Any],
) -> FilteredCapabilities:
    filtered_tools = tuple(x for x in tools if is_allowed(roles, role, card, "tool", _name(x, "tool")))
    filtered_resources = tuple(x for x in resources if is_allowed(roles, role, card, "resource", _name(x, "resource")))
    filtered_templates = tuple(
        x for x in resource_templates
        if is_allowed(roles, role, card, "resource", _name(x, "resource_template"))
    )
    filtered_prompts = tuple(x for x in prompts if is_allowed(roles, role, card, "prompt", _name(x, "prompt")))
    return FilteredCapabilities(filtered_tools, filtered_resources, filtered_templates, filtered_prompts)


def write_actions(roles: dict[str, Any]) -> frozenset[tuple[str, str]]:
    actions = roles.get("write_actions", [])
    return frozenset(
        (item["card"], item["tool"])
        for item in actions
        if isinstance(item, dict)
        and item.get("confirmation") == "required"
        and isinstance(item.get("card"), str)
        and isinstance(item.get("tool"), str)
    )
