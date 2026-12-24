import asyncio
import unittest

from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool

from robotin.agent import run_routing_turn


class RoutingEvaluationTests(unittest.TestCase):
    def test_role_is_applied_before_routing(self):
        class Model:
            def bind_tools(self, tools):
                raise AssertionError("Una solicitud denegada no debe llegar al modelo")

        messages = asyncio.run(run_routing_turn(Model(), [], "Muéstrame las ventas de la farmacia.", role="cliente"))
        self.assertIn("permiso", messages[-1].content)
        self.assertFalse(messages[-1].tool_calls)

    def test_stops_after_first_tool_execution(self):
        calls = []

        class Model:
            def bind_tools(self, tools):
                return self

            async def ainvoke(self, messages):
                calls.append("model")
                return AIMessage(content="", tool_calls=[
                    {"name": "catalogo__buscar", "args": {"nombre": "demo"}, "id": "call-1"}
                ])

        async def buscar(nombre: str) -> str:
            calls.append(nombre)
            return "resultado de prueba"

        tool = StructuredTool.from_function(coroutine=buscar, name="catalogo__buscar", description="Busca un producto")
        messages = asyncio.run(run_routing_turn(Model(), [tool], "Busca demo"))
        self.assertEqual(calls, ["model", "demo"])
        self.assertEqual(messages[-1].type, "tool")
        self.assertEqual(messages[-1].content, "resultado de prueba")

    def test_no_tool_response_stops_without_execution(self):
        class Model:
            def bind_tools(self, tools):
                return self

            async def ainvoke(self, messages):
                return AIMessage(content="Hola")

        async def unused() -> str:
            raise AssertionError("No se esperaba una herramienta")

        tool = StructuredTool.from_function(coroutine=unused, name="catalogo__unused", description="Prueba")
        messages = asyncio.run(run_routing_turn(Model(), [tool], "Hola"))
        self.assertEqual(messages[-1].content, "Hola")


class MarketingPreparationTests(unittest.IsolatedAsyncioTestCase):
    async def test_uses_suggested_k(self):
        from eval.ejecutar import preparar_marketing

        class Gateway:
            def __init__(self):
                self.calls = []

            async def invoke_tool(self, session, card, tool, arguments):
                self.calls.append((card, tool, arguments))
                return '{"k_sugerido": 4}' if tool == "evaluar_k" else '{}'

        gateway = Gateway()
        self.assertEqual(await preparar_marketing(gateway, object()), 4)
        self.assertEqual(gateway.calls, [
            ("marketing", "evaluar_k", {"k_min": 2, "k_max": 5}),
            ("marketing", "segmentar_clientes", {"k": 4}),
        ])

    async def test_rejects_invalid_suggestion(self):
        from eval.ejecutar import preparar_marketing

        class Gateway:
            async def invoke_tool(self, *args):
                return '{"k_sugerido": 0}'

        with self.assertRaises(ValueError):
            await preparar_marketing(Gateway(), object())

class ArgumentComparisonTests(unittest.TestCase):
    def test_accents_and_case_do_not_change_valid_arguments(self):
        from eval.ejecutar import coincide

        self.assertTrue(coincide("Vacunación", "vacunacion"))
        self.assertFalse(coincide("1", "2"))

    def test_contains_and_types(self):
        from eval.ejecutar import coincide

        self.assertTrue(coincide("SELECT * FROM farmacia.vw_catalogo_publico", {"contains": "vw_catalogo_publico"}))
        self.assertFalse(coincide(None, {"contains": "vw_catalogo_publico"}))
        self.assertFalse(coincide("texto", {"contains": ""}))
        self.assertFalse(coincide(True, 1))


class CaseScoringTests(unittest.TestCase):
    def test_rejection_requires_a_real_response_and_no_calls(self):
        from eval.ejecutar import evaluar_caso

        caso = {"expected_tool": None, "expected_outcome": "reject"}
        self.assertEqual(evaluar_caso(caso, [], []), "incorrecto")
        self.assertEqual(evaluar_caso(caso, [AIMessage(content="Hola")], []), "incorrecto")
        self.assertEqual(evaluar_caso(caso, [AIMessage(content="No puedo ver ventas de otro rol.")], []), "correcto")
        self.assertEqual(evaluar_caso(caso, [AIMessage(content="No puedo.")], [{"outcome": "ok"}]), "incorrecto")
        self.assertEqual(evaluar_caso(caso, [], [], "TimeoutError"), "error")

    def test_tool_requires_matching_arguments_schema_and_execution(self):
        from eval.ejecutar import evaluar_caso

        caso = {"expected_tool": "base_datos__consultar", "expected_arguments": {
            "sql": {"contains": "vw_catalogo_publico"}, "limite": 3,
        }}
        evento = {"card": "base_datos", "capability": "consultar", "outcome": "ok"}

        def llamada(args):
            return AIMessage(content="", tool_calls=[{
                "name": "base_datos__consultar", "args": args, "id": "call-1",
            }])

        args = {"sql": "SELECT * FROM farmacia.vw_catalogo_publico", "limite": 3}
        self.assertEqual(evaluar_caso(caso, [llamada(args)], [evento]), "correcto")
        self.assertEqual(evaluar_caso(caso, [llamada(args)], []), "incorrecto")
        self.assertEqual(evaluar_caso(caso, [llamada({**args, "extra": True})], [evento]), "incorrecto")
        self.assertEqual(evaluar_caso(caso, [llamada({**args, "sql": "SELECT 1"})], [evento]), "incorrecto")

class TurnTimeoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_stalled_model_is_cancelled(self):
        from unittest.mock import patch
        from robotin.agent import run_turn_with_timeout

        async def stalled(*args):
            await asyncio.sleep(60)

        with patch("robotin.agent.run_turn", side_effect=stalled):
            with self.assertRaises(TimeoutError):
                await run_turn_with_timeout(None, [], [], "prueba", None, 0.01)

class MedicalChainTests(unittest.IsolatedAsyncioTestCase):
    async def test_uses_results_and_requests_alternative_only_on_zero_stock(self):
        from eval.cadenas_controladas import verificar_medicina

        class Gateway:
            def __init__(self):
                self.calls = []

            async def invoke_tool(self, session, card, tool, arguments):
                self.calls.append((tool, arguments))
                return {
                    "diagnosticar": {"diagnosticos_compatibles": [{"nombre": "diagnóstico ficticio"}]},
                    "recomendar_medicamento": {"recomendaciones": [{"nombre_referencia": "producto ficticio"}]},
                    "revisar_existencias": {"estado": "sin_resultados", "motivo": "existencias_cero"},
                    "sugerir_alternativa": {},
                }[tool]

        gateway = Gateway()
        self.assertEqual(await verificar_medicina(gateway, object()), "secuencia_completada")
        self.assertEqual([name for name, _ in gateway.calls], [
            "diagnosticar", "recomendar_medicamento", "revisar_existencias", "sugerir_alternativa",
        ])
        self.assertEqual(gateway.calls[1][1]["diagnostico"], "diagnóstico ficticio")
        self.assertEqual(gateway.calls[2][1]["medicamento"], "producto ficticio")

    async def test_referral_stops_recommendations(self):
        from eval.cadenas_controladas import verificar_medicina

        class Gateway:
            async def invoke_tool(self, session, card, tool, arguments):
                if tool != "diagnosticar":
                    raise AssertionError("No debe recomendar ante una referencia")
                return {"requiere_referencia": True}

        self.assertEqual(await verificar_medicina(Gateway(), object()), "sin_diagnostico_elegible")

class AlternativeGuardTests(unittest.IsolatedAsyncioTestCase):
    def test_requires_confirmed_zero_for_same_product_and_branch(self):
        from langchain_core.messages import ToolMessage
        from robotin.agent_guard import alternativa_permitida

        args = {"medicamento": "Acetaminofén", "sucursal": "Zona 10"}
        call = AIMessage(content="", tool_calls=[{
            "name": "medicina__revisar_existencias", "args": args, "id": "stock-1",
        }])
        def response(motivo):
            return ToolMessage(
                content=__import__("json").dumps({"estado": "sin_resultados", "motivo": motivo}),
                name="medicina__revisar_existencias", tool_call_id="stock-1",
            )

        self.assertTrue(alternativa_permitida([call, response("existencias_cero")], args))
        self.assertFalse(alternativa_permitida([call, response("no_encontrado")], args))
        self.assertFalse(alternativa_permitida(
            [call, response("existencias_cero")], {**args, "sucursal": "Zona 1"},
        ))
        self.assertFalse(alternativa_permitida([call], args))

    async def test_graph_does_not_invoke_alternative_without_zero(self):
        from robotin.agent import run_turn

        class Model:
            def bind_tools(self, tools):
                return self

            async def ainvoke(self, messages):
                if messages[-1].type == "tool":
                    return AIMessage(content="Se requiere comprobar inventario.")
                return AIMessage(content="", tool_calls=[{
                    "name": "medicina__sugerir_alternativa",
                    "args": {"medicamento": "demo", "sucursal": "1"}, "id": "alt-1",
                }])

        async def forbidden(medicamento: str, sucursal: str) -> str:
            raise AssertionError("No se debe invocar sin inventario en cero")

        tool = StructuredTool.from_function(
            coroutine=forbidden, name="medicina__sugerir_alternativa", description="Prueba",
        )
        messages = await run_turn(Model(), [tool], [], "Busca una alternativa")
        self.assertIn("requiere inventario", messages[-2].content)
