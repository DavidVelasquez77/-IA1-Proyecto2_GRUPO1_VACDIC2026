"""Comprueba secuencias de lectura con servidores MCP reales y cuentas de prueba."""

import argparse
import asyncio
import getpass
import json
import tempfile
from pathlib import Path

from eval.ejecutar import preparar_marketing
from robotin.audit import AuditLogger
from robotin.auth import authenticate_user
from robotin.config import load_settings
from robotin.mcp_gateway import MCPGateway


def unpack(value):
    return json.loads(value) if isinstance(value, str) else value


async def verificar_medicina(gateway, sesion):
    paciente = {
        "edad": 30, "peso_kg": 70, "embarazo": False,
        "alergias": ["penicilina"], "medicamentos_actuales": [],
    }
    diagnostico = unpack(await gateway.invoke_tool(
        sesion, "medicina", "diagnosticar",
        {"sintomas": ["fiebre", "dolor de cuerpo"], **paciente},
    ))
    if diagnostico.get("requiere_referencia") or not diagnostico.get("diagnosticos_compatibles"):
        return "sin_diagnostico_elegible"
    recomendacion = unpack(await gateway.invoke_tool(
        sesion, "medicina", "recomendar_medicamento",
        {"diagnostico": diagnostico["diagnosticos_compatibles"][0]["nombre"], **paciente},
    ))
    if recomendacion.get("requiere_referencia") or not recomendacion.get("recomendaciones"):
        return "sin_recomendacion_elegible"
    medicamento = recomendacion["recomendaciones"][0]["nombre_referencia"]
    inventario = unpack(await gateway.invoke_tool(
        sesion, "medicina", "revisar_existencias",
        {"medicamento": medicamento, "sucursal": "Zona 10"},
    ))
    if (inventario.get("estado") == "sin_resultados"
            and inventario.get("motivo") in {"existencias_cero", "existencias_cero_todas_sucursales"}
            and not inventario.get("requiere_precision") and not inventario.get("resultado_parcial")
            and not inventario.get("truncado")):
        await gateway.invoke_tool(sesion, "medicina", "sugerir_alternativa", {
            "medicamento": medicamento, "sucursal": "Zona 10", "datos_del_paciente": paciente,
        })
    return "secuencia_completada"


async def verificar(nombre):
    config = load_settings()
    usuario, rol = ("gerente", "gerente") if nombre == "marketing" else ("farm.zona1", "farmaceutico")
    clave = getpass.getpass("Contraseña de la cuenta de prueba: ")
    sesion = authenticate_user(config.auth_dsn, usuario, clave, config.jwt_secret)
    if sesion.identity.role != rol:
        raise ValueError("La cuenta de prueba tiene un rol inesperado")

    with tempfile.TemporaryDirectory(prefix="robotin-cadena-") as directorio:
        gateway = MCPGateway(config, AuditLogger(Path(directorio) / "audit.jsonl"))
        extras = {}
        if nombre == "marketing":
            extras["k_sugerido"] = await preparar_marketing(gateway, sesion)
            await gateway.invoke_tool(sesion, "marketing", "describir_segmento", {"segmento_id": 1})
        else:
            extras["estado"] = await verificar_medicina(gateway, sesion)
        return {
            "tipo": "secuencia_controlada_sin_modelo",
            **extras,
            "eventos": [
                {clave: evento.get(clave) for clave in ("card", "capability", "outcome", "error_code")}
                for evento in gateway.trace_events
            ],
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("caso", choices=("marketing", "medicina"))
    opciones = parser.parse_args()
    print(json.dumps(asyncio.run(verificar(opciones.caso)), ensure_ascii=False, indent=2))
