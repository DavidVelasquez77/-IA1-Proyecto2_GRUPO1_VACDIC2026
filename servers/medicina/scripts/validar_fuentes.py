#!/usr/bin/env python3
"""Validador de consistencia y accesibilidad de enlaces clínicos oficiales de Medicina."""

from __future__ import annotations

import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

MEDICINA_DIR = Path(__file__).resolve().parents[1]
REGLAS_PATH = MEDICINA_DIR / "prolog" / "reglas_academicas.pl"
README_PATH = MEDICINA_DIR / "README.md"

EXPECTED_OFFICIAL_SOURCES: dict[str, tuple[str, list[str]]] = {
    "paracetamol": (
        "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=38db0b09-37f8-4fed-903e-81e89486b39b",
        ["acetaminophen", "500"],
    ),
    "ibuprofeno": (
        "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=8ea0e303-3967-4d71-8255-ac42a841ce28",
        ["ibuprofen", "400"],
    ),
    "acido_acetilsalicilico": (
        "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=0ae64cdb-4ea0-23af-e054-00144ff88e88",
        ["aspirin", "500"],
    ),
    "omeprazol": (
        "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=e7ccf584-acc2-49f4-9e0e-f35eebeb1fb1",
        ["omeprazole", "20"],
    ),
    "loratadina": (
        "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=62bb2f56-3291-887d-e063-6394a90a7690",
        ["loratadine", "10"],
    ),
    "amoxicilina": (
        "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=62bb4ef1-bda3-597b-e063-6294a90a4425",
        ["amoxicillin", "500"],
    ),
    "metformina": (
        "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=48846f1d-54df-479f-9f24-4c9adb1f8829",
        ["metformin", "850"],
    ),
    "sales_de_rehidratacion": (
        "https://iris.who.int/handle/10665/43209",
        ["diarrhoea"],
    ),
    "dimenhidrinato": (
        "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=c4077301-db6c-473d-beb3-232d7134a13a",
        ["dimenhydrinate", "50"],
    ),
}

README_EXTRA_LINKS: dict[str, list[str]] = {
    "https://medlineplus.gov/druginfo/meds/a681004.html": ["acetaminophen"],
    "https://medlineplus.gov/druginfo/meds/a682159.html": ["ibuprofen"],
    "https://medlineplus.gov/druginfo/meds/a682878.html": ["aspirin"],
    "https://medlineplus.gov/druginfo/meds/a693050.html": ["omeprazole"],
    "https://medlineplus.gov/druginfo/meds/a697038.html": ["loratadine"],
    "https://medlineplus.gov/druginfo/meds/a685001.html": ["amoxicillin"],
    "https://medlineplus.gov/druginfo/meds/a696005.html": ["metformin"],
    "https://medlineplus.gov/druginfo/meds/a607046.html": ["dimenhydrinate"],
}

ALLOWED_PREFIXES = (
    "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=",
    "https://medlineplus.gov/druginfo/meds/",
    "https://iris.who.int/handle/",
    "https://www.who.int/publications/",
)


def extract_prolog_dose_urls(reglas_text: str) -> dict[str, str]:
    pattern = re.compile(
        r"dosis_oficial_ficha\(\s*([a-z0-9_]+)\s*,\s*\".*?\"\s*,\s*\".*?\"\s*,\s*\"(https://[^\"]+)\"\s*,",
        re.DOTALL,
    )
    return {m.group(1): m.group(2) for m in pattern.finditer(reglas_text)}


def extract_markdown_links(readme_text: str) -> list[str]:
    return sorted(set(re.findall(r"https://[^\s\)|>\"]+", readme_text)))


def default_fetcher(url: str, timeout: float = 15.0) -> tuple[int, str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "RobotinMedicinaLinkValidator/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(200_000).decode("utf-8", errors="ignore")
            return resp.status, resp.geturl(), body
    except urllib.error.HTTPError as exc:
        return exc.code, url, ""


def validate_offline_references(
    reglas_text: str | None = None,
    readme_text: str | None = None,
) -> list[str]:
    errors: list[str] = []
    reglas = reglas_text if reglas_text is not None else REGLAS_PATH.read_text(encoding="utf-8")
    readme = readme_text if readme_text is not None else README_PATH.read_text(encoding="utf-8")

    prolog_urls = extract_prolog_dose_urls(reglas)
    readme_urls = set(extract_markdown_links(readme))

    for broken in ("a682035.html",):
        if any(broken in u for u in prolog_urls.values()) or any(broken in u for u in readme_urls):
            errors.append(f"Enlace roto conocido detectado ({broken}).")

    if set(prolog_urls) != set(EXPECTED_OFFICIAL_SOURCES):
        errors.append(
            f"Cobertura de dosis en Prolog inconsistente: esperado {sorted(EXPECTED_OFFICIAL_SOURCES)}, obtenido {sorted(prolog_urls)}."
        )

    for principio, url in prolog_urls.items():
        if not url.startswith(ALLOWED_PREFIXES):
            errors.append(f"URL no autorizada en Prolog para {principio}: {url}")
        expected_url = EXPECTED_OFFICIAL_SOURCES.get(principio, ("", []))[0]
        if url != expected_url:
            errors.append(f"URL divergente para {principio}: esperado {expected_url}, obtenido {url}")
        if url not in readme_urls:
            errors.append(f"La URL oficial de {principio} en Prolog no aparece en README.md: {url}")

    for url in readme_urls:
        if any(host in url for host in ("medlineplus.gov", "dailymed.nlm.nih.gov", "iris.who.int", "who.int")):
            if not url.startswith(ALLOWED_PREFIXES):
                errors.append(f"URL clínica en README fuera de rutas canónicas permitidas: {url}")

    for extra_url in README_EXTRA_LINKS:
        if extra_url not in readme_urls:
            errors.append(f"Falta enlace de referencia MedlinePlus en README.md: {extra_url}")

    return errors


def validate_live_urls(
    fetcher: Callable[[str], tuple[int, str, str]] = default_fetcher,
    urls_keywords: dict[str, list[str]] | None = None,
) -> list[str]:
    errors: list[str] = []
    targets = urls_keywords or {
        **{url: kws for url, kws in (EXPECTED_OFFICIAL_SOURCES.values())},
        **README_EXTRA_LINKS,
    }
    for url, keywords in targets.items():
        try:
            status, final_url, body = fetcher(url)
        except Exception as exc:
            errors.append(f"Error de red al consultar {url}: {exc}")
            continue
        if status != 200:
            errors.append(f"HTTP {status} al consultar {url} (final={final_url})")
            continue
        low = body.lower()
        for kw in keywords:
            if kw.lower() not in low:
                errors.append(f"El contenido de {url} no menciona '{kw}' (posible ficha incorrecta).")
    return errors


def main() -> int:
    errors = validate_offline_references()
    check_live = os.getenv("SKIP_LIVE_URL_CHECK", "0") != "1"
    if check_live:
        errors.extend(validate_live_urls())
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    total_urls = len(EXPECTED_OFFICIAL_SOURCES) + len(README_EXTRA_LINKS)
    mode = "offline+live" if check_live else "offline"
    print(f"VALIDACION_ENLACES_OK ({mode}): {total_urls} enlaces oficiales verificados.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
