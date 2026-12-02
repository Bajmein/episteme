---
paths:
  - plugin/**
  - plugin-docs/**
  - .claude-plugin/**
  - src/episteme/docs/hashing.py
---

# Plugins

- El repo es un marketplace (`.claude-plugin/marketplace.json`) con dos plugins: `episteme` (`plugin/`) y `episteme-docs` (`plugin-docs/`, opcional, depende de `episteme`). Ninguno trae el servidor. Instalación: «Los plugins» en `docs/instalacion.md`.
- Skills de `plugin/skills/`: `sesion`, `mantencion`, `reminder`, `scaffold`, `agy`, `copilot` y `setup`. Solo `setup` (`/episteme:setup`) conecta un proyecto: registro con `claude mcp add`, permisos, hooks y regla del `CLAUDE.md`, en Linux, macOS y Windows. Si cambian la instalación, los hooks, los permisos o los tools, actualiza a la vez `README.md`, su documento de `docs/`, el `SKILL.md` de `setup` y su `settings.json`.
- `reminder`, `mantencion` y `sesion` sirven igual en Claude Code y en agy: la carga con `ToolSearch` va precedida de «En Claude Code».
- Si cambia un tool que nombran (`context`, `read`, `remember`, `revise`, `review`, `search`, `session`, `docs`), revisa los `SKILL.md` (también `plugin-docs/skills/docs/SKILL.md`), el agente y `plugin/rules/AGENTS.md`.
- El agente `plugin/agents/extractor.md` pone al día el estado de la sesión con el transcript tras `/clear`, tras un `/compact` sin `gate` previo y al retomar. Su script, `plugin/skills/sesion/scripts/transcript_digest.py`, lee el transcript en la máquina de la persona: el servidor no lee fuera del vault ni lanza procesos.
- Hooks `command` de `plugin/hooks/`:
  - `SessionStart` (`startup`): `episteme-hook.py --client claude` avisa a la persona (`systemMessage` en verde) si hay un tag `v*` más nuevo que el `plugin.json` y pone al día el proyecto abierto con `episteme-sync.py`; no arranca el servidor.
  - `SessionStart` (`clear`): `extract-wake.py` despierta al modelo para lanzar el extractor.
  - `episteme-sync.py` (solo biblioteca estándar, sin red) pone al día la config de episteme de un proyecto con el plugin: copias de `episteme-hook.py`, `.agents/hooks.json` (`skills/agy/hooks.json`), `.github/hooks/episteme.json` (`skills/copilot/episteme.json`), la regla de Copilot, el `.mcp.json` que lee Copilot y lo que falte de `skills/setup/settings.json` en `.claude/settings*.json`. Lo carga `episteme-hook.py --client claude` al empezar (solo el proyecto abierto) y la persona lo corre con `--root … --global` (también los plugins de agy y Copilot). Si cambia una de esas plantillas o lo que copian `/episteme:agy` y `/episteme:copilot`, cambia también el script.
  - `Stop`: `episteme-hook.py --client claude --event Stop --wait` (`asyncRewake`, `timeout` 14400) es el waiter de la mensajería (#100). Con `[messages]` activo y `.index/messages.db` creada, toma un lease en `waiters` (`insert or replace` con su token), lo comprueba cada 2 s (si el token ya no es suyo, sale con 0), pasa las entregas `pending` no vencidas a `notified` y sale con 2 con el aviso en stderr, que despierta al modelo; a las 3 h 55 min sale con 0, y sin `[messages]` o sin la base sale con 0 enseguida. Es el único escritor de la base fuera del servidor, y solo en `waiters` y `deliveries.state`; la clave de sesión (`claude|<cuenta>|<session_id>`) y el esquema son los de `src/episteme/messages/store.py`: si cambian, cambia el script. Los helpers `messages_db` y `pending` (consulta de solo lectura) los reutilizan los hooks de agy y Copilot.
  - `PreToolUse` (`Bash`): `digest-allow.py` aprueba solo el comando exacto del script del extractor. Es el único hook de episteme que devuelve `permissionDecision`: siempre `allow`, nunca `deny`.
  - `episteme-hook.py` es también el hook de agy y Copilot CLI: `/episteme:agy` y `/episteme:copilot` lo copian a cada proyecto (`.agents/hooks/`, `.github/hooks/`). Es un cliente MCP de un solo uso que llama a `context` (bienvenida y contexto por mensaje) y responde en el formato de cada cliente; al empezar suma el aviso de versión nueva (`progress` en Copilot, `errorMessage` en agy solo interactivo, según el argv del proceso `agy` en `/proc`). La comprobación (`git ls-remote` con caché de un día) vive en el script, no en el servidor, que no tiene red.
- agy lee el plugin: el manifiesto en `plugin/.antigravity-plugin/`, la regla siempre activa `plugin/rules/AGENTS.md` (sin frontmatter) y las skills.
- `plugin-docs/skills/docs/scripts/docs_check.py` es de la skill `/episteme-docs:docs`, no del servidor: descarga las páginas en la máquina de la persona (el servidor no tiene HTTP). Su `body_hash` es copia del de `src/episteme/docs/hashing.py`: si cambia uno, cambia el otro.
- La `version` de los tres `plugin.json` es la de `pyproject.toml` (`tests/test_plugin.py`): sin ese cambio, las skills no se actualizan.
