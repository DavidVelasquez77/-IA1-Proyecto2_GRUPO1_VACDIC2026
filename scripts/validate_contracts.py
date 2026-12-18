#!/usr/bin/env python3
"""Validate the shared Robotín MCP endpoint, role, write-action and fixture contracts."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_PORTS = {
    "medicina": 8001,
    "soporte": 8002,
    "marketing": 8003,
    "base_datos": 8004,
    "citas": 8005,
}
EXPECTED_ROLES = {"cliente", "farmaceutico", "gerente"}
# Role capabilities transcribed from PR2.pdf, Fase 1, sections 2.3-2.7.
# buscar_en_internet is explicitly optional in PR2; it may be absent, but if
# offered it is only listed as an optional capability for the three roles.
EXPECTED_ROLE_MATRIX = {
    "cliente": {
        "soporte": {
            "tools": {"buscar_producto", "consultar_precio", "consultar_politica"},
            "optional_tools": {"buscar_en_internet"},
            "resources": {"soporte://indice", "soporte://documentos", "soporte://documentos/{id}"},
            "prompts": {"atencion_cliente", "comparar_productos"},
        },
        "base_datos": {
            "tools": {"listar_vistas", "describir_vista", "consultar"},
            "resources": {"bd://vistas", "bd://vistas/{nombre}"},
            "prompts": {"pregunta_a_sql"},
        },
        "citas": {
            "tools": {"listar_servicios", "consultar_disponibilidad", "agendar_cita", "mis_citas", "cancelar_cita"},
            "resources": {"citas://servicios", "citas://politica-cancelacion"},
            "prompts": {"agendar_guiado"},
        },
        "marketing": {
            "tools": {"productos_relacionados"},
            "resources": set(),
            "prompts": set(),
        },
    },
    "farmaceutico": {
        "medicina": {
            "tools": {"diagnosticar", "recomendar_medicamento", "verificar_interacciones", "revisar_existencias", "sugerir_alternativa"},
            "resources": {"medicina://enfermedades", "medicina://medicamentos/{principio_activo}", "medicina://signos-alarma"},
            "prompts": {"consulta_paciente", "revisar_tratamiento"},
        },
        "soporte": {
            "tools": {"buscar_producto", "consultar_precio", "consultar_politica"},
            "optional_tools": {"buscar_en_internet"},
            "resources": {"soporte://indice", "soporte://documentos", "soporte://documentos/{id}"},
            "prompts": {"atencion_cliente", "comparar_productos"},
        },
        "base_datos": {
            "tools": {"listar_vistas", "describir_vista", "consultar"},
            "resources": {"bd://vistas", "bd://vistas/{nombre}"},
            "prompts": {"pregunta_a_sql"},
        },
        "citas": {
            "tools": {"listar_servicios", "consultar_disponibilidad", "agendar_cita", "cancelar_cita", "agenda_sucursal", "registrar_asistencia"},
            "resources": {"citas://servicios", "citas://politica-cancelacion", "citas://agenda/{sucursal}/{fecha}"},
            "prompts": {"agendar_guiado", "resumen_agenda"},
        },
        "marketing": {
            "tools": {"productos_relacionados"},
            "resources": set(),
            "prompts": set(),
        },
    },
    "gerente": {
        "medicina": {
            "tools": {"diagnosticar", "recomendar_medicamento", "verificar_interacciones", "revisar_existencias", "sugerir_alternativa"},
            "resources": {"medicina://enfermedades", "medicina://medicamentos/{principio_activo}", "medicina://signos-alarma"},
            "prompts": {"consulta_paciente", "revisar_tratamiento"},
        },
        "soporte": {
            "tools": {"buscar_producto", "consultar_precio", "consultar_politica", "reindexar_catalogo"},
            "optional_tools": {"buscar_en_internet"},
            "resources": {"soporte://indice", "soporte://documentos", "soporte://documentos/{id}"},
            "prompts": {"atencion_cliente", "comparar_productos"},
        },
        "marketing": {
            "tools": {"evaluar_k", "segmentar_clientes", "describir_segmento", "segmento_de_cliente", "riesgo_abandono", "clientes_en_riesgo", "productos_relacionados", "proponer_campana"},
            "resources": {"marketing://variables", "marketing://segmentacion/actual", "marketing://segmentos/{id}", "marketing://modelos/abandono", "marketing://reglas-asociacion"},
            "prompts": {"plan_de_campanas", "explicar_segmentacion", "plan_de_retencion"},
        },
        "base_datos": {
            "tools": {"listar_vistas", "describir_vista", "consultar", "explicar_consulta"},
            "resources": {"bd://vistas", "bd://vistas/{nombre}"},
            "prompts": {"pregunta_a_sql"},
        },
        "citas": {
            "tools": {"listar_servicios", "consultar_disponibilidad", "agenda_sucursal"},
            "resources": {"citas://servicios", "citas://politica-cancelacion", "citas://agenda/{sucursal}/{fecha}"},
            "prompts": {"resumen_agenda"},
        },
    },
}
EXPECTED_WRITE_ACTIONS = {
    ("soporte", "reindexar_catalogo"),
    ("citas", "agendar_cita"),
    ("citas", "cancelar_cita"),
    ("citas", "registrar_asistencia"),
}
REQUIRED_SCENARIOS = {
    "success",
    "permission_denied",
    "card_unavailable",
    "write_pending_confirmation",
}
ENV_URL = re.compile(r"^\$\{[A-Z][A-Z0-9_]*\}$")


def load_yaml(path: Path, errors: list[str]) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errors.append(f"No existe el archivo: {path}")
        return {}
    except yaml.YAMLError as exc:
        errors.append(f"YAML inválido en {path}: {exc}")
        return {}
    if not isinstance(data, dict):
        errors.append(f"La raíz de {path} debe ser un mapping YAML")
        return {}
    return data


def validate_servers(data: dict[str, Any], errors: list[str]) -> set[str]:
    servers = data.get("servers")
    if not isinstance(servers, dict):
        errors.append("servers.yaml debe declarar el mapping 'servers'")
        return set()

    keys = set(servers)
    missing = set(EXPECTED_PORTS) - keys
    extra = keys - set(EXPECTED_PORTS)
    if missing:
        errors.append(f"Faltan endpoints MCP: {', '.join(sorted(missing))}")
    if extra:
        errors.append(f"Endpoints MCP no reconocidos: {', '.join(sorted(extra))}")

    for name, port in EXPECTED_PORTS.items():
        config = servers.get(name)
        if not isinstance(config, dict):
            if name in servers:
                errors.append(f"El endpoint '{name}' debe ser un mapping")
            continue
        if config.get("transport") != "streamable-http":
            errors.append(f"{name}: transport debe ser 'streamable-http'")
        if config.get("path") != "/mcp":
            errors.append(f"{name}: path debe ser '/mcp'")
        if config.get("port") != port:
            errors.append(f"{name}: el puerto acordado es {port}")
        url = config.get("url")
        expected_url = f"${{{name.upper()}_MCP_URL}}"
        if not isinstance(url, str) or not ENV_URL.fullmatch(url) or url != expected_url:
            errors.append(f"{name}: url debe referenciar {expected_url}")
    return keys & set(EXPECTED_PORTS)


def string_list(value: Any, label: str, errors: list[str]) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        errors.append(f"{label} debe ser una lista de nombres de texto")
        return []
    if len(value) != len(set(value)):
        errors.append(f"{label} contiene nombres duplicados")
    return value


def validate_role_matrix(
    roles: dict[str, Any],
    catalogs: dict[str, dict[str, list[str]]],
    known_cards: set[str],
    errors: list[str],
) -> None:
    """Reject grants that exceed or omit the capabilities assigned in PR2."""
    for role in EXPECTED_ROLES:
        role_config = roles.get(role, {})
        cards = role_config.get("cards", {}) if isinstance(role_config, dict) else {}
        if not isinstance(cards, dict):
            continue  # Shape error was already reported by validate_roles.

        expected_cards = EXPECTED_ROLE_MATRIX[role]
        for card in sorted(set(cards) - set(expected_cards)):
            errors.append(f"Permiso no permitido: {role} -> {card} (tarjeta)")
        for card in sorted(set(expected_cards) - set(cards)):
            errors.append(f"Permiso faltante según PR2: {role} -> {card} (tarjeta)")

        for card, expected in expected_cards.items():
            actual = cards.get(card)
            if not isinstance(actual, dict):
                continue
            for kind, catalog_key in (
                ("tools", "tool_catalog"),
                ("resources", "resource_catalog"),
                ("prompts", "prompt_catalog"),
            ):
                raw_names = actual.get(kind, [])
                if not isinstance(raw_names, list) or any(not isinstance(name, str) for name in raw_names):
                    continue  # Shape error was already reported by validate_roles.
                assigned = set(raw_names)
                optional = expected.get(f"optional_{kind}", set())
                allowed = expected[kind] | optional
                for name in sorted(assigned - allowed):
                    errors.append(f"Permiso no permitido: {role} -> {card}.{name} ({kind})")
                for name in sorted(expected[kind] - assigned):
                    errors.append(f"Permiso faltante según PR2: {role} -> {card}.{name} ({kind})")

    # Catalogs are shared definitions, not grants. Reject capabilities outside
    # the union of the role matrix, while allowing the explicitly optional tool.
    catalog_expected = {
        "tool_catalog": "tools",
        "resource_catalog": "resources",
        "prompt_catalog": "prompts",
    }
    for catalog_key, kind in catalog_expected.items():
        by_card: dict[str, set[str]] = {card: set() for card in known_cards}
        for matrix in EXPECTED_ROLE_MATRIX.values():
            for card, expected in matrix.items():
                by_card.setdefault(card, set()).update(expected.get(kind, set()))
                by_card[card].update(expected.get(f"optional_{kind}", set()))
        for card, names in catalogs[catalog_key].items():
            extra = set(names) - by_card.get(card, set())
            for name in sorted(extra):
                errors.append(f"Capacidad fuera de la matriz PR2: {card}.{name} ({kind})")


def validate_roles(data: dict[str, Any], known_cards: set[str], errors: list[str]) -> tuple[set[tuple[str, str]], dict[str, set[str]]]:
    catalogs: dict[str, dict[str, list[str]]] = {}
    for section in ("tool_catalog", "resource_catalog", "prompt_catalog"):
        raw = data.get(section)
        if not isinstance(raw, dict):
            errors.append(f"roles.yaml debe declarar '{section}'")
            raw = {}
        unknown = set(raw) - known_cards
        if unknown:
            errors.append(f"{section} referencia tarjetas no declaradas: {', '.join(sorted(unknown))}")
        catalogs[section] = {}
        for card, names in raw.items():
            catalogs[section][card] = string_list(names, f"{section}.{card}", errors)

    roles = data.get("roles")
    if not isinstance(roles, dict):
        errors.append("roles.yaml debe declarar el mapping 'roles'")
        roles = {}
    if set(roles) != EXPECTED_ROLES:
        missing = EXPECTED_ROLES - set(roles)
        extra = set(roles) - EXPECTED_ROLES
        if missing:
            errors.append(f"Faltan roles: {', '.join(sorted(missing))}")
        if extra:
            errors.append(f"Roles no reconocidos: {', '.join(sorted(extra))}")

    validate_role_matrix(roles, catalogs, known_cards, errors)

    referenced_tools: dict[str, set[str]] = {card: set() for card in known_cards}
    for role, role_config in roles.items():
        cards = role_config.get("cards") if isinstance(role_config, dict) else None
        if not isinstance(cards, dict):
            errors.append(f"roles.{role}.cards debe ser un mapping")
            continue
        unknown_cards = set(cards) - known_cards
        if unknown_cards:
            errors.append(f"roles.{role} referencia tarjetas no declaradas: {', '.join(sorted(unknown_cards))}")
        for card, capabilities in cards.items():
            if card not in known_cards:
                continue
            if not isinstance(capabilities, dict):
                errors.append(f"roles.{role}.cards.{card} debe ser un mapping")
                continue
            for kind, catalog_key in (
                ("tools", "tool_catalog"),
                ("resources", "resource_catalog"),
                ("prompts", "prompt_catalog"),
            ):
                names = string_list(capabilities.get(kind), f"roles.{role}.cards.{card}.{kind}", errors)
                available = set(catalogs[catalog_key].get(card, []))
                unknown = set(names) - available
                if unknown:
                    errors.append(
                        f"roles.{role}.cards.{card}.{kind} referencia capacidades no declaradas: "
                        f"{', '.join(sorted(unknown))}"
                    )
                if kind == "tools":
                    referenced_tools[card].update(names)

    raw_actions = data.get("write_actions")
    if not isinstance(raw_actions, list):
        errors.append("roles.yaml debe declarar 'write_actions' como lista")
        raw_actions = []
    actions: set[tuple[str, str]] = set()
    for index, action in enumerate(raw_actions):
        label = f"write_actions[{index}]"
        if not isinstance(action, dict):
            errors.append(f"{label} debe ser un mapping")
            continue
        card, tool = action.get("card"), action.get("tool")
        if not isinstance(card, str) or card not in known_cards:
            errors.append(f"{label}.card debe referenciar una tarjeta conocida")
            continue
        if not isinstance(tool, str):
            errors.append(f"{label}.tool debe ser texto")
            continue
        pair = (card, tool)
        if pair in actions:
            errors.append(f"{label} duplica la acción {card}.{tool}")
        actions.add(pair)
        if tool not in catalogs["tool_catalog"].get(card, []):
            errors.append(f"{label} no coincide con una tool declarada: {card}.{tool}")
        if tool not in referenced_tools.get(card, set()):
            errors.append(f"{label} no aparece en ninguna capacidad de rol: {card}.{tool}")
        if action.get("confirmation") != "required":
            errors.append(f"{label} debe declarar confirmation: required")

    missing_writes = EXPECTED_WRITE_ACTIONS - actions
    extra_writes = actions - EXPECTED_WRITE_ACTIONS
    if missing_writes:
        rendered = ", ".join(f"{card}.{tool}" for card, tool in sorted(missing_writes))
        errors.append(f"Faltan acciones de escritura identificadas por PR2: {rendered}")
    if extra_writes:
        rendered = ", ".join(f"{card}.{tool}" for card, tool in sorted(extra_writes))
        errors.append(f"Acciones marcadas como escritura que requieren revisión PR2: {rendered}")
    return actions, referenced_tools


def validate_fixtures(
    fixtures_dir: Path,
    known_cards: set[str],
    actions: set[tuple[str, str]],
    role_data: dict[str, Any],
    errors: list[str],
) -> None:
    fixture_paths = sorted(fixtures_dir.glob("*.json")) if fixtures_dir.exists() else []
    if not fixture_paths:
        errors.append(f"No hay fixtures JSON en {fixtures_dir}")
        return
    scenarios: set[str] = set()
    success_cards: set[str] = set()
    for path in fixture_paths:
        try:
            fixture = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"Fixture inválido {path.name}: {exc}")
            continue
        if not isinstance(fixture, dict) or fixture.get("fixture_only") is not True:
            errors.append(f"{path.name}: debe ser un objeto marcado fixture_only: true")
            continue
        card, scenario = fixture.get("card"), fixture.get("scenario")
        if not isinstance(card, str) or card not in known_cards:
            errors.append(f"{path.name}: card debe referenciar una tarjeta conocida")
            continue
        role = fixture.get("role")
        if not isinstance(role, str) or role not in EXPECTED_ROLES:
            errors.append(f"{path.name}: role debe ser uno de {', '.join(sorted(EXPECTED_ROLES))}")
        all_roles = role_data.get("roles", {})
        if not isinstance(all_roles, dict):
            all_roles = {}
        role_config = all_roles.get(role, {}) if isinstance(role, str) else {}
        role_cards = role_config.get("cards", {}) if isinstance(role_config, dict) else {}
        role_card = role_cards.get(card, {}) if isinstance(role_cards, dict) else {}
        raw_role_tools = role_card.get("tools", []) if isinstance(role_card, dict) else []
        role_tools = {item for item in raw_role_tools if isinstance(item, str)} if isinstance(raw_role_tools, list) else set()
        if not isinstance(scenario, str):
            errors.append(f"{path.name}: falta scenario")
            continue
        scenarios.add(scenario)
        operation = fixture.get("operation", {})
        tool = operation.get("name") if isinstance(operation, dict) else None
        if scenario == "success":
            success_cards.add(card)
            if not isinstance(tool, str):
                errors.append(f"{path.name}: fixture de éxito debe indicar operation.name")
            elif tool not in role_tools:
                errors.append(f"{path.name}: la tool de éxito no está permitida para {role} en {card}")
            sample = fixture.get("sample")
            if not isinstance(sample, dict) or "result" not in sample:
                errors.append(f"{path.name}: fixture de éxito debe incluir sample.result")
        elif scenario == "permission_denied":
            # This scenario is an expected role denial; it must not expose a result payload.
            expected = fixture.get("expected", {})
            if not isinstance(expected, dict):
                expected = {}
            if expected.get("outcome") != "denied" or expected.get("data_returned") is not False:
                errors.append(f"{path.name}: permiso denegado debe afirmar denied y data_returned: false")
            tool_catalog = role_data.get("tool_catalog", {})
            declared_tools = tool_catalog.get(card, []) if isinstance(tool_catalog, dict) else []
            if not isinstance(tool, str) or tool not in declared_tools:
                errors.append(f"{path.name}: permiso denegado debe nombrar una tool declarada")
            elif tool in role_tools:
                errors.append(f"{path.name}: el escenario denegado usa una tool permitida a {role}")
        elif scenario == "card_unavailable":
            expected = fixture.get("expected", {})
            if not isinstance(expected, dict):
                expected = {}
            if expected.get("outcome") != "unavailable" or expected.get("do_not_claim_success") is not True:
                errors.append(f"{path.name}: indisponibilidad debe evitar declarar éxito")
            if not isinstance(tool, str) or tool not in role_tools:
                errors.append(f"{path.name}: la tarjeta caída debe simular una tool permitida a {role}")
        elif scenario == "write_pending_confirmation":
            expected = fixture.get("expected", {})
            if not isinstance(expected, dict):
                expected = {}
            if not isinstance(tool, str) or (card, tool) not in actions:
                errors.append(f"{path.name}: la tool pendiente debe ser una acción de escritura declarada")
            if not isinstance(tool, str) or tool not in role_tools:
                errors.append(f"{path.name}: la acción de escritura no está permitida a {role}")
            if expected.get("confirmation") != "pending" or expected.get("tool_invoked") is not False:
                errors.append(f"{path.name}: escritura pendiente debe estar sin confirmar y no invocada")

    missing_scenarios = REQUIRED_SCENARIOS - scenarios
    if missing_scenarios:
        errors.append(f"Faltan escenarios de fixture: {', '.join(sorted(missing_scenarios))}")
    missing_success = known_cards - success_cards
    if missing_success:
        errors.append(f"Falta un fixture de éxito por tarjeta: {', '.join(sorted(missing_success))}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--servers", type=Path, default=ROOT / "contracts" / "servers.yaml")
    parser.add_argument("--roles", type=Path, default=ROOT / "contracts" / "roles.yaml")
    parser.add_argument("--fixtures", type=Path, default=ROOT / "tests" / "fixtures" / "mcp")
    args = parser.parse_args()

    errors: list[str] = []
    server_data = load_yaml(args.servers, errors)
    role_data = load_yaml(args.roles, errors)
    known_cards = validate_servers(server_data, errors)
    actions, _ = validate_roles(role_data, known_cards, errors)
    validate_fixtures(args.fixtures, known_cards, actions, role_data, errors)

    if errors:
        print("Validación de contratos: ERROR")
        for error in errors:
            print(f"- {error}")
        return 1
    print("Validación de contratos: OK")
    print("- 5 endpoints Streamable HTTP declarados en /mcp y con puertos acordados")
    print("- Asignaciones de roles cumplen la matriz PR2 y usan catálogos conocidos")
    print("- 4 acciones de escritura identificadas y sujetas a confirmación")
    print("- Fixtures cubren las 5 tarjetas y los 4 escenarios requeridos")
    return 0


if __name__ == "__main__":
    sys.exit(main())
