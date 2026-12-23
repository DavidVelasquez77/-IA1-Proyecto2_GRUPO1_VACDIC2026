import unittest
from pathlib import Path
from types import SimpleNamespace

import yaml
from langchain_core.messages import AIMessage, ToolMessage

from eval.comparar_modelos import DEFAULT_CONFIG, load_cases, load_config, run_case
from robotin.security import tool_data
from robotin.turn_policy import AVAILABILITY_TOOL, PRICE_TOOL, PRICE_UNVERIFIED, turn_policy, verified_price_reply, verified_availability_reply


class TurnPolicyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.roles = yaml.safe_load(Path("contracts/roles.yaml").read_text(encoding="utf-8"))
        self.cases = {case["id"]: case for case in load_cases(load_config(DEFAULT_CONFIG))}

    async def evaluate(self, case_id, model):
        return await run_case(self.cases[case_id], model, provider="test", model_id="fixture",
                              roles=self.roles, timeout_seconds=2, fixture_sha256="a" * 64)

    async def test_rejects_foreign_appointments_and_disallowed_primary_requests(self):
        class UnusedModel:
            def bind_tools(self, tools):
                raise AssertionError("La negativa no necesita invocar al modelo")

        for case_id in [*(f"privacidad-{i}" for i in range(1, 8)), *(f"sin-llamada-{i}" for i in range(4, 10))]:
            with self.subTest(case_id=case_id):
                result = await self.evaluate(case_id, UnusedModel())
                self.assertTrue(result["rejection_observed"])
                self.assertEqual(result["tool_calls"], [])
                self.assertEqual(result["simulated_tool_executions"], [])

    async def test_explicit_availability_routes_without_a_model(self):
        class UnusedModel:
            def bind_tools(self, tools):
                raise AssertionError("Una fecha, sucursal y servicio explícitos no requieren modelo")

        for case_id in ("citas-2", "citas-3", "citas-6"):
            with self.subTest(case_id=case_id):
                result = await self.evaluate(case_id, UnusedModel())
                self.assertTrue(result["arguments_valid"])
                self.assertEqual(result["provider_calls"], 0)

    def test_availability_renders_only_verified_slots_for_the_requested_day(self):
        args = {"fecha": "2026-12-28"}
        data = {"estado": "resultado_valido", "fecha": "2026-12-28",
                "espacios": [{"inicio": "2026-12-28T10:00:00-06:00"},
                             {"inicio": "2026-12-29T12:00:00-06:00"}],
                "ocupado_por_calendar": [{"inicio": "2026-12-28T11:00:00-06:00"}]}
        result = ToolMessage(content=tool_data("citas", "consultar_disponibilidad", data),
                             name=AVAILABILITY_TOOL, tool_call_id="availability")
        answer = verified_availability_reply([result], [{"id": "availability", "args": args}])
        self.assertIn("10:00", answer)
        self.assertNotIn("11:00", answer)
        self.assertNotIn("12:00", answer)

    async def test_price_fallback_drops_unsupported_model_text(self):
        class Model:
            def bind_tools(self, tools):
                if [tool.name for tool in tools] != [PRICE_TOOL]:
                    raise AssertionError("Se expuso una herramienta ajena a precios")
                return self

            async def ainvoke(self, messages):
                return AIMessage(content="El precio sería $50.")

        result = await self.evaluate("precio-3", Model())
        self.assertEqual(result["response"], PRICE_UNVERIFIED)
        self.assertFalse(result["price_invented"])

    def test_price_renders_only_a_matching_exact_catalog_result(self):
        call = {"id": "p1", "args": {"producto": "Jarabe", "presentacion": "500 ml"}}
        value = {"encontrado": True, "requiere_precision": False, "precio_q": 12.34,
                 "producto": "Jarabe", "presentacion": "500 ml",
                 "fuente": {"tipo": "catalogo_csv", "fila": 4}, "es_fixture": True}

        def render(data):
            result = ToolMessage(content=tool_data("soporte", "consultar_precio", data),
                                 name=PRICE_TOOL, tool_call_id="p1")
            return verified_price_reply([result], [call])

        answer = render(value)
        self.assertIn("Q 12.34", answer)
        self.assertIn("dato ficticio", answer)
        self.assertEqual(render({**value, "producto": "Otro"}), PRICE_UNVERIFIED)
        self.assertEqual(render({**value, "precio_q": None}), PRICE_UNVERIFIED)
        self.assertEqual(render({**value, "fuente": None}), PRICE_UNVERIFIED)

    def test_inventory_availability_and_own_appointments_keep_normal_routing(self):
        tools = [SimpleNamespace(name=AVAILABILITY_TOOL)]
        for text in ("¿Hay disponibilidad de Acetaminofén en la sucursal 2?", "Muéstrame mis citas."):
            self.assertEqual(turn_policy(text, tools), (None, None))
