---
name: convenciones
description: Convenciones para escribir el mensaje de un commit, el título y el cuerpo de un PR y un issue (error o propuesta) en cualquier proyecto. Úsala al hacer un commit, abrir un PR o abrir un issue, cuando pidan «escribe el mensaje del commit», «abre el PR», «abre un issue», o con /episteme:convenciones.
---

# /episteme:convenciones: commits, PR e issues

Lee la referencia de la tarea antes de escribir:

| Tarea | Referencia |
|---|---|
| Mensaje de commit | `references/commit.md` |
| Título y cuerpo de un PR | `references/pr.md` |
| Issue (error o propuesta) | `references/issue.md` |

## Reglas comunes

- Si el proyecto tiene `.github/CONTRIBUTING.md` o `CLAUDE.md` con convenciones propias, mandan ellos sobre esta skill.
- Commits y títulos de PR en inglés, con [Conventional Commits](https://www.conventionalcommits.org/): `tipo(alcance): resumen`.
- `Closes #N` solo si el cambio cierra el issue entero; si cierra una parte, `Part of #N`.
- Sin rutas locales, nombres de usuario, secretos ni datos personales en commits, PR o issues.
