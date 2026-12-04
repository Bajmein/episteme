# Instrucciones para agentes

`episteme` es un servidor MCP en Python que sirve un vault Markdown compatible con Obsidian (documentación y memoria de proyectos). El detalle está en `CLAUDE.md`, `.claude/rules/` y `docs/`; esto es solo lo que aplica a cualquier agente.

## Comandos

```sh
uv sync
uv run ruff check
uv run ty check
uv run pytest -n auto
uv run bandit -c pyproject.toml -r src scripts plugin plugin-docs -q
uv run vulture
uv run deptry .
uv run zizmor .github/workflows
```

Dependencias solo con `uv` (`uv add`), nunca `pip install`.

## Estructura de `src/episteme/`

- `server.py`: instrucciones, formato de errores y `build_server`.
- `tools/`: los 10 tools MCP (`search`, `read`, `remember`, `revise`, `review`, `context`, `session`, `plan`, `recall` y `docs`, este solo con zonas docs; `reading`, `memories`, `hooks`, `docs`, `session`, `plans` y `recall`; `args.py` guarda las anotaciones compartidas); cada módulo define `register(server, engine…)`.
- `memory/`, `index/`, `docs/`, `session/` y `plans/`: paquetes cuyo `__init__.py` reexporta lo que se usa desde fuera.
- `vault.py`, `engine.py`, `activity.py`, `prompting.py`, `backup.py`, `maintenance.py`, `hookmode.py`: vault, motor, registro de actividad, inyección por mensaje, copias, mantención y modo hook. `worktree.py`: resolver `project_dir` y comparar el worktree de estados y planes. `__main__.py` (arranque con `--vault` y `--project`), `errors.py` (errores de los tools), `filters.py` (filtros de `search`), `links.py` (wikilinks y grafo), `markdown.py` (frontmatter, encabezados y enlaces) y `perms.py` (permisos de `.index/`).

`plugin/` es el plugin de Claude Code (y de agy y Copilot CLI): skills, el agente `extractor`, sus hooks (`plugin/hooks/`) y la regla `plugin/rules/AGENTS.md`. `plugin-docs/` es el plugin opcional `episteme-docs` (la skill `/episteme-docs:docs` y su `docs_check.py`). Ninguno trae el servidor.

## Reglas

- La interfaz es solo tools MCP: no hay CLI para el agente. El alcance es cerrado: fuera de `memory/`, los tools solo escriben en zonas con un tool propio (`docs` con `docs(action="write")`, `sesiones` con `session` y `planes` con `plan`), y `recall`, que solo escribe `[recall] groups` de `episteme.toml`. No hay tools para mover, renombrar ni borrar notas, ni sync, web, HTTP o embeddings; la única excepción es `docs(action="remove")`, que mueve una suite entera a `.index/trash/` y quita su zona de `episteme.toml`.
- `tests/fixtures/` no se modifica: los tests copian el vault a `tmp_path` antes de escribir.
- Portabilidad a Windows: rutas con `pathlib` u `os.path`, lecturas con `encoding="utf-8"` y escrituras con `newline=""`.
- Un cambio que note quien usa episteme se anota en [`.github/CHANGELOG.md`](CHANGELOG.md), en «Sin publicar».
- Si cambia un tool que nombran las skills, revisa sus `SKILL.md` (también `plugin-docs/skills/docs/SKILL.md`), `plugin/agents/extractor.md` y `plugin/rules/AGENTS.md`.
- Commits y código en inglés, con Conventional Commits; `README.md` y `docs/` en español; `README.en.md` es la traducción del `README.md` y se actualiza en el mismo PR.
