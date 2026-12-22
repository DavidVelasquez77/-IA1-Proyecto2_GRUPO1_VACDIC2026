import unittest
from types import SimpleNamespace
from unittest.mock import patch

from robotin.agent import create_chat_model


class ClaudeProviderTests(unittest.TestCase):
    def test_claude_uses_configured_key_and_model(self):
        settings = SimpleNamespace(
            llm_provider="claude", anthropic_api_key="clave-ficticia",
            anthropic_model="modelo-de-prueba",
        )
        with patch("langchain_anthropic.ChatAnthropic") as model:
            self.assertIs(create_chat_model(settings), model.return_value)
        model.assert_called_once_with(
            model="modelo-de-prueba", api_key="clave-ficticia", max_tokens=2048,
        )

    def test_missing_key_uses_local_ollama(self):
        settings = SimpleNamespace(llm_provider="claude", anthropic_api_key=None)
        with patch("robotin.agent._ollama_model") as ollama:
            self.assertIs(create_chat_model(settings), ollama.return_value)




class ClaudeSdkTests(unittest.TestCase):
    def test_real_sdk_binds_tools_without_network(self):
        from langchain_core.tools import tool

        @tool
        def consultar(nombre: str) -> str:
            """Consulta un nombre ficticio."""
            return nombre

        settings = SimpleNamespace(
            llm_provider="claude", anthropic_api_key="clave-ficticia",
            anthropic_model="claude-sonnet-5-6",
        )
        model = create_chat_model(settings)
        self.assertIsNotNone(model.bind_tools([consultar]))

if __name__ == "__main__":
    unittest.main()
