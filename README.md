# Robotín · Proyecto 2

Documentación inicial del issue #4:

- [Manual técnico y diagramas](docs/manual-tecnico.md)
- [Arquitectura distribuida y guía Tailscale](docs/arquitectura-distribuida.md)
- [JWT, matriz de capacidades y pendientes](contracts/jwt-y-capacidades.md)
- [URLs MCP de ejemplo](contracts/servers.yaml) y [roles/capacidades](contracts/roles.yaml)
- [Integración continua por fases](docs/ci.md) · [CI inicial](docs/ci-inicial.md)

Validar contratos y fixtures desde la raíz:

```powershell
py -3.14 -m pip install -r requirements-ci.txt
py -3.14 scripts/validate_contracts.py
py -3.14 -m unittest discover -s tests -v
```

Los valores de red y los fixtures son ficticios. Los secretos y esquemas completos de cada servidor se acuerdan con sus responsables.

## Manuales y evidencias

[Manual de usuario](docs/manual-usuario.md) · [Manual técnico](docs/manual-tecnico.md) · [Evaluación del agente](docs/evidencias/fase1-evaluacion.md) · [MCP Inspector](docs/evidencias/fase1-inspector.md)
