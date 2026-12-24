"""Aplica las reglas R01-R25 a las cinco tablas. Cada fila termina en un único destino."""

from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from . import normalizar as nz
from .esquema import DOMINIOS, ORDEN, TABLAS, Columna, Tabla

DESTINOS = ("conservada", "descartada", "cuarentena")


class TablaRechazada(Exception):
    """R01: el encabezado no coincide con el diccionario; la etapa debe fallar."""

    def __init__(self, tabla: str, esperadas: list[str], recibidas: list[str]) -> None:
        self.tabla = tabla
        self.esperadas = esperadas
        self.recibidas = recibidas
        super().__init__(f"ESQUEMA_INVALIDO en {tabla}: se esperaba {esperadas} y llegó {recibidas}")


@dataclass
class Evento:
    regla_id: str
    tabla: str
    accion: str
    llave: Any
    motivo: str


@dataclass
class Fila:
    numero: int
    crudo: dict[str, str]
    valores: dict[str, str] = field(default_factory=dict)
    destino: str = "conservada"
    decision: Evento | None = None
    correcciones: list[Evento] = field(default_factory=list)

    @property
    def corregida(self) -> bool:
        return self.destino == "conservada" and bool(self.correcciones)


@dataclass
class ResultadoTabla:
    tabla: Tabla
    filas: list[Fila]

    def destino(self, nombre: str) -> list[Fila]:
        return [f for f in self.filas if f.destino == nombre]

    def conteos(self) -> dict[str, int]:
        return {
            "filas_entrada": len(self.filas),
            "conservadas": len(self.destino("conservada")),
            "corregidas": sum(1 for f in self.filas if f.corregida),
            "descartadas": len(self.destino("descartada")),
            "cuarentena": len(self.destino("cuarentena")),
        }


@dataclass
class ResultadoLimpieza:
    tablas: dict[str, ResultadoTabla]
    reportes: list[Evento]
    no_evaluadas: list[dict[str, str]]

    def eventos(self) -> list[Evento]:
        """Decisiones de filas, correcciones de filas conservadas y reportes, sin contar dos veces."""
        salida: list[Evento] = []
        for nombre in ORDEN:
            resultado = self.tablas.get(nombre)
            if resultado is None:
                continue
            for fila in resultado.filas:
                if fila.decision is not None:
                    salida.append(fila.decision)
                elif fila.destino == "conservada":
                    salida.extend(fila.correcciones)
        return salida + self.reportes


@dataclass
class Parametros:
    formatos_fecha: list[str]
    fecha_corte: date
    equivalencias: dict[tuple[str, str, str], str] = field(default_factory=dict)
    atipico_factor_iqr: float = 3.0
    atipico_veces_mediana: float = 5.0
    tolerancia_total: Decimal = Decimal("0.01")


def _clave_equivalencia(valor: str) -> str:
    return nz.sin_acentos(valor).casefold()


def cargar_equivalencias(filas: list[dict[str, str]]) -> dict[tuple[str, str, str], str]:
    return {
        (f["tabla"], f["campo"], _clave_equivalencia(nz.texto(f["valor_original"]) or "")): f["valor_normalizado"]
        for f in filas
    }


class _Rechazo(Exception):
    def __init__(self, destino: str, regla: str, motivo: str) -> None:
        self.destino = destino
        self.regla = regla
        self.motivo = motivo


def _mostrar(tabla: Tabla, columna: Columna, valor: str) -> str:
    """Los valores de cliente y de columnas PII no se copian a los motivos."""
    if columna.pii or tabla.nombre == "cliente":
        return ""
    return f" ('{valor}')"


class Limpiador:
    def __init__(self, parametros: Parametros) -> None:
        self.p = parametros
        self.fin_corte = datetime.combine(parametros.fecha_corte + timedelta(days=1), time(0), tzinfo=nz.ZONA)

    # Normalización por campo
    def _campo(self, tabla: Tabla, col: Columna, fila: Fila, llave: Any) -> str:
        crudo = fila.crudo.get(col.nombre, "")
        valor = nz.texto(crudo)

        def corregir(regla: str, motivo: str) -> None:
            fila.correcciones.append(Evento(regla, tabla.nombre, "corregir", llave, motivo))

        def anular(regla: str, motivo: str) -> str:
            fila.correcciones.append(Evento(regla, tabla.nombre, "anular_campo", llave, motivo))
            return ""

        if valor is None:
            if col.obligatoria:
                raise _Rechazo("descartada", "R10", f"{col.nombre} vacío en campo obligatorio.")
            return ""

        if col.tipo == "entero":
            try:
                numero = nz.entero(valor)
            except nz.ValorInvalido:
                raise _Rechazo("descartada", "R02", f"{col.nombre} no es un entero exacto{_mostrar(tabla, col, valor)}.") from None
            if col.minimo is not None and (numero <= col.minimo if col.minimo_exclusivo else numero < col.minimo):
                regla = "R18" if col.nombre == "cantidad" else "R20"
                raise _Rechazo("descartada", regla, f"{col.nombre} {numero} contradice el esquema.")
            salida = str(numero)
            if salida != crudo:
                corregir("R02", f"{col.nombre} convertido a entero exacto.")
            return salida

        if col.tipo == "decimal":
            try:
                numero = nz.decimal(valor)
            except nz.ValorInvalido:
                raise _Rechazo("descartada", "R20", f"{col.nombre} no es numérico{_mostrar(tabla, col, valor)}.") from None
            if col.maximo is not None and not (col.minimo <= numero <= col.maximo):
                raise _Rechazo("descartada", "R19", f"{col.nombre} {numero} fuera del rango {col.minimo}-{col.maximo}.")
            if col.minimo is not None and (numero <= col.minimo if col.minimo_exclusivo else numero < col.minimo):
                raise _Rechazo("descartada", "R20", f"{col.nombre} {numero} contradice el esquema.")
            salida = f"{numero:.2f}"
            if salida != crudo and Decimal(salida) != _decimal_o_none(crudo):
                corregir("R03", f"{col.nombre} normalizado a dos decimales.")
            return salida

        if col.tipo == "booleano":
            try:
                salida = "true" if nz.booleano(valor) else "false"
            except nz.ValorInvalido:
                if col.obligatoria:
                    raise _Rechazo("descartada", "R08", f"{col.nombre} no es un booleano reconocido{_mostrar(tabla, col, valor)}.") from None
                return anular("R08", f"{col.nombre} no reconocido; se deja nulo.")
            if salida != crudo:
                corregir("R08", f"{col.nombre} mapeado a {salida} con la tabla de booleanos.")
            return salida

        if col.tipo in ("fecha", "timestamp"):
            return self._fecha(tabla, col, valor, crudo, corregir, anular)

        if col.tipo == "correo":
            if not nz.correo_valido(valor):
                return anular("R24", f"{col.nombre} con formato inválido; se deja nulo.")
            return valor

        # Texto y dimensiones: espacios (R03) y equivalencias declaradas (R09/R16).
        salida = valor
        if valor != crudo:
            corregir("R03", f"Espacios repetidos en {col.nombre}.")
        equivalente = self.p.equivalencias.get((tabla.nombre, col.nombre, _clave_equivalencia(valor)))
        if equivalente is not None and equivalente != valor:
            regla = "R16" if col.tipo == "texto" else "R09"
            corregir(regla, f"{col.nombre} unificado con la tabla de equivalencias.")
            salida = equivalente
        dominio = DOMINIOS.get((tabla.nombre, col.nombre))
        if dominio is not None and salida not in dominio:
            self._desconocidos[(tabla.nombre, col.nombre)].append(llave)
        return salida

    def _fecha(self, tabla: Tabla, col: Columna, valor: str, crudo: str, corregir, anular) -> str:
        destino_error = "cuarentena" if col.obligatoria else None
        try:
            momento = nz.momento(valor, self.p.formatos_fecha)
        except nz.FechaImposible:
            if destino_error:
                raise _Rechazo(destino_error, "R05", f"{col.nombre} imposible{_mostrar(tabla, col, valor)}; queda para revisión.") from None
            return anular("R05", f"{col.nombre} imposible; se deja nulo para revisión.")
        except nz.FechaAmbigua as error:
            lecturas = f" Lecturas posibles: {', '.join(error.interpretaciones)}." if error.interpretaciones and tabla.nombre != "cliente" else ""
            if destino_error:
                raise _Rechazo(destino_error, "R06", f"{col.nombre} ambigua{_mostrar(tabla, col, valor)}.{lecturas}") from None
            return anular("R06", f"{col.nombre} ambigua; se deja nulo para revisión.")
        if (tabla.nombre, col.nombre) == ("venta", "fecha") and momento >= self.fin_corte:
            raise _Rechazo("cuarentena", "R07", f"fecha posterior al corte {self.p.fecha_corte.isoformat()}.")
        if (tabla.nombre, col.nombre) == ("cliente", "fecha_nacimiento"):
            if momento.date() > self.p.fecha_corte or momento.date() < self.p.fecha_corte.replace(year=self.p.fecha_corte.year - 120):
                return anular("R07", "fecha_nacimiento fuera de rango (futura o edad mayor a 120); se deja nulo.")
        salida = momento.isoformat() if col.tipo == "timestamp" else momento.date().isoformat()
        if salida != crudo:
            corregir("R04", f"{col.nombre} convertida a ISO 8601.")
        return salida

    # Tabla
    def tabla(self, tabla: Tabla, encabezado: list[str], filas: list[dict[str, str]]) -> ResultadoTabla:
        if encabezado != tabla.encabezado:
            raise TablaRechazada(tabla.nombre, tabla.encabezado, encabezado)
        resultado = ResultadoTabla(tabla, [Fila(i + 1, dict(f)) for i, f in enumerate(filas)])
        for fila in resultado.filas:
            llave = _llave(fila.crudo.get(tabla.pk, ""))
            try:
                fila.valores = {c.nombre: self._campo(tabla, c, fila, llave) for c in tabla.columnas}
            except _Rechazo as rechazo:
                fila.destino = rechazo.destino
                accion = "descartar" if rechazo.destino == "descartada" else "cuarentena"
                fila.decision = Evento(rechazo.regla, tabla.nombre, accion, llave, rechazo.motivo)
        self._duplicados(resultado)
        return resultado

    def _duplicados(self, resultado: ResultadoTabla) -> None:
        tabla = resultado.tabla
        exactas: dict[tuple, Fila] = {}
        logicas: dict[tuple, Fila] = {}
        for fila in resultado.destino("conservada"):
            llave = _llave(fila.valores[tabla.pk])
            exacta = tuple(fila.crudo.get(c, "") for c in tabla.encabezado)
            logica = tuple(nz.sin_acentos(fila.valores[c]).casefold() for c in tabla.encabezado)
            if exacta in exactas:
                self._decidir(fila, "descartada", Evento("R12", tabla.nombre, "descartar", llave, "Duplicado exacto; se conserva una fila."))
            elif logica in logicas:
                self._decidir(fila, "descartada", Evento("R13", tabla.nombre, "descartar", llave, "Duplicado lógico tras normalizar; se conserva una fila."))
            else:
                exactas[exacta] = fila
                logicas[logica] = fila
        por_llave: dict[str, list[Fila]] = defaultdict(list)
        for fila in resultado.destino("conservada"):
            por_llave[fila.valores[tabla.pk]].append(fila)
        for llave, grupo in por_llave.items():
            if len(grupo) > 1:
                motivo = f"{len(grupo)} filas con {tabla.pk} {llave} y datos incompatibles: todas a cuarentena."
                for fila in grupo:
                    self._decidir(fila, "cuarentena", Evento("R14", tabla.nombre, "cuarentena", int(llave), motivo))

    @staticmethod
    def _decidir(fila: Fila, destino: str, evento: Evento) -> None:
        fila.destino = destino
        fila.decision = evento

    # Conjunto
    def limpiar(self, entradas: dict[str, tuple[list[str], list[dict[str, str]]]]) -> ResultadoLimpieza:
        self._desconocidos: dict[tuple[str, str], list[Any]] = defaultdict(list)
        resultados: dict[str, ResultadoTabla] = {}
        no_evaluadas: list[dict[str, str]] = []
        for nombre in ORDEN:
            if nombre in entradas:
                encabezado, filas = entradas[nombre]
                resultados[nombre] = self.tabla(TABLAS[nombre], encabezado, filas)
                self._referencias(resultados, nombre, no_evaluadas)
        reportes = self._reportes(resultados, no_evaluadas)
        return ResultadoLimpieza(resultados, reportes, no_evaluadas)

    def _referencias(self, resultados: dict[str, ResultadoTabla], nombre: str, no_evaluadas: list[dict[str, str]]) -> None:
        """R17 con los padres ya limpios; una fila hija de un padre separado tampoco se puede verificar."""
        resultado = resultados[nombre]
        tabla = resultado.tabla
        for columna, padre in tabla.referencias:
            if padre not in resultados:
                no_evaluadas.append({"regla_id": "R17", "tabla": nombre, "motivo": f"Falta {padre} para verificar {columna}."})
                continue
            pk_padre = TABLAS[padre].pk
            validas = {f.valores[pk_padre] for f in resultados[padre].destino("conservada")}
            separadas = {_texto_llave(f.crudo.get(pk_padre, "")) for f in resultados[padre].filas if f.destino != "conservada"}
            for fila in resultado.destino("conservada"):
                valor = fila.valores[columna]
                if valor and valor not in validas:
                    if valor in separadas:
                        motivo = f"{columna} {valor} existe en {padre}, pero esa fila fue separada en la limpieza."
                    else:
                        motivo = f"{columna} {valor} no existe en {padre}."
                    self._decidir(fila, "cuarentena", Evento("R17", nombre, "cuarentena", _llave(fila.valores[tabla.pk]), motivo))
        if nombre == "venta" and "sucursal" in resultados:
            aperturas = {f.valores["sucursal_id"]: f.valores["fecha_apertura"] for f in resultados["sucursal"].destino("conservada")}
            for fila in resultado.destino("conservada"):
                apertura = aperturas.get(fila.valores["sucursal_id"])
                if apertura and fila.valores["fecha"][:10] < apertura:
                    motivo = f"fecha anterior a la apertura de la sucursal ({apertura})."
                    self._decidir(fila, "cuarentena", Evento("R07", nombre, "cuarentena", _llave(fila.valores["venta_id"]), motivo))

    def _reportes(self, r: dict[str, ResultadoTabla], no_evaluadas: list[dict[str, str]]) -> list[Evento]:
        reportes: list[Evento] = []

        def conservadas(nombre: str) -> list[dict[str, str]]:
            return [f.valores for f in r[nombre].destino("conservada")] if nombre in r else []

        for (tabla, campo), llaves in self._desconocidos.items():
            vivas = {_llave(v[TABLAS[tabla].pk]) for v in conservadas(tabla)}
            llaves = [ll for ll in llaves if ll in vivas]
            if llaves:
                reportes.append(Evento("R09", tabla, "reportar", llaves, f"Valores de {campo} fuera del dominio; se conservan sin forzar."))
        if "venta" in r:
            ventas = conservadas("venta")
            sin_cliente = [_llave(v["venta_id"]) for v in ventas if not v["cliente_id"]]
            if sin_cliente:
                reportes.append(Evento("R11", "venta", "ninguna", sin_cliente, "Venta sin cliente identificado; se conserva con nulo."))
            # Dos IDs distintos pueden corresponder a ventas legítimas. Se señalan
            # para revisión sin eliminar ninguna ni afectar sus detalles.
            candidatas: dict[tuple[str, str, str, str], list[str]] = defaultdict(list)
            for venta in ventas:
                if venta["cliente_id"]:
                    clave = (venta["cliente_id"], venta["sucursal_id"], venta["fecha"][:16], venta["total"])
                    candidatas[clave].append(venta["venta_id"])
            for ids in candidatas.values():
                if len(ids) > 1:
                    reportes.append(Evento(
                        "R13", "venta", "reportar", [_llave(i) for i in ids],
                        "Posible duplicado con IDs distintos: mismo cliente, sucursal, minuto y total. "
                        "Se conservan las ventas para revisión de sus detalles.",
                    ))
        if "producto" in r:
            productos = conservadas("producto")
            por_nombre: dict[str, list[dict[str, str]]] = defaultdict(list)
            for v in productos:
                por_nombre[v["nombre"].casefold()].append(v)
            for grupo in por_nombre.values():
                if len({v["presentacion"].casefold() for v in grupo}) > 1:
                    reportes.append(Evento("R15", "producto", "ninguna", [_llave(v["producto_id"]) for v in grupo],
                                           "Mismo nombre, presentaciones distintas: productos válidos."))
            for campo in ("nombre", "laboratorio"):
                por_forma: dict[str, set[str]] = defaultdict(set)
                for v in productos:
                    por_forma[nz.sin_acentos(v[campo]).casefold()].add(v[campo])
                for formas in por_forma.values():
                    if len(formas) > 1:
                        llaves = [_llave(v["producto_id"]) for v in productos if v[campo] in formas]
                        reportes.append(Evento("R16", "producto", "reportar", llaves,
                                               f"{campo} con variantes sin equivalencia declarada: {sorted(formas)}. No se unifican."))
            caros = [_llave(v["producto_id"]) for v in productos if Decimal(v["costo"]) > Decimal(v["precio_venta"])]
            if caros:
                reportes.append(Evento("R22", "producto", "reportar", caros, "Costo mayor que precio de venta; se conserva y se informa."))
            reportes += self._atipicos("producto", "producto_id", productos, "precio_venta")
        if "detalle_venta" in r:
            detalles = conservadas("detalle_venta")
            reportes += self._atipicos("detalle_venta", "detalle_id", detalles, "cantidad")
            reportes += self._atipicos("detalle_venta", "detalle_id", detalles, "precio_unitario")
        if "venta" in r and "detalle_venta" in r:
            netos: dict[str, Decimal] = defaultdict(Decimal)
            for d in conservadas("detalle_venta"):
                neto = Decimal(d["cantidad"]) * Decimal(d["precio_unitario"]) * (Decimal(100) - Decimal(d["descuento"])) / Decimal(100)
                netos[d["venta_id"]] += neto
            distintas = []
            for v in conservadas("venta"):
                if v["venta_id"] in netos and abs(Decimal(v["total"]) - netos[v["venta_id"]]) > self.p.tolerancia_total:
                    distintas.append(_llave(v["venta_id"]))
            if distintas:
                reportes.append(Evento("R23", "venta", "reportar", distintas, "Total distinto de la suma neta del detalle; no se corrige."))
        elif "venta" in r:
            no_evaluadas.append({"regla_id": "R23", "tabla": "venta", "motivo": "Falta detalle_venta para comparar totales."})
        return reportes

    def _atipicos(self, tabla: str, pk: str, filas: list[dict[str, str]], campo: str) -> list[Evento]:
        """R21: muy por encima de Q3 + k·IQR y de varias veces la mediana. Se conservan."""
        valores = [Decimal(f[campo]) for f in filas]
        if len(valores) < 4:
            return []
        q1, mediana, q3 = statistics.quantiles(valores, n=4, method="inclusive")
        limite = max(q3 + Decimal(str(self.p.atipico_factor_iqr)) * (q3 - q1), mediana * Decimal(str(self.p.atipico_veces_mediana)))
        marcados = [f for f in filas if Decimal(f[campo]) > limite]
        if not marcados:
            return []
        detalle = ", ".join(
            f"{f[pk]}={f[campo]} (percentil {100 * sum(1 for v in valores if v <= Decimal(f[campo])) // len(valores)})" for f in marcados
        )
        return [Evento("R21", tabla, "reportar", [_llave(f[pk]) for f in marcados],
                       f"{campo} atípico sobre el límite estadístico {limite:.2f}: {detalle}. "
                       "Se conserva sin imputar un valor. Pendiente de revisión antes del análisis.")]


def _decimal_o_none(texto: str) -> Decimal | None:
    try:
        return Decimal(texto.strip())
    except Exception:
        return None


def _texto_llave(valor: str) -> str:
    try:
        return str(nz.entero(valor.strip()))
    except nz.ValorInvalido:
        return valor.strip()


def _llave(valor: str) -> Any:
    try:
        return nz.entero(valor.strip())
    except (nz.ValorInvalido, AttributeError):
        return valor


def limpiar(entradas: dict[str, tuple[list[str], list[dict[str, str]]]], parametros: Parametros) -> ResultadoLimpieza:
    return Limpiador(parametros).limpiar(entradas)
