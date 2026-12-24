"""Normalización limitada de presentaciones para consultas de precio."""

import re


_DOSAGE_FORM = re.compile(
    r"\b(tabletas?|c[aá]psulas?|comprimidos?|ampollas?|sobres?)\s+de\s+(?=\d)",
    re.IGNORECASE,
)


def catalog_presentation(value: str | None) -> str:
    """Elimina «de» entre una forma farmacéutica y su cantidad explícita."""
    return _DOSAGE_FORM.sub(r"\1 ", value or "")
