"""Presentación estática y etiquetas accesibles de la interfaz de Robotín."""
from html import escape
from pathlib import Path

import streamlit as st

SERVICE_NAMES = {
    "medicina": "Medicina",
    "soporte": "Soporte",
    "marketing": "Marketing",
    "base_datos": "Base de datos",
    "citas": "Citas",
}

ROLE_NAMES = {"cliente": "Cliente", "farmaceutico": "Farmacéutico", "gerente": "Gerente"}


def apply_styles() -> None:
    css = Path(__file__).with_name("ui.css").read_text(encoding="utf-8")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def brand(role: str | None = None) -> None:
    badge = f'<span class="rx-role">Rol · {escape(ROLE_NAMES.get(role, role))}</span>' if role else ""
    st.markdown(
        '<section class="rx-hero" aria-label="Robotín, asistente de farmacia">'
        '<div class="rx-brand"><span class="rx-mark" aria-hidden="true"></span>'
        '<div>'
        '<div class="rx-title">Robotín</div>'
        '<div class="rx-subtitle">Asistente de farmacia para consultas y gestión.</div></div></div>'
        f'{badge}</section>',
        unsafe_allow_html=True,
    )


def service_card(card: str, status: str) -> None:
    label, style = {
        "en línea": ("En línea", "rx-online"),
        "sin_acceso": ("Sin acceso", "rx-locked"),
        "caído": ("No disponible", "rx-offline"),
        "sin consultar": ("Sin consultar", "rx-locked"),
    }.get(status, ("Sin consultar", "rx-locked"))
    name = escape(SERVICE_NAMES.get(card, card))
    st.markdown(
        f'<div class="rx-service"><span class="rx-service-name">{name}</span>'
        f'<span class="rx-badge {style}"><span class="rx-dot" aria-hidden="true"></span>{label}</span></div>',
        unsafe_allow_html=True,
    )


def chat_intro() -> None:
    st.markdown(
        '<div class="rx-intro"><div class="rx-intro-title">¿En qué puedo ayudarte hoy?</div>'
        '<div class="rx-intro-text">Escribe una pregunta o elige un ejemplo para empezar. '
        'Las acciones que modifican datos requieren tu confirmación.</div></div>',
        unsafe_allow_html=True,
    )
