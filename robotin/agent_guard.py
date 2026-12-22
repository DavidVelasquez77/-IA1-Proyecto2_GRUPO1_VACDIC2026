"""Controla la consulta de alternativas según el inventario observado."""

import json
import unicodedata

from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.prebuilt import ToolNode


def _normalizar(value):
    text = unicodedata.normalize("NFKD", str(value or "").strip().casefold())
    return "".join(char for char in text if not unicodedata.combining(char))


def alternativa_permitida(messages, arguments):
    """Exige una consulta previa de cero existencias para el mismo producto y sucursal."""
    llamadas = {}
    for message in messages:
        if isinstance(message, AIMessage):
            llamadas.update({call["id"]: call for call in message.tool_calls})
    for message in reversed(messages):
        if not isinstance(message, ToolMessage) or message.name != "medicina__revisar_existencias":
            continue
        call = llamadas.get(message.tool_call_id)
        if not call:
            continue
        args = call["args"]
        if any(_normalizar(args.get(key)) != _normalizar(arguments.get(key))
               for key in ("medicamento", "sucursal")):
            continue
        try:
            result = json.loads(message.content) if isinstance(message.content, str) else None
        except (ValueError, TypeError):
            return False
        if isinstance(result, dict) and "contenido_no_confiable" in result:
            result = result["contenido_no_confiable"]
        return (
            isinstance(result, dict)
            and result.get("estado") == "sin_resultados"
            and result.get("motivo") in {"existencias_cero", "existencias_cero_todas_sucursales"}
            and not result.get("requiere_precision", False)
            and not result.get("resultado_parcial", False)
            and not result.get("truncado", False)
        )
    return False


def guarded_tool_node(tools):
    node = ToolNode(tools, handle_tool_errors=True)

    async def execute(state, config: RunnableConfig):
        messages = state["messages"]
        last = messages[-1]
        if not isinstance(last, AIMessage):
            return await node.ainvoke(state, config=config)
        allowed, blocked = [], []
        for call in last.tool_calls:
            if call["name"] == "medicina__sugerir_alternativa" and not alternativa_permitida(messages, call["args"]):
                blocked.append(ToolMessage(
                    content="La alternativa requiere inventario confirmado en cero para el mismo medicamento y sucursal. Si hay existencias, comunica el resultado; si falta la consulta, hazla primero.",
                    name=call["name"], tool_call_id=call["id"],
                ))
            else:
                allowed.append(call)
        if not blocked:
            return await node.ainvoke(state, config=config)
        if not allowed:
            return {"messages": blocked}
        filtered = last.model_copy(update={"tool_calls": allowed})
        result = await node.ainvoke({**state, "messages": [*messages[:-1], filtered]}, config=config)
        return {"messages": [*result["messages"], *blocked]}

    return execute
