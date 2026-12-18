from __future__ import annotations

import asyncio
import time
import unittest

import jwt
import httpx
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from langchain.mcp import MCPAdapter

from robotin.auth import Identity, issue_jwt
from robotin.mocks.server import write_call_count
from robotin_test_support import RunningMockMCP, TEST_ORIGIN, TEST_SECRET


class StreamableHttpSimulatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = RunningMockMCP("soporte").start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def _client(self, token: str) -> Client:
        return Client(StreamableHttpTransport(
            self.server.url,
            headers={"Authorization": f"Bearer {token}", "Origin": TEST_ORIGIN},
        ))

    def test_valid_jwt_discovers_and_calls_a_real_streamable_http_mock(self):
        token, _ = issue_jwt(
            Identity("27", "cliente27", "cliente", cliente_id=27),
            TEST_SECRET,
        )

        async def run():
            client = self._client(token)
            async with MCPAdapter(client) as adapter:
                tools = await adapter.list_tools()
            self.assertIn("buscar_producto", {tool.name for tool in tools})
            async with client:
                result = await client.call_tool(
                    "buscar_producto",
                    {"consulta": "fixture", "k": 5},
                    raise_on_error=True,
                )
            return result

        result = asyncio.run(run())
        self.assertFalse(result.is_error)
        self.assertEqual(write_call_count("soporte", "reindexar_catalogo"), 0)

    def test_invalid_jwt_and_jwt_without_exp_are_rejected_with_401(self):
        without_exp = jwt.encode(
            {
                "iss": "robotin",
                "sub": "27",
                "rol": "cliente",
                "cliente_id": 27,
                "iat": int(time.time()),
            },
            TEST_SECRET,
            algorithm="HS256",
        )

        async def expect_rejected(token: str) -> None:
            client = self._client(token)
            with self.assertRaises(Exception):
                async with MCPAdapter(client) as adapter:
                    await adapter.list_tools()
            response = httpx.get(
                self.server.url,
                headers={"Authorization": f"Bearer {token}", "Origin": TEST_ORIGIN},
                timeout=5,
            )
            self.assertEqual(response.status_code, 401, response.text)

        asyncio.run(expect_rejected("not.a.valid.jwt"))
        asyncio.run(expect_rejected(without_exp))


if __name__ == "__main__":
    unittest.main()
