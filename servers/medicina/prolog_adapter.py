"""Validación Pydantic estricta y adaptador concurrente SWI-Prolog vía `janus_swi`."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


class ValidationFailure(ValueError):
    """Error estructurado VALIDATION_ERROR antes de consultar Prolog o SQL."""

    def __init__(self, message: str, errores: list[dict[str, str]]) -> None:
        super().__init__(message)
        self.message = message
        self.errores = errores

    def to_payload(self) -> dict[str, Any]:
        return {
            "estado": "error_validacion",
            "error_code": "VALIDATION_ERROR",
            "message": self.message,
            "errores": self.errores,
        }


def _clean_text_item(value: Any, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} debe contener textos no vacíos")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} no puede contener elementos vacíos")
    return cleaned


def _clean_text_list(value: Any, field_name: str, *, min_items: int = 0) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(f"{field_name} debe ser una lista")
    items = [_clean_text_item(item, field_name) for item in value]
    if len(items) < min_items:
        if min_items == 1:
            raise ValueError(f"{field_name} debe contener al menos un elemento")
        raise ValueError(f"{field_name} requiere al menos {min_items} elementos")
    return items


class _BaseClinicalModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=False)


class DiagnosticarInput(_BaseClinicalModel):
    sintomas: list[str]
    edad: int
    peso_kg: float
    embarazo: bool
    alergias: list[str] = Field(default_factory=list)
    medicamentos_actuales: list[str] = Field(default_factory=list)

    @field_validator("sintomas", mode="before")
    @classmethod
    def _val_sintomas(cls, v: Any) -> list[str]:
        return _clean_text_list(v, "sintomas", min_items=1)

    @field_validator("alergias", "medicamentos_actuales", mode="before")
    @classmethod
    def _val_opt_lists(cls, v: Any, info: Any) -> list[str]:
        return _clean_text_list(v, info.field_name, min_items=0)

    @field_validator("edad", mode="before")
    @classmethod
    def _val_edad(cls, v: Any) -> int:
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError("Debe ser un entero entre 0 y 120.")
        if v < 0 or v > 120:
            raise ValueError("Debe ser un entero entre 0 y 120.")
        return v

    @field_validator("peso_kg", mode="before")
    @classmethod
    def _val_peso(cls, v: Any) -> float:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError("Debe ser un número positivo mayor que 0 y menor o igual a 350.")
        val = float(v)
        if val <= 0 or val > 350:
            raise ValueError("Debe ser un número positivo mayor que 0 y menor o igual a 350.")
        return val

    @field_validator("embarazo", mode="before")
    @classmethod
    def _val_embarazo(cls, v: Any) -> bool:
        if not isinstance(v, bool):
            raise ValueError("Debe ser booleano (true/false).")
        return v


class RecomendarInput(_BaseClinicalModel):
    diagnostico: str
    edad: int
    peso_kg: float
    embarazo: bool
    alergias: list[str] = Field(default_factory=list)
    medicamentos_actuales: list[str] = Field(default_factory=list)

    @field_validator("diagnostico", mode="before")
    @classmethod
    def _val_diagnostico(cls, v: Any) -> str:
        return _clean_text_item(v, "diagnostico")

    @field_validator("alergias", "medicamentos_actuales", mode="before")
    @classmethod
    def _val_opt_lists(cls, v: Any, info: Any) -> list[str]:
        return _clean_text_list(v, info.field_name, min_items=0)

    @field_validator("edad", mode="before")
    @classmethod
    def _val_edad(cls, v: Any) -> int:
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError("Debe ser un entero entre 0 y 120.")
        if v < 0 or v > 120:
            raise ValueError("Debe ser un entero entre 0 y 120.")
        return v

    @field_validator("peso_kg", mode="before")
    @classmethod
    def _val_peso(cls, v: Any) -> float:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError("Debe ser un número positivo mayor que 0 y menor o igual a 350.")
        val = float(v)
        if val <= 0 or val > 350:
            raise ValueError("Debe ser un número positivo mayor que 0 y menor o igual a 350.")
        return val

    @field_validator("embarazo", mode="before")
    @classmethod
    def _val_embarazo(cls, v: Any) -> bool:
        if not isinstance(v, bool):
            raise ValueError("Debe ser booleano (true/false).")
        return v


class InteraccionesInput(_BaseClinicalModel):
    medicamentos: list[str]

    @field_validator("medicamentos", mode="before")
    @classmethod
    def _val_medicamentos(cls, v: Any) -> list[str]:
        return _clean_text_list(v, "medicamentos", min_items=2)


class RevisarExistenciasInput(_BaseClinicalModel):
    medicamento: str
    sucursal: str | None = None

    @field_validator("medicamento", mode="before")
    @classmethod
    def _val_medicamento(cls, v: Any) -> str:
        return _clean_text_item(v, "medicamento")

    @field_validator("sucursal", mode="before")
    @classmethod
    def _val_sucursal(cls, v: Any) -> str | None:
        if v is None:
            return None
        if not isinstance(v, str):
            raise ValueError("sucursal debe ser texto o null")
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("sucursal no puede ser texto vacío; omita el campo para consultar todas las sucursales")
        return cleaned


class DatosPacienteInput(RecomendarInput):
    """Exactamente los 6 campos de datos_del_paciente exigidos por contracts/medicina.md."""


class SugerirAlternativaInput(_BaseClinicalModel):
    medicamento: str
    sucursal: str
    datos_del_paciente: DatosPacienteInput

    @field_validator("medicamento", "sucursal", mode="before")
    @classmethod
    def _val_text(cls, v: Any, info: Any) -> str:
        return _clean_text_item(v, info.field_name)


def validate_input(model_cls: type[BaseModel], raw: dict[str, Any]) -> Any:
    """Valida entrada con Pydantic y traduce fallos a ValidationFailure."""
    try:
        return model_cls.model_validate(raw)
    except ValidationError as exc:
        errores = []
        for err in exc.errors():
            loc = ".".join(str(part) for part in err.get("loc", ())) or "parametros"
            msg = str(err.get("msg", "Valor inválido")).removeprefix("Value error, ")
            errores.append({"campo": loc, "motivo": msg})
        resumen = "; ".join(f"{e['campo']}: {e['motivo']}" for e in errores)
        raise ValidationFailure(f"Parámetros inválidos ({resumen}).", errores) from None


def _normalize_prolog_output(value: Any, *, key: str | None = None) -> Any:
    """Normaliza booleanos y nulos provenientes de términos SWI-Prolog vía janus_swi."""
    bool_keys = {
        "requiere_referencia",
        "es_simulado",
        "disponible",
        "encontrado",
        "requiere_receta",
    }
    if isinstance(value, dict):
        # Si janus representara @(none)/@(true)/@(false) como functor dict en algún borde
        if set(value.keys()) == {"functor", "args"}:
            if value["functor"] == "@":
                args = value.get("args") or []
                if args == ["none"] or args == [None]:
                    return None
                if args == ["true"]:
                    return True
                if args == ["false"]:
                    return False
        return {str(k): _normalize_prolog_output(v, key=str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize_prolog_output(item) for item in value]
    if key in bool_keys and isinstance(value, str):
        if value == "true":
            return True
        if value == "false":
            return False
    if value == "@(none)":
        return None
    return value


class PrologEngine:
    """Adaptador thread-safe a SWI-Prolog 9+ usando `janus_swi`."""

    def __init__(self, prolog_dir: Path) -> None:
        self.prolog_dir = Path(prolog_dir)
        self.motor_path = (self.prolog_dir / "motor.pl").resolve()
        if not self.motor_path.is_file():
            raise FileNotFoundError(f"No existe el módulo principal Prolog: {self.motor_path}")
        self._lock = threading.RLock()
        self._loaded = False
        self._janus: Any = None
        self.load()

    @property
    def loaded(self) -> bool:
        return self._loaded

    def load(self) -> None:
        import janus_swi as janus  # Import perezoso para aislar la dependencia nativa

        with self._lock:
            janus.consult(str(self.motor_path))
            self._janus = janus
            self._loaded = True

    def _query_one(self, query: str, bindings: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            result = self._janus.query_once(query, bindings or {})
        if not isinstance(result, dict) or not result.get("truth"):
            raise RuntimeError("La consulta en SWI-Prolog no devolvió resultado")
        raw = result.get("Resp")
        normalized = _normalize_prolog_output(raw)
        if not isinstance(normalized, dict):
            raise RuntimeError("Respuesta inesperada desde SWI-Prolog")
        return normalized

    def diagnosticar(self, params: DiagnosticarInput) -> dict[str, Any]:
        return self._query_one(
            "motor:diagnosticar_json(Sintomas, Edad, PesoKg, Embarazo, Alergias, MedsActuales, Resp)",
            {
                "Sintomas": params.sintomas,
                "Edad": params.edad,
                "PesoKg": params.peso_kg,
                "Embarazo": params.embarazo,
                "Alergias": params.alergias,
                "MedsActuales": params.medicamentos_actuales,
            },
        )

    def recomendar_medicamento(self, params: RecomendarInput) -> dict[str, Any]:
        return self._query_one(
            "motor:recomendar_medicamento_json(Diagnostico, Edad, PesoKg, Embarazo, Alergias, MedsActuales, Resp)",
            {
                "Diagnostico": params.diagnostico,
                "Edad": params.edad,
                "PesoKg": params.peso_kg,
                "Embarazo": params.embarazo,
                "Alergias": params.alergias,
                "MedsActuales": params.medicamentos_actuales,
            },
        )

    def verificar_interacciones(self, params: InteraccionesInput) -> dict[str, Any]:
        return self._query_one(
            "motor:verificar_interacciones_json(Medicamentos, Resp)",
            {"Medicamentos": params.medicamentos},
        )

    def candidatos_alternativa(self, params: SugerirAlternativaInput) -> dict[str, Any]:
        p = params.datos_del_paciente
        return self._query_one(
            "motor:candidatos_alternativa_json(Medicamento, Diagnostico, Edad, PesoKg, Embarazo, Alergias, MedsActuales, Resp)",
            {
                "Medicamento": params.medicamento,
                "Diagnostico": p.diagnostico,
                "Edad": p.edad,
                "PesoKg": p.peso_kg,
                "Embarazo": p.embarazo,
                "Alergias": p.alergias,
                "MedsActuales": p.medicamentos_actuales,
            },
        )

    def recurso_enfermedades(self) -> dict[str, Any]:
        return self._query_one("motor:recurso_enfermedades_json(Resp)")

    def recurso_medicamento(self, principio_activo: str) -> dict[str, Any]:
        cleaned = _clean_text_item(principio_activo, "principio_activo")
        return self._query_one(
            "motor:recurso_medicamento_json(PrincipioActivo, Resp)",
            {"PrincipioActivo": cleaned},
        )

    def recurso_signos_alarma(self) -> dict[str, Any]:
        return self._query_one("motor:recurso_signos_alarma_json(Resp)")
