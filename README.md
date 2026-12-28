# sandbox-Python

Código que comparten HackLM y el Sandbox. Se importa como submódulo de git:

| Proyecto | Carpeta |
|---|---|
| HackLM | `backend/app/shared` |
| Sandbox | `config/shared` |

Tras cambiar algo aquí: commit y push de este repositorio, y después commit del submódulo en cada proyecto.

Tests: `python -m unittest discover -s tests`. El mapa del código está en `project_status.md`.
