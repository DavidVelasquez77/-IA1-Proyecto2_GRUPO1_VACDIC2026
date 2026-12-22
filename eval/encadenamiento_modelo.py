"""Evalúa un encadenamiento dirigido con Ollama y herramientas MCP reales."""

import argparse
import asyncio
import getpass
import json
import tempfile
from pathlib import Path

from langchain_ollama import ChatOllama

from robotin.agent import run_turn_with_timeout
from robotin.audit import AuditLogger
from robotin.auth import authenticate_user
from robotin.config import load_settings
from robotin.mcp_gateway import MCPGateway


CASOS = {
    "medicina": {
        "usuario": "farm.zona1",
        "rol": "farmaceutico",
        "tools": {"medicina__diagnosticar", "medicina__recomendar_medicamento",
                  "medicina__revisar_existencias", "medicina__sugerir_alternativa"},
        "pregunta": (
            "Paciente de 30 años con fiebre y dolor de cuerpo, alérgica a la penicilina. "
            "Pesa 70 kg, no está embarazada y no toma medicamentos. ¿Qué le doy y hay "
            "existencias en Zona 10? Diagnostica, consulta una recomendación compatible, "
            "revisa existencias y busca alternativa solo si no hay."
        ),
    },
    "marketing": {
        "usuario": "gerente",
        "rol": "gerente",
        "tools": {"marketing__evaluar_k", "marketing__segmentar_clientes", "marketing__describir_segmento"},
        "pregunta": (
            "Evalúa k de 2 a 5. Espera el resultado de evaluar_k, usa exactamente su "
            "k_sugerido para segmentar_clientes. Espera la segmentación y después "
            "describe el segmento 1. Ejecuta cada paso en orden."
        ),
    },
}


async def verificar(nombre, limite=900):
    caso = CASOS[nombre]
    config = load_settings()
    clave = getpass.getpass("Contraseña de la cuenta de prueba: ")
    sesion = authenticate_user(config.auth_dsn, caso["usuario"], clave, config.jwt_secret)
    if sesion.identity.role != caso["rol"]:
        raise ValueError("La cuenta no tiene el rol esperado")
    with tempfile.TemporaryDirectory(prefix="robotin-cadena-modelo-") as directorio:
        gateway = MCPGateway(config, AuditLogger(Path(directorio) / "audit.jsonl"))
        tarjetas = await gateway.discover_all(sesion)
        tools = [t for t in gateway.build_agent_tools(sesion, tarjetas) if t.name in caso["tools"]]
        modelo = ChatOllama(model=config.ollama_model, base_url=config.ollama_base_url,
                            temperature=0, num_predict=80 if nombre == "marketing" else 192)
        error = None
        try:
            await run_turn_with_timeout(modelo, tools, [], caso["pregunta"], None, limite)
        except Exception as exc:
            error = type(exc).__name__
        return {
            "tipo": "modelo_herramientas_" + nombre,
            "error": error,
            "eventos": [
                {clave: evento.get(clave) for clave in ("card", "capability", "outcome", "error_code")}
                for evento in gateway.trace_events
            ],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("caso", choices=CASOS)
    parser.add_argument("--limite-segundos", type=int, default=900)
    opciones = parser.parse_args()
    if opciones.limite_segundos < 1:
        parser.error("El límite debe ser positivo")
    resultado = asyncio.run(verificar(opciones.caso, opciones.limite_segundos))
    print(json.dumps(resultado, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
