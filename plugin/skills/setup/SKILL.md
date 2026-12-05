---
name: setup
description: Conectar un proyecto al servidor MCP episteme (Linux, macOS o Windows), migrar sus memorias de OMEGA y retirar OMEGA y mcpvault; también cómo actualizar episteme y publicar una versión nueva.
disable-model-invocation: true
---

# Conectar un proyecto a episteme

episteme (`Bajmein/episteme`) sirve un vault Markdown, por defecto el global `~/.episteme` (`%USERPROFILE%\.episteme` en Windows), como documentación y memoria. Toda interacción pasa por sus 10 tools MCP (9 sin zona `docs`); no hay CLI. El uso de cada tool está en `docs/tools.md` del repo.

Pide a la persona el nombre del proyecto (`<p>`, p. ej. `fabrik`). Trabaja desde la raíz del proyecto.

Antes de empezar, comprueba:
- `uv --version` responde (`git --version` solo si instalan desde GitHub). Si falta uv: `curl -LsSf https://astral.sh/uv/install.sh | sh` en Linux o macOS, `winget install --id=astral-sh.uv -e` en Windows.
- episteme está en PyPI como `episteme-memory` (el comando es `episteme`); no hace falta git.
- La versión a fijar es `info.version` de `https://pypi.org/pypi/episteme-memory/json`: `curl -s https://pypi.org/pypi/episteme-memory/json | python3 -c "import json,sys; print(json.load(sys.stdin)['info']['version'])"`. En PowerShell: `(Invoke-RestMethod https://pypi.org/pypi/episteme-memory/json).info.version`. Si PyPI responde 404 (aún sin publicar), usa la vía GitHub de abajo con el último tag.

## 1. Registrar el servidor (`.mcp.json` local)

El servidor se registra en un `.mcp.json` en la raíz del proyecto, excluido de git y aprobado en `enabledMcpjsonServers`. Un solo archivo sirve a todas las cuentas de Claude Code de la máquina y a Copilot CLI, y la versión o el binario se cambian en un solo sitio.

- **1.1.** El comando. Si hay un binario `episteme` en el PATH (`command -v episteme`; en PowerShell `(Get-Command episteme).Source`), usa su **ruta absoluta**:
   ```json
   {"mcpServers": {"episteme": {"type": "stdio", "command": "<ruta absoluta de episteme>", "args": ["--project", "<p>"]}}}
   ```
   Si no lo hay, `uvx` con la versión de PyPI:
   ```json
   {"mcpServers": {"episteme": {"type": "stdio", "command": "uvx", "args": ["--from", "episteme-memory==<versión>", "episteme", "--project", "<p>"]}}}
   ```
   Escribe o fusiona `<proyecto>/.mcp.json`: conserva los demás servidores y cambia solo la entrada `episteme`. Ruta absoluta y no `${HOME}`: agy, que copia la entrada, no expande variables.
- **1.2.** Añade `.mcp.json` a `.git/info/exclude` (si no está ya): la ruta es de esta máquina y, versionado, a quien clone el repo sin episteme le aparecería el servidor.
- **1.3.** Fusiona `"enabledMcpjsonServers": ["episteme"]` en `.claude/settings.local.json`, sin quitar lo que ya liste. Si `disabledMcpjsonServers` trae `"episteme"` (lo añadía la puesta al día de versiones anteriores para Copilot), quítalo: bloquearía el `.mcp.json`.
- **1.4.** Avisa a la persona: una cuenta de Claude Code que no aceptó la confianza de la carpeta ve `episteme` como «⏸ Pending approval» en `/mcp` hasta aceptarla.
- **1.5.** Registro antiguo en scope local: si `claude mcp get episteme` dice «Local config», el scope local tiene prioridad sobre el `.mcp.json` y lo taparía. Ofrece migrarlo: respalda el `.claude.json` de la cuenta (`<archivo>.bak-episteme-<fecha>`) y corre `claude mcp remove --scope local episteme`. En la cuenta actual hazlo tras ofrecerlo; en otras cuentas (`CLAUDE_CONFIG_DIR=<dir> claude mcp …` o su lanzador), solo con la confirmación de la persona.

Solo si la persona pide instalar desde GitHub, vale `git+https://github.com/Bajmein/episteme@<tag>` en lugar de `episteme-memory==<versión>`, o `git+ssh://git@github.com/Bajmein/episteme@<tag>` si ya usa SSH (`ssh -T git@github.com` saluda con su usuario). El último tag: `git ls-remote --tags --sort=-v:refname --refs https://github.com/Bajmein/episteme | head -1 | sed 's#.*refs/tags/##'`.

- Sin `--vault` usa el vault global y lo crea si falta. Para otro vault, añade `"--vault", "<ruta absoluta>"` a `args` (en Windows vale `C:\\Users\\ana\\notas`, con las barras escapadas en JSON).
- Los hooks del paso 2 son de proyecto y se cargan en todas las cuentas: el `.mcp.json` hace que el servidor esté en todas.
- Opcional, para desarrollar el servidor desde un clone sin tocar la entrada fijada, una entrada `episteme-dev` en el mismo `.mcp.json` (y en `enabledMcpjsonServers`) con `"command": "uv", "args": ["run", "--directory", "<ruta del clone>", "episteme", "--project", "<p>"]`.
- Comprueba con `claude mcp list` que `episteme` sale conectado. La primera vez tarda: uv descarga el repo y las dependencias.
- **Los tools de episteme no aparecen en esta sesión hasta reiniciar Claude Code**, y los subagentes que lances tampoco los ven. Los pasos 2 a 4 no los necesitan; la comprobación (sección 5) y la migración desde OMEGA (sección 6) sí, así que pide a la persona que reinicie antes de esos pasos.

## 2. Hooks y permisos del proyecto

Elige el archivo con la persona:
- `.claude/settings.local.json` (no se versiona) si el resto del equipo no usa episteme. Es lo normal, porque el servidor está en un `.mcp.json` sin versionar: con los hooks en el `settings.json` versionado, a quien no tenga el servidor le fallarían.
- `.claude/settings.json` si todos los que trabajan en el repo tienen episteme registrado.

Fusiona en ese archivo el contenido de `${CLAUDE_SKILL_DIR}/settings.json`, el `settings.json` de esta skill, sin pisar lo que ya haya:
- `allow` de los 4 tools de consulta (`search`, `read`, `review` y `context`), de `session` y de `plan` (`remember`, `revise`, `recall` y `docs` siguen pidiendo permiso; `recall` cambia `[recall] groups` de `episteme.toml`). `session` escribe solo en `sesiones/` del vault y va en `allow` porque lo usan los hooks y el agente `episteme:extractor`, que corre en segundo plano y no puede pedir permiso. `plan` escribe solo en `planes/` y va en `allow` porque lo usan los hooks de `ExitPlanMode` y `SessionStart`. El script del extractor (`transcript_digest.py`) no lleva regla de permiso: lo aprueba el hook `PreToolUse` del propio plugin (`plugin/hooks/digest-allow.py`), solo dentro del agente `episteme:extractor` y solo con el comando exacto, con la ruta de la versión instalada del plugin, el transcript `.jsonl` entre comillas simples y bajo `~/.claude*/projects/` o `$CLAUDE_CONFIG_DIR/projects/`, `--since` en ISO y `--max-chars`; el comando lleva `uv run --no-config --no-project`. Una regla no sirve: la ruta cambia con cada versión del plugin, y un comodín en ella no es seguro (el `*` de Claude Code acepta espacios, y `*/skills/…` dejaría correr otro script o `python -I -c` con texto que el extractor leyó del transcript). Si el proyecto tiene reglas `Bash(uv run --no-project --python 3.14 python -I …/transcript_digest.py *)` de una versión anterior, quítalas: ya no hacen falta. Como `remember` sigue pidiendo permiso, el extractor no crea memorias si nadie lo aprueba: lo dice en su respuesta y guarda solo el estado. `context` no es de solo lectura: su primera bienvenida puede archivar memorias vencidas y lanzar el backup si la mantención está activada en el `episteme.toml` del vault. Se queda en `allow` porque los hooks lo necesitan sin preguntar;
- `deny` de `Read/Edit(~/.episteme/**)` (`Edit` ya cubre Write; una regla `Write(...)` nunca coincide), `Bash(obsidian *)` y `Bash(omega *)`: el acceso al vault se cierra con permisos, no con el prompt. El `deny` de `Read`/`Edit` es una barrera contra el uso accidental, no un aislamiento: no cubre Bash. Si el vault no es el de por defecto, cambia la ruta en las dos reglas;
- los 14 hooks `mcp_tool`: bienvenida, recordatorios y sugerencias por mensaje en `UserPromptSubmit` (con `${prompt}`, y con `${cwd}` y `${transcript_path}`: la primera bienvenida de una sesión nueva nombra en una línea el estado que dejó una sesión anterior en la misma carpeta), `context` en `Stop` (con `${last_assistant_message}`: guarda los identificadores de la respuesta para la sugerencia del mensaje siguiente y no devuelve nada), `context(mode="constraints")` antes de las tools que editan (`Edit|Write|mcp__serena__replace_.*|mcp__serena__insert_.*|mcp__serena__delete_lines|mcp__serena__rename_symbol|mcp__serena__safe_delete_symbol`) y `context(mode="surface")` después de `Read|Edit|Write|mcp__serena__.*` (con Serena el tool no trae `file_path`: pasa `relative_path`); `plan` save en `PreToolUse` con matcher `ExitPlanMode` (copia el plan en `planes/` con `${tool_input.plan}` y `${tool_input.planFilePath}`; responde siempre vacío y nunca frena `ExitPlanMode`); y los del estado de la sesión: `session` gate en `PreCompact` (devuelve las instrucciones para que el resumen de la compactación termine con el estado al día; ya no frena el `/compact` manual ni lleva `trigger`), capture en `PostCompact` (guarda ese bloque como estado, o el resumen si no lo trae; con `${transcript_path}`), end en `SessionEnd` (`clear`, recuerda el transcript) y, en `SessionStart` (`compact|clear`), `session` restore (el estado y la orden de lanzar el extractor), `plan` restore (tras `clear`, una línea que apunta a la copia del plan de la tarea) y la bienvenida otra vez (con `${source}`), más las memorias que la sesión escribió o leyó antes. Los de contexto devuelven `hookSpecificOutput.additionalContext`; los de `SessionStart` añaden un `systemMessage` en verde que le dice a la persona qué se recuperó. Los tres de mensajería entre agentes (`context(mode="messages")` en `PostToolBatch`, `UserPromptSubmit` y `Stop`, con `${session_id}` y `${agent_id}`) se instalan siempre y no hacen nada mientras `[messages]` esté desactivado en el `episteme.toml`; el plugin suma en `Stop` un waiter (`episteme-hook.py --wait`, con `asyncRewake`) que despierta al agente ocioso cuando llega un mensaje. Si el proyecto tenía los hooks de `checkpoint` (save en `PreCompact`, restore en `SessionStart`), quítalos: el tool `checkpoint` ya no existe y `session` lo reemplaza. Si tenía hooks que llaman a los tools `surface` o `constraints` (y sus permisos `mcp__episteme__surface` y `mcp__episteme__constraints`), quítalos: ya no existen y los reemplazan `context` con `mode="surface"` y `mode="constraints"`.
- `"autoMemoryEnabled": false`: la memoria automática de Claude Code (`MEMORY.md`) compite con episteme y el agente acaba guardando en dos sitios. Pregunta a la persona antes de escribirlo. El `MEMORY.md` vive por proyecto en `~/.claude/projects/<proyecto>/memory/`, no en la raíz del repo. Si el proyecto ya tiene uno con contenido, ofrece pasarlo a episteme con `remember` antes de desactivarla. Un `autoMemoryEnabled: true` explícito se respeta: no lo cambies. En `.claude/settings.json` (versionado) la clave afecta a todo el equipo: prefiere `settings.local.json`.

Si el proyecto se empaqueta como plugin, `"server": "episteme"` pasa a `"plugin:<plugin>:episteme"`.

No añadas hooks `mcp_tool` en `SessionStart startup|resume` (Claude Code se los salta) ni en `SessionEnd` con otro matcher que `clear`: al salir, el servidor ya no está (error «mcp_tool hooks are not available for the 'SessionEnd' hook event»). La salida de Claude la marca para los mensajes el hook `command` del plugin (`SessionEnd` en `plugin/hooks/hooks.json`), no esta configuración.

Claude Code puede negarse a que el agente escriba su propia configuración (en modo auto, el clasificador bloquea editar `.claude/settings*.json`). Si pasa, no lo intentes por otra vía: muestra a la persona el JSON fusionado completo y pídele que lo guarde ella.

## 3. `CLAUDE.md` del proyecto

Añade (o cambia la regla que hubiera sobre Obsidian/mcpvault por) esta línea:

> Vault `episteme`: solo los tools de episteme; ni CLI, ni Bash, ni Read/Edit/Write sobre el vault. Si los tools `mcp__episteme__*` salen como diferidos, cárgalos con ToolSearch (`select:mcp__episteme__context,mcp__episteme__search,mcp__episteme__read,mcp__episteme__remember,mcp__episteme__revise`) antes de usarlos; si no aparecen ni diferidos, dilo antes de seguir.

El aviso existe porque sin servidor los hooks no corren y nada lo delata. La frase de los diferidos existe porque la versión anterior se leía como «no están disponibles» cuando los tools solo estaban diferidos (Claude Code los carga bajo demanda). Si el proyecto se empaqueta como plugin, el prefijo es `mcp__plugin_<plugin>_episteme__` y hay que ajustar los nombres del `select:`.

## 4. `episteme.toml` del vault

No hace falta configurar nada para el estado de la sesión. Si el `episteme.toml` del vault aún tiene una tabla `[checkpoint]` de versiones anteriores, se ignora: propón a la persona quitarla. Los cambios en el vault se los propones a la persona; no los hagas con Edit (el `deny` lo impide).

## 5. Comprobar

Reinicia Claude Code en el proyecto. En `/mcp`, `episteme` sale conectado; el primer mensaje recibe la bienvenida de `context(mode="welcome")`. Prueba un `remember` de una decisión del proyecto y búscala con `search`.

Si al proyecto le falta `README.md`, `CLAUDE.md` o `.github/CONTRIBUTING.md`, sugiere `/episteme:scaffold`, que los crea desde plantillas (y audita los que ya hay). No la invoques: la decide la persona.

### Comprobar que la configuración está al día

Es de solo lectura. Compara `.claude/settings.local.json`, `.claude/settings.json` y el `settings.json` de usuario (`~/.claude/settings.json`, o el de la cuenta en uso) con `${CLAUDE_SKILL_DIR}/settings.json`, el `settings.json` de esta skill, y lista:
- hooks que faltan;
- hooks repetidos entre archivos (se ejecutarían dos veces);
- hooks con `matcher` o `input` distintos de los de la skill;
- reglas `allow` o `deny` que faltan;
- `autoMemoryEnabled`: ausente, o `true` explícito (se respeta, solo se informa).

Los hooks de archivos distintos se suman: si ya están en el `settings.json` de usuario, no los dupliques en el del proyecto; di en qué archivo deben quedar y pregunta. Muestra el diff a la persona y fusiona solo si lo aprueba. Si el clasificador bloquea la edición, entrega el JSON fusionado (regla del paso 2).

## 6. Migrar desde OMEGA (solo si el proyecto lo usa)

Necesita un clone de episteme (`<clone>`) y Claude Code reiniciado (paso 1). En Linux o macOS:

```bash
# 1. Copia de OMEGA en reposo (sin sesiones abiertas): ~/.omega solo se lee.
#    mktemp -d crea una carpeta privada (0700): la base y la clave no quedan legibles para otros usuarios.
d=$(mktemp -d)
mkdir "$d/omega-home" && cp ~/.omega/{omega.db,omega.db-wal,omega.db-shm,.key} "$d/omega-home/"
sqlite3 "$d/omega-home/omega.db" 'PRAGMA wal_checkpoint(TRUNCATE)'
# 2. Con qué etiquetas de proyecto guardó OMEGA las memorias (nombre, ruta o ninguna).
sqlite3 "$d/omega-home/omega.db" 'select project, count(*) from memories group by project'
# 3. Exportar desde la copia, para que OMEGA no escriba en ~/.omega.
OMEGA_HOME="$d/omega-home" omega export-obsidian --output-dir "$d/omega" --project <p> --limit 0
# 4. Ensayo sobre el vault (el dry-run refresca el índice: mejor sobre una copia).
cd <clone>
uv run scripts/migrate_omega.py --export "$d/omega/omega-memories" \
  --vault "$HOME/.episteme" --project <p> --omega-db "$d/omega-home/omega.db" \
  --map-project '<ruta del proyecto en OMEGA>=<p>' --dry-run
```

Haz todo en la misma shell (la variable `d` no pasa de una shell a otra). Cuando el ensayo esté bien, repite el paso 4 sin `--dry-run` y, solo entonces, borra la copia (lleva la clave de OMEGA):

```bash
rm -rf "$d"
```

En Windows (PowerShell; sin la CLI de `sqlite3`, se usa la de Python a través de uv):

```powershell
# 1. Copia de OMEGA en reposo (sin sesiones abiertas).
$d = Join-Path $env:TEMP "episteme-$([guid]::NewGuid())"
$omega = "$d\omega-home"
New-Item -ItemType Directory -Force $omega | Out-Null
Copy-Item "$HOME\.omega\omega.db*", "$HOME\.omega\.key" $omega
uv run --no-project python -c "import sqlite3,sys; sqlite3.connect(sys.argv[1]).execute('PRAGMA wal_checkpoint(TRUNCATE)')" "$omega\omega.db"
# 2. Etiquetas de proyecto.
uv run --no-project python -c "import sqlite3,sys; [print(*r) for r in sqlite3.connect(sys.argv[1]).execute('select project, count(*) from memories group by project')]" "$omega\omega.db"
# 3. Exportar desde la copia.
$env:OMEGA_HOME = $omega
omega export-obsidian --output-dir "$d\omega" --project <p> --limit 0
Remove-Item Env:OMEGA_HOME
# 4. Ensayo, en una sola línea.
cd <clone>
uv run scripts/migrate_omega.py --export "$d\omega\omega-memories" --vault "$HOME\.episteme" --project <p> --omega-db "$omega\omega.db" --map-project '<ruta del proyecto en OMEGA>=<p>' --dry-run
# Tras repetir el paso 4 sin --dry-run, y solo entonces, borra la copia (lleva la clave de OMEGA):
# Remove-Item -Recurse -Force $d
```

- OMEGA suele etiquetar el mismo proyecto con el nombre y con la ruta (`/home/ana/app`, `C:\Users\ana\app`). Lo que no sea `--project` ni esté en un `--map-project` se omite: pasa un `--map-project` por cada ruta del paso 2. La salida del ensayo termina con `Proyectos omitidos: …` para comprobar que no queda ninguna del proyecto.
- Las memorias sin proyecto (`NULL` en el paso 2) entran en `<p>` y la salida dice cuántas. Si pueden ser de otros proyectos, revísalas tras migrar o usa `--unassigned skip`.
- Sin `--limit 0`, `export-obsidian` exporta solo 25 memorias.
- Sin `--omega-db` se pierden la prioridad, los recordatorios y el filtro de superseded.
- Revisa la salida del `--dry-run` con la persona y luego repite sin `--dry-run`. Es idempotente: una segunda ejecución no duplica.
- Los tags pasan de `dominio:x` a `dominio/x`, los `checkpoint` se descartan y la prioridad sale de `omega.db` (`--omega-db`). Revisa con la persona las normas vigentes y las contradicciones que marca `review`.
- El tipo sale tal cual de OMEGA, que guarda como `user_preference` muchas decisiones y hechos del proyecto. Repasa las `preference` migradas (`search(type="preference", project="<p>")`) y corrige el tipo con `revise(action="set", fields={"type": "decision"})`, que mueve la nota a su carpeta.
- En `review`, dos decisiones que comparten un archivo de `files` y se parecen en el texto (similitud ≥ 0,15) salen como contradicción posible. Si de verdad no se contradicen, enlaza una a la otra con `related` (`revise(action="set", fields={"related": [...]})`, con los enlaces que ya tuviera más `[[otra]]`: `set` reemplaza la lista) y dejan de salir.

Unas semanas en paralelo con OMEGA, comparando la bienvenida y lo que sale al tocar archivos. Después, retira del proyecto:
- OMEGA: sus hooks (`omega.hooks.fast_hook`) en `.claude/settings.json` y `.claude/rules/omega.md`;
- mcpvault: `claude mcp remove --scope local obsidian-episteme`;
- skills que lean el vault por otra vía (en fabrik, la skill `obsidian`).

Al empezar la convivencia, crea un recordatorio con `remember(type="reminder", project="<p>", due=…)` para la retirada si no existe ya.

# Actualizar episteme

Un solo comando, con red, que sigue este orden:

```sh
uv run --no-config --script "${CLAUDE_SKILL_DIR}/../../hooks/episteme-update.py" --root <carpeta de tus proyectos>
```

Con `--check` solo dice qué haría (no corre el paso de los plugins de Claude). `--root` se repite por cada carpeta. Pasos:

1. **Servidor.** Mira la última versión en PyPI y reinstala la tool de uv `episteme-memory` con `uv tool install episteme-memory==X.Y.Z` (quita antes la tool vieja `episteme`, la de git, si está). Sin esa tool (registro `uvx`) no instala nada: solo informa. En POSIX, con servidores de episteme corriendo, o si no puede comprobarlo (sin `pgrep`, o `pgrep` falla), no toca el servidor y lo dice; cierra las sesiones y vuelve a correrlo. En Windows no lo comprueba: cierra tus sesiones antes.
2. **Registros.** Un `.mcp.json` bajo un `--root` con `uvx --from episteme-memory==X.Y.Z` en otra versión solo se nombra: cámbialo a mano (la versión `==` de `args`). Con el binario `episteme` en el PATH, el `.mcp.json` no cambia. Si el proyecto aún lo tiene en scope local, migra como en el paso 1.5.
3. **Plugins de Claude Code** de la cuenta actual (si hay `claude` en el PATH): `claude plugin marketplace update` y `claude plugin update` de `episteme` y `episteme-docs`. Reinicia Claude Code (o `/reload-plugins`). Otra cuenta, otra corrida con su `CLAUDE_CONFIG_DIR`.
4. **Proyectos.** `episteme-sync.py --global` sobre cada `--root`: hooks y permisos de `settings.json` (con respaldo `.bak-episteme-v<versión>`), copias de agy y Copilot CLI y sus plugins.
5. **Coherencia.** Una línea final compara servidor, plugin y proyectos.

En agy y Copilot CLI el script no viene con su copia del hook: córrelo desde la instalación del plugin de Claude Code o con la ruta del checkout del repo. La config de cada proyecto también se pone al día sola al abrir Claude Code en él (hook `SessionStart` `startup`, con `hooks/episteme-sync.py`). El aviso de versión nueva (PyPI) da este comando; `EPISTEME_UPDATE_HINT` lo cambia.

# Publicar una versión de episteme (mantenedor)

1. CI en verde en `main` (`gh run list --branch main --limit 1`), en Ubuntu y en Windows.
2. PR de release, mezclado con CI en verde: sube `version` en `pyproject.toml` (y `uv lock`) y en los tres `plugin.json` (`plugin/.claude-plugin`, `plugin/.antigravity-plugin`, `plugin-docs/.claude-plugin`), y cambia el badge, la línea «Versión actual» y los ejemplos de los README, los ejemplos de `docs/instalacion.md` y «Sin publicar» de `.github/CHANGELOG.md`. La lista completa: «Publicar una versión» en `docs/desarrollo.md`.
3. En local (el cloud no puede subir tags), desde el clone: `git tag vX.Y.Z && git push --tags`.
4. Actualiza episteme con el script de «Actualizar episteme».
