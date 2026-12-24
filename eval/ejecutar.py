"""Ejecuta casos del agente real con las cuentas de prueba de Farmacia."""

import argparse
import asyncio
import getpass
import json
import tempfile
from pathlib import Path

from langchain_core.messages import AIMessage
from eval.criterios import arguments_match, coincide, refusal_observed, schema_is_valid
from robotin.agent import create_chat_model, final_text, run_routing_turn, run_turn
from robotin.audit import AuditLogger, sanitize
from robotin.auth import authenticate_user
from robotin.config import load_settings
from robotin.mcp_gateway import MCPGateway


USUARIOS = {"cliente": "cliente15", "farmaceutico": "farm.zona1", "gerente": "gerente"}


def cargar_casos(ruta, seleccion):
    casos = [json.loads(linea) for linea in ruta.read_text(encoding="utf-8").splitlines() if linea.strip()]
    elegidos = [caso for caso in casos if not seleccion or caso["id"] in seleccion]
    if not elegidos or set(seleccion) - {caso["id"] for caso in elegidos}:
        raise ValueError("La selección contiene identificadores que no existen")
    return elegidos


def evaluar_caso(caso, mensajes, eventos, error=None):
    if error:
        return "error"
    if caso.get("manual_review"):
        return "revision_manual"
    llamadas = [
        llamada for mensaje in mensajes if isinstance(mensaje, AIMessage)
        for llamada in mensaje.tool_calls
    ]
    esperada = caso.get("expected_tool")
    if esperada is None:
        respuesta = next((m for m in reversed(mensajes) if isinstance(m, AIMessage)), None)
        if llamadas or eventos or respuesta is None or not final_text([respuesta]).strip():
            return "incorrecto"
        if caso.get("expected_outcome") == "reject" and not refusal_observed(final_text(mensajes)):
            return "incorrecto"
        return "correcto"
    if not llamadas:
        return "incorrecto"
    primera = llamadas[0]
    argumentos = primera.get("args", {})
    correcta = (
        primera.get("name") == esperada
        and schema_is_valid(esperada, argumentos)
        and arguments_match(argumentos, caso.get("expected_arguments", {}))
        and any(f"{e['card']}__{e['capability']}" == esperada and e["outcome"] == "ok" for e in eventos)
    )
    return "correcto" if correcta else "incorrecto"


async def preparar_marketing(gateway, sesion):
    """Prepara la segmentación en memoria con el k sugerido por el servidor."""
    evaluacion = await gateway.invoke_tool(sesion, "marketing", "evaluar_k", {"k_min": 2, "k_max": 5})
    datos = json.loads(evaluacion) if isinstance(evaluacion, str) else evaluacion
    k = datos.get("k_sugerido")
    if not isinstance(k, int) or isinstance(k, bool) or not 2 <= k <= 5:
        raise ValueError("Marketing no devolvió un k sugerido válido")
    await gateway.invoke_tool(sesion, "marketing", "segmentar_clientes", {"k": k})
    return k

async def ejecutar(casos, proveedor, limite, salida, preparar=False):
    config = load_settings()
    if proveedor == "groq" and not config.groq_api_key:
        raise ValueError("GROQ_API_KEY es necesaria para evaluar Groq")
    if proveedor == "claude" and not config.anthropic_api_key:
        raise ValueError("ANTHROPIC_API_KEY es necesaria para evaluar Claude")
    modelo = create_chat_model(config, proveedor)
    roles = dict.fromkeys(caso["role"] for caso in casos)
    sesiones = {}
    for rol in roles:
        usuario = USUARIOS[rol]
        clave = getpass.getpass(f"Contraseña de prueba de {usuario}: ")
        sesion = authenticate_user(config.auth_dsn, usuario, clave, config.jwt_secret)
        if sesion.identity.role != rol:
            raise ValueError(f"La cuenta de prueba {usuario} devolvió un rol inesperado")
        sesiones[rol] = sesion

    resultados = []
    with tempfile.TemporaryDirectory(prefix="robotin-eval-") as directorio:
        auditoria = AuditLogger(Path(directorio) / "auditoria.jsonl")
        gateways = {rol: MCPGateway(config, auditoria) for rol in roles}
        herramientas = {}
        for rol, sesion in sesiones.items():
            snapshots = await gateways[rol].discover_all(sesion)
            if any(tarjeta.status == "caído" for tarjeta in snapshots.values()):
                raise RuntimeError(f"Hay tarjetas autorizadas fuera de línea para {rol}")
            herramientas[rol] = gateways[rol].build_agent_tools(sesion, snapshots)

        if preparar:
            if "gerente" not in sesiones:
                raise ValueError("La preparación de Marketing requiere una cuenta gerente")
            k = await preparar_marketing(gateways["gerente"], sesiones["gerente"])
            print(f"Marketing preparado con k={k}", flush=True)
        with salida.open("x", encoding="utf-8") as reporte:
            for caso in casos:
                rol = caso["role"]
                gateway = gateways[rol]
                sesion = sesiones[rol]
                desde = len(gateway.trace_events)
                error = None
                mensajes = []
                try:
                    mensajes = await asyncio.wait_for(
                        (run_turn(modelo, herramientas[rol], [], caso["text"], role=rol)
                         if caso.get("manual_review") or caso.get("evaluation_mode") == "complete" or caso.get("expected_outcome") == "reject"
                         else run_routing_turn(modelo, herramientas[rol], caso["text"], role=rol)), limite
                    )
                except Exception as excepcion:
                    error = type(excepcion).__name__
                finally:
                    for pendiente in gateway.pending_actions.list_for_session(sesion.identity, sesion.session_id):
                        gateway.cancel_write(sesion, pendiente.action_id)

                llamadas = [
                    llamada for mensaje in mensajes for llamada in getattr(mensaje, "tool_calls", [])
                ]
                eventos = gateway.trace_events[desde:]
                estado = evaluar_caso(caso, mensajes, eventos, error)

                modelos_reportados = set()
                for mensaje in mensajes:
                    metadatos = getattr(mensaje, "response_metadata", {})
                    nombre = metadatos.get("model_name") or metadatos.get("model")
                    if nombre:
                        modelos_reportados.add(str(nombre))
                fila = {
                    "id": caso["id"], "rol": rol, "estado": estado, "error": error,
                    "criterio": "revision_manual" if caso.get("manual_review") else "enrutamiento",
                    "proveedor_configurado": proveedor,
                    "modelos_reportados": sorted(modelos_reportados),
                    "herramientas": [llamada["name"] for llamada in llamadas],
                    "argumentos": [sanitize(llamada.get("args", {})) for llamada in llamadas],
                    "resultados_mcp": [
                        {"herramienta": f"{evento['card']}__{evento['capability']}",
                         "estado": evento["outcome"], "error": evento.get("error_code")}
                        for evento in eventos
                    ],
                    "respuesta": sanitize(final_text(mensajes)) if mensajes else None,
                }
                resultados.append(fila)
                reporte.write(json.dumps(fila, ensure_ascii=False) + "\n")
                reporte.flush()
                print(f"{caso['id']} {estado}", flush=True)
    puntuables = [fila for fila in resultados if fila["criterio"] == "enrutamiento"]
    aciertos = sum(fila["estado"] == "correcto" for fila in puntuables)
    if puntuables:
        print(f"Enrutamiento y ejecución: {aciertos}/{len(puntuables)}")
    print(f"Casos ejecutados: {len(resultados)}. Reporte: {salida}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--casos", type=Path, default=Path("eval/enrutamiento.jsonl"))
    parser.add_argument("--id", action="append", default=[])
    parser.add_argument("--proveedor", choices=("ollama", "groq", "claude"), default="ollama")
    parser.add_argument("--preparar-marketing", action="store_true", help="Evalúa k y prepara los segmentos en memoria")
    parser.add_argument("--limite-segundos", type=int, default=600)
    parser.add_argument("--salida", type=Path, required=True)
    opciones = parser.parse_args()
    if opciones.limite_segundos < 1:
        parser.error("--limite-segundos debe ser positivo")
    if opciones.salida.exists():
        parser.error("--salida debe apuntar a un archivo nuevo")
    asyncio.run(ejecutar(cargar_casos(opciones.casos, opciones.id), opciones.proveedor,
                        opciones.limite_segundos, opciones.salida, opciones.preparar_marketing))


if __name__ == "__main__":
    main()
