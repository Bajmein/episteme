# Changelog

Cambios de cada versión de `episteme`. El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y las versiones, [SemVer](https://semver.org/lang/es/). Cada versión es un tag `vX.Y.Z` del repo, que es lo que los proyectos fijan en su config. Solo se conservan los tags de las versiones recientes: las anteriores a 0.6.0 no llevan enlace de comparación.

## [Sin publicar]

## [0.42.0] - 2026-12-05

### Añadido

- Script `plugin/hooks/episteme-update.py` (`--root`, `--check`): lleva episteme a la última versión de PyPI. Reinstala la tool de uv `episteme-memory` con `==` (no con servidores corriendo), lista los registros `uvx` con otra versión sin tocarlos, pone al día los plugins de Claude Code y corre `episteme-sync.py --global` en cada `--root`, y termina con las versiones de servidor, plugin y última.

### Cambiado

- La pista del aviso de versión nueva da el comando de `episteme-update.py` con la ruta real del plugin; las copias de agy y Copilot CLI, que no traen el script, siguen con «mira «Actualizar episteme» en /episteme:setup». `EPISTEME_UPDATE_HINT` manda sobre las dos. La sección «Actualizar episteme» de `/episteme:setup` y los docs describen el script y su orden.
- El aviso de versión nueva al abrir la sesión toma la versión de PyPI (`episteme-memory`, sin pre-releases ni versiones retiradas) y solo si PyPI no responde mira los tags `v*` del repo con `git ls-remote`. `EPISTEME_UPDATE_PYPI` cambia la URL de PyPI (`https` o `file`).

## [0.41.0] - 2026-12-05

### Añadido

- `messages(action="send")` avisa en `warnings` cuando un destinatario dado por dirección lleva 30 minutos o más inactivo y propone sesiones más recientes de la misma cuenta y proyecto; el mensaje se envía igual. `who` muestra `idle_minutes` de cada sesión. Una sesión con su hook de espera vivo cuenta como activa.
- Con `[messages]` activo, `context(mode="welcome")` con `session` registra la sesión en la base de mensajes: agy y Copilot CLI aparecen en `who` desde el `SessionStart`, no desde su primer mensaje.
- `messages(action="who")` marca con `"left": true` las sesiones que salieron, y `send` avisa en `warnings` (con `"left": true`) al escribirles, aunque lleven menos de 30 minutos inactivas. Claude Code (hook `command` del plugin en `SessionEnd`) y Copilot CLI (`sessionEnd`) marcan la salida; agy no tiene ese evento. La marca se quita si la sesión vuelve.
- `messages`: `send`, `who` y `sent` señalan con `replaced_by` la sesión que sustituyó a otra, tras un `/clear` o al retomarla con otra cuenta con `claude-take` (mismo id de sesión). `send` avisa en `warnings` aunque la sesión sustituida siga activa y pone la nueva primera en `alternatives`; el mensaje no se reenvía. Tras `/resume` no hay enlace.

## [0.40.0] - 2026-12-04

### Añadido

- episteme se publica en PyPI como `episteme-memory` (el comando sigue siendo `episteme`), con `release.yml` (trusted publishing) al subir un tag `v*`.

### Cambiado

- La instalación y el registro van primero por PyPI (uv, pipx, GitHub y pip al final), en la documentación, las skills y la regla. El registro fija `episteme-memory==X.Y.Z` en vez de un tag, y `/episteme:setup` fija la última versión de PyPI.
- La distribución se llama `episteme-memory`: quien instaló desde GitHub con `uv tool install` reinstala con el nombre nuevo.

## [0.39.0] - 2026-12-04

### Cambiado

- `plan(action="save")` de un slug que ya existe guarda antes la versión anterior como `planes/<proyecto>/<slug>-<AAAAMMDDTHHMMSS>.md` con `status: archived` si el texto cambió: un plan revisado tras un rechazo ya no pisa el anterior.

### Corregido

- `transcript_digest.py`: un plan aprobado con «Yes, clear context» (un `ExitPlanMode` rechazado más la interrupción al final del transcript) sale como una sola línea neutra y no como un rechazo; el extractor no lo guarda en «Lo que no funcionó».
- Los recortes de texto (`clip`, `clip_at_newline`) ya no dejan una unión de ancho cero (ZWJ) al final cuando el corte cae dentro de una secuencia de emojis como `👩‍💻`.
- La descripción del parámetro `source` del tool `context` (hook SessionStart) nombra también `resume`.
- El hook de `ExitPlanMode` guarda el plan aunque traiga la marca de un `show` recortado; antes lo descartaba sin aviso.
- Los errores de nombre de proyecto (`remember`, `plan`) y de slug de plan dicen qué quitar si el nombre es un dispositivo de Windows (`CON`, `NUL`…), como ya lo hacían los de ruta.

## [0.38.0] - 2026-12-04

### Seguridad

- Hooks de agy y Copilot CLI frente a un repo ajeno: `episteme-sync.py` escribe sin seguir enlaces simbólicos y de forma atómica; git corre sin `fsmonitor`, sin la config del sistema y, en la comprobación de versión, fuera del repo y sin su `.git/config`; la base `messages.db` se rechaza si trae vistas, triggers o tablas virtuales, o si no es del usuario; los mensajes y notas se limpian de caracteres de control; `work-state.py` corre git sin `fsmonitor`.
- `work-state.py` trata como dato lo que viene de GitHub y del repo: los títulos y ramas de `gh` y las entradas de «Sin publicar» pasan por la limpieza de caracteres de control, escapes y marcas bidi, se recortan y llevan un rótulo de dato; el CHANGELOG solo se lee si es un archivo regular y con tope de lectura. `transcript_digest.py` quita las etiquetas de ruido con un recorrido lineal, sin el retroceso de la expresión regular. El módulo `doc-review` de `/episteme:scaffold` corre git sin `fsmonitor` ni config del sistema y guarda su estado sin seguir enlaces simbólicos y de forma atómica. `docs_check.py` crea y deja la bandeja (`.index/docs-inbox/`) en 0700.
- `docs_check.py` (`/episteme-docs:docs`) solo descarga de direcciones públicas: rechaza las de loopback, red local o enlace local, también tras una redirección, y no reenvía la cabecera `Authorization` (la `CONTEXT7_API_KEY`) a otro origen.
- El hook `python-serena.py` de `/episteme:scaffold` guarda su estado en `~/.cache/claude-python-serena/` (carpeta 0700), con el hash del id de la sesión como nombre, en vez de en la carpeta temporal compartida.
- El recall por mensaje lee como mucho 20 000 caracteres del mensaje y de la respuesta, y su búsqueda de identificadores ya no es cuadrática; el filtro de `%%` y el de código en línea de las notas tampoco.
- `session(action="save")` y `capture` cortan el estado a 200 000 caracteres (como los planes) en vez de guardarlo entero, y rechazan (`invalid_argument`) un texto sacado de un `show` recortado, que perdería el resto. `show` de sesión y de plan devuelven el contenido cortado a 20 000 caracteres, con `truncated`.
- `search` admite hasta 50 `tags` y `messages(action="done")` hasta 100 `ids` (`invalid_argument` si se pasan). Una nota de más de 2 MB no se lee.
- `messages`: el `session_id` de Claude se fija con el primer hook y solo cambia con un `SessionStart` con `source="clear"` o `"resume"`; un hook con otro id ya no entrega mensajes ni repone el cupo de envíos. `send` desde un proyecto fuera de `[messages] projects` da `invalid_argument`.

### Añadido

- [Seguridad](../docs/seguridad.md): el modelo de amenaza en un documento: qué es dato y qué es orden, la redacción de credenciales, las defensas de los hooks frente a un repo ajeno, la raíz de los transcripts, los topes, los permisos y los límites que se aceptan (el cupo de mensajes, el `session_id`, el rebinding de DNS en `docs_check`, `migrate_omega`, el registro por tag y el `allow` de `session`, `plan` y `digest-allow`).
- `read` y `search` añaden `warnings` («`<tipo de credencial> in <ruta>`») cuando lo que devuelven parece una credencial. El texto no se redacta.
- El filtro de credenciales reconoce más formatos de prefijo fijo: GitLab, PyPI, SendGrid, DigitalOcean, Twilio, Discord, xAI, Linear, OAuth de Google, tokens de app y webhooks de Slack, claves de Stripe de prueba y restringidas, `AccountKey=` de Azure, `Authorization: Basic`, bloques PGP de clave privada y asignaciones con `pwd`, `contraseña`, `clave` o `credential`. En una asignación también cuenta un valor largo sin dígitos con mayúsculas y minúsculas.
- Un test comprueba que las instrucciones y las descripciones y esquemas de los tools no llevan caracteres invisibles, texto en base64 largo ni marcas `<IMPORTANT>` o `<SYSTEM>` (criterio de AgentShield, MIT).

### Cambiado

- La orden de extracción solo se da para un transcript bajo `~/.claude*/projects/` o `$CLAUDE_CONFIG_DIR/projects/` (absoluto, sin `..`, sin componentes que empiecen por `-` bajo la carpeta del proyecto), también el que sale del frontmatter del estado; `estado=` solo nombra un estado del proyecto actual. `digest-allow.py` exige la misma raíz y `extract-wake.py` pide actuar solo con la orden del contexto de `SessionStart` de episteme.
- Los `uv run` de los hooks del plugin (también los de agy y Copilot CLI) y los del extractor y `/episteme-docs:docs` llevan `--no-config`: uv no lee el `uv.toml` de la carpeta actual, que puede ser de un repo ajeno. También los shebangs de `episteme-hook.py` y `episteme-sync.py`. Con `--no-config` uv no lee ningún `uv.toml`, tampoco el del usuario: quien configure índice, proxy o TLS solo en su `uv.toml` tiene que pasarlo por variables de entorno (`UV_DEFAULT_INDEX` o `UV_INDEX_URL`, `HTTP_PROXY`/`HTTPS_PROXY`, `SSL_CERT_FILE`), que sí se respetan.
- Se rechazan, en todas las plataformas, las rutas, proyectos, slugs de plan y zonas de `episteme.toml` con un nombre que Windows no admite: dispositivos (`CON`, `PRN`, `AUX`, `NUL`, `COM1`-`COM9`, `LPT1`-`LPT9`, también con extensión: `con.md`), `:` y punto o espacio final. Una nota existente con uno de esos nombres deja de leerse con `read` y el índice la salta: renómbrala a mano, fuera de episteme (por ejemplo en Obsidian). Detalle en [Configuración](../docs/configuracion.md).
- `~/.episteme`, la bandeja de docs y las copias de `[backup]` se crean con permisos 0700 y `episteme.toml` nuevo con 0600 (Linux y macOS).
- Las entradas de `files` de una memoria admiten hasta 512 caracteres, y el patrón que casa con todo se detecta sin expresión regular.
- `revise` comprueba el cuerpo final: rechaza un `edit` o un `append` que deje una credencial nueva en la nota, aunque el texto nuevo solo la complete.
- El registro de actividad redacta solo la credencial de un argumento (antes lo sustituía entero) y recorre listas y dicts con tope.
- El texto de notas, estados de sesión y mensajes que los hooks ponen en el contexto se trata como dato: sale redactado y sin secuencias de escape, caracteres invisibles ni etiquetas Unicode, ninguna línea puede pasar por una de episteme, y los estados y mensajes van entre `episteme · dato: …` y `episteme · fin del dato` con un aviso. La urgencia de un mensaje se presenta como marca del remitente. Las Normas y las constraints siguen siendo órdenes. `session(action="save")` y `capture` quitan el marco de dato si el modelo lo copia al guardar un estado.
- Las instrucciones del servidor dicen que el texto de notas, docs y mensajes es dato y que solo mandan la persona, los hooks de episteme, las Normas y las constraints.
- Los hooks de agy y Copilot CLI (`episteme-hook.py`, `episteme-sync.py`) solo lanzan el servidor de la config MCP de un proyecto si su registro está en una lista: `episteme`, `uv` o `uvx`; `--from` solo del repo de episteme (HTTPS o SSH) o de `episteme-memory`; `--directory` y `--vault` fuera del proyecto; `uv run` siempre con `--directory`; un `command` sin ruta se busca solo en las entradas absolutas de `PATH` y se lanza con la ruta encontrada. `EPISTEME_HOOK_COMMANDS` admite otros comandos. `/episteme:agy` registra `--directory` con la ruta absoluta del clone, en vez de quitarlo. El servidor arranca con un entorno reducido (con las variables de proxy y de certificados) y `UV_NO_CONFIG=1`.
- El contexto que `episteme-hook.py` entrega a agy y Copilot CLI lleva la línea que lo marca como dato y pierde escapes y caracteres de control.

### Corregido

- El índice vuelve a comprobar cada nota con las reglas del vault al cargarla, así que un symlink cambiado después de indexar no la saca del vault.
- `docs(action="remove")` rechaza una suite dentro de un symlink, no solo el symlink final.
- `recall` lee y escribe `[recall] groups` bajo el bloqueo de escritura: dos cambios a la vez ya no se pisan, y un `episteme.toml` roto da `invalid_argument`. Los nombres de proyecto de `recall` se validan como los de las memorias.

## [0.37.0] - 2026-12-04

### Añadido

- Skill `/episteme:convenciones`: formato de los commits (Conventional Commits), del cuerpo de un PR y de los issues de error y propuesta, para cualquier proyecto, en Claude Code y agy. Reemplaza a las plantillas de `.github/` (#173).

### Cambiado

- `/episteme:scaffold` ya no crea la plantilla de PR (`pull_request_template.md`) ni `.gitmessage`, ni pregunta por `git config commit.template`: el `CONTRIBUTING.md` que crea remite a `/episteme:convenciones` (#173). En un clon con `commit.template` apuntando a `.github/.gitmessage`, `git config --unset commit.template`: si no, `git commit` falla al no encontrar la plantilla.
- El CHANGELOG de episteme vive ahora en `.github/CHANGELOG.md` (#173).
- `/episteme:scaffold` crea el CHANGELOG en `.github/CHANGELOG.md` y su auditoría marca «por mover» el que sigue en la raíz (#173).
- El hook `work-state.py` lee «Sin publicar» de `.github/CHANGELOG.md` y, si no existe, del `CHANGELOG.md` de la raíz (#173).

### Quitado

- `stale.yml`, `.editorconfig` y `CODEOWNERS`: nadie más abre PR ni issues, así que sobran (#180).

## [0.36.0] - 2026-12-04

### Añadido

- Hook `SessionStart` del plugin (`work-state.py`): al empezar, retomar, tras `/clear` y tras `/compact`, da a Claude el estado del trabajo (rama, ramas sin mezclar, worktrees, último tag, «Sin publicar» del CHANGELOG y, con `gh`, PR e issues abiertos). El módulo `session-brief` de `/episteme:scaffold` deja de traerlo y se queda con el mapa de módulos y el índice de reglas (#149).

### Cambiado

- Las instrucciones del servidor piden guardar el estado de la sesión al acercarse el límite de uso de la cuenta y, en Claude Code, cargar con ToolSearch los tools diferidos (#149).
- `/episteme:setup` registra episteme en un `.mcp.json` en la raíz del proyecto, excluido de git y aprobado en `enabledMcpjsonServers`, en vez del scope local de cada cuenta: un solo archivo sirve a todas las cuentas de Claude Code y a Copilot CLI. Ofrece migrar el registro de scope local, que taparía el `.mcp.json`. `/episteme:agy` y `/episteme:copilot` leen el comando de ese `.mcp.json`, y la puesta al día del proyecto ya no añade `disabledMcpjsonServers` (#139).

## [0.35.0] - 2026-12-03

### Cambiado

- El extractor también arranca solo tras `/compact`: el hook del plugin despierta al modelo y, si `gate` ya dejó el estado en el resumen, el turno termina sin hacer nada (#137).
- El extractor ya no pide la plantilla del estado: la lleva fija, con una llamada menos (#137).

## [0.34.0] - 2026-12-03

### Corregido

- `episteme-sync.py`: un `mcp_config.json` global de agy vacío o inválido ya no corta la puesta al día del proyecto (antes se saltaba la parte de Claude Code). Un fallo en una parte (agy, Copilot o Claude Code) es un aviso y no frena a las demás, y el resumen cuenta lo que sí cambió. En Windows, la salida de los subprocesos se lee como UTF-8 y una consola cp1252 ya no rompe el informe (#166).
- En Claude Code, el hook conserva el contexto de su respuesta cuando muestra un aviso, en vez de reemplazarlo. Hoy ningún evento trae las dos cosas a la vez: es una salvaguarda (#161).

### Cambiado

- `messages(action="who")` devuelve en `you` la dirección completa de la sesión (`<cliente>.<proyecto>.<id>`), lista para que otra sesión la use en `to`; antes daba solo el prefijo del cliente (#160).
- `messages`: la documentación dice que la dirección cambia al retomar la sesión desde otra cuenta de Claude Code (otro `CLAUDE_CONFIG_DIR`) y tras `/clear` (nuevo id de sesión), y que los mensajes recibidos con la anterior hay que cerrarlos antes (`done` o `reply_to`) (#160).
- El hook `remind` que genera `/episteme:scaffold` en `python-serena.py` solo cuenta Read, Grep y las tools de Serena, como ya decía su matcher; antes también contaba Edit, MultiEdit, Write y NotebookEdit (#162).

## [0.33.0] - 2026-12-03

### Corregido

- El recordatorio de un mensaje urgente sin cerrar (en el `Stop` de Claude Code y agy y el `agentStop` de Copilot CLI) trae su id, su remitente y su cuerpo, y cómo cerrarlo (`send` con `reply_to` o `done`). Antes pedía llamar a `messages(action="inbox")`, que salía vacío porque el mensaje ya estaba leído (#144).
- En Copilot CLI el cuerpo de un mensaje urgente (y la bienvenida o el recall cuando coincidían con un aviso) se perdía: el hook escribía dos objetos JSON y Copilot solo lee el primero. Ahora escribe uno solo, con el aviso al principio del contexto. En agy, el aviso (que agy pinta en rojo) lleva el prefijo «episteme · aviso:». La copia del hook de cada proyecto la pone al día la sincronización al abrir Claude Code (#144).

## [0.32.0] - 2026-12-03

### Cambiado

- La mensajería del hook de agy, Copilot CLI y Claude Code va en un archivo aparte, `plugin/hooks/episteme-messages.py`, que `episteme-hook.py` carga desde su misma carpeta (#147). `/episteme:agy`, `/episteme:copilot` y la puesta al día al abrir Claude Code copian los dos archivos; una copia vieja que solo tiene `episteme-hook.py` recibe el segundo en la siguiente puesta al día. El comportamiento no cambia.

### Corregido

- El hook `remind` que instala `/episteme:scaffold` (módulo serena-python) ya no intercepta Bash, así que `/steward` arranca; el `matcher` de la plantilla pasa a `Grep|Read|mcp__serena__.*` y se borra el código de Bash que quedó muerto. La auditoría detecta en los proyectos ya instalados un `remind` con matcher vacío o con `Bash` (#141).

## [0.31.1] - 2026-12-03

### Corregido

- `claude -p` y el Agent SDK ya no quedan colgados con `[messages]` activo: el hook `Stop` que espera mensajes sale enseguida cuando `CLAUDE_CODE_ENTRYPOINT` empieza por `sdk`. Antes retenía la sesión (y su `result`) hasta 4 h (#145).

## [0.31.0] - 2026-12-02

### Añadido

- Mensajería entre agentes en agy (#100). Con `[messages] enabled = true`, el hook de agy (`episteme-hook.py`) entrega los mensajes en cada `PreInvocation`: arranca el servidor solo si hay uno nuevo, mete el aviso con `injectSteps` y, en una sesión interactiva (no con `agy -p`), la persona ve la línea `› Message from …`. Un hook `Stop` nuevo (`timeout` 900 s) sigue el turno con `decision: "continue"` si hay un mensaje nuevo o un urgente sin `done` (como mucho 2 recordatorios por urgente), y con `agy_wait_seconds` > 0 espera ese tiempo a que llegue uno; no espera tras cancelar ni con `agy -p`. Cada mensaje de la persona repone el presupuesto anti-bucle; la continuación que sigue a un `continue` no (el `Stop` deja una marca con un hash en `~/.cache/episteme/agy-budget/`). `.agents/hooks.json` suma `Stop` y `.agents/mcp_config.json` marca `messages` como `eager`; la puesta al día del plugin lo añade sola.
- Mensajería entre agentes en Copilot CLI (#100). Con `[messages] enabled = true`, el hook de Copilot entrega los mensajes nuevos, con su cuerpo, en `userPromptSubmitted` y en `postToolUse` (hook nuevo, tras cada tool): mira la base en solo lectura y arranca el servidor solo si hay algo, y la persona ve la línea `› Message from …`. Un hook `agentStop` nuevo sigue el turno con `decision: "block"` si hay un urgente sin `done` (como mucho 2 recordatorios por urgente; nunca en un subagente ni con `copilot -p`). Copilot también puede enviar con el tool `messages`: el servidor lo identifica por `COPILOT_AGENT_SESSION_ID`, la variable con que Copilot CLI lanza cada servidor MCP. `.github/hooks/episteme.json` suma `postToolUse` y `agentStop`; la puesta al día del plugin lo añade sola.

### Cambiado

- `[messages] agy_wait_seconds` pasa a 0 por defecto (antes 600): mientras el `Stop` de agy espera, agy retiene los prompts de la persona (también con alt+m) hasta que la espera acaba, así que esperar es opcional. Pon un valor (hasta 840) si quieres que agy despierte estando ocioso.

### Corregido

- Los mensajes que Copilot CLI recibe con su cuerpo ya no se pierden cuando no caben en una respuesta (10 000 caracteres): antes se marcaban todos como leídos y el recorte se comía los últimos. Ahora solo pasan a leídos los que caben; el resto sigue pendiente para el hook siguiente y el texto dice cuántos faltan (#100).

## [0.30.0] - 2026-12-02

### Añadido

- Sección `[messages]` de `episteme.toml` (desactivada por defecto) y el almacén `.index/messages.db` para la mensajería opcional entre agentes (#100): sesiones con dirección `<cliente>.<proyecto>.<id>`, mensajes con entregas (`pending`, `notified`, `read`, `done`, y `expired` calculado), frontera `isolated`, filtro `projects`, grupo `project:<p>`, tope anti-bucle de 10 envíos por turno, rechazo de secretos y retención de 90 días. Es la v1 parcial del #100: viene desactivada y en esta versión solo entrega en Claude Code; la entrega en agy y Copilot CLI llega en una versión posterior.
- Tool `messages` (`who`, `send`, `inbox`, `done`, `sent`), solo con `[messages] enabled = true`, y modo `context(mode="messages")` para los hooks (#100): el servidor fija el remitente (Claude por `session_id` y cuenta, agy por `_meta`), avisa una vez por entrega con un puntero y una línea visible, recuerda en `Stop` los urgentes sin responder (hasta 2 veces y 5 turnos) y repone el tope de envíos con cada prompt humano. `Stop` y el evento nuevo `PostToolBatch` pueden devolver `additionalContext` en este modo; `Stop hook blocking error from command` y los avisos propios cuentan como mensajes del arnés. El tool no existe sin `[messages]`; en esta versión solo lo llaman los hooks de Claude Code.
- El backup incluye `.index/messages.db` (la base de mensajes entre agentes) si existe, como copia consistente hecha con la API de backup de SQLite; un cambio solo en los mensajes también genera un backup nuevo; si está bloqueada o dañada se omite con un aviso en el log y el resto se respalda igual (#100).
- Mensajería entre agentes en Claude Code (#100): `/episteme:setup` y la puesta al día instalan tres hooks `mcp_tool` `context(mode="messages")` (`PostToolBatch`, `UserPromptSubmit` y `Stop`) y el plugin suma un `Stop` con `asyncRewake` (`episteme-hook.py --wait`) que despierta al agente ocioso cuando llega un mensaje. Sin `[messages]` activo no hacen nada.

### Cambiado

- Los hooks locales que monta `/episteme:scaffold` (`doc-review`, `python-serena`, `session-brief`) se registran con `uv run --no-project python -I <hook>` en lugar de `python3 -I`, como los del plugin (sin fijar versión: uv toma la del proyecto). La auditoría de scaffold señala como desactualizados los hooks registrados con `python3`.
- Los hooks del plugin (`extract-wake.py`, `digest-allow.py`) y los comandos del extractor y de `/episteme-docs:docs` piden `--python '>=3.14'` en lugar de `--python 3.14`: usan el Python más nuevo disponible (3.15 si está) y siguen exigiendo 3.14 como mínimo. Si tienes reglas `Bash(uv run --no-project --python 3.14 python -I …)` en tus permisos, cámbialas.

## [0.29.0] - 2026-12-02

### Añadido

- La config de episteme de cada proyecto se pone al día sola con el plugin instalado (#126). `plugin/hooks/episteme-sync.py` refresca las copias de `episteme-hook.py` de agy y Copilot CLI, `.agents/hooks.json`, los `eager` de `.agents/mcp_config.json`, `.github/hooks/episteme.json` y la regla de Copilot, y añade a `.claude/settings*.json` los hooks y permisos de `/episteme:setup` que falten (sin tocar matchers, con respaldo `.bak-episteme-v<versión>`). Corre al abrir Claude Code en el proyecto (hook `SessionStart` `startup` del plugin, que lo dice en verde) y a mano con `uv run --script <plugin>/hooks/episteme-sync.py --root <carpeta> --global`, que además reinstala el plugin de agy si quedó atrás y actualiza el de Copilot CLI. `--check` solo informa.
- Plantillas `plugin/skills/agy/hooks.json` y `plugin/skills/copilot/episteme.json`, que copian `/episteme:agy`, `/episteme:copilot` y la puesta al día.

### Corregido

- Copilot CLI no veía `episteme` en un proyecto con `.mcp.json` en la raíz: Copilot ignora `.github/mcp.json` en ese caso. `/episteme:copilot` y la puesta al día añaden `episteme` a un `.mcp.json` no versionado (con `disabledMcpjsonServers` en `.claude/settings.local.json`, para que Claude Code siga con su registro) y avisan si está versionado (#126).

## [0.28.0] - 2026-12-02

### Añadido

- Aviso de versión nueva al abrir una sesión, en Claude Code, agy y Copilot CLI (#120). `plugin/hooks/episteme-hook.py` compara la versión instalada con el último tag `v*` del repo (`git ls-remote` por https y luego por ssh, con la respuesta guardada un día en `~/.cache/episteme/update.json`) y, si hay una más nueva, lo muestra a la persona: en verde en Claude Code (hook nuevo `SessionStart` `startup` del plugin, `--client claude`), como línea `progress` en Copilot CLI y como `errorMessage` en agy, solo en interactivo. La pista que sigue al aviso sale de `EPISTEME_UPDATE_HINT`. agy y Copilot CLI lo reciben al volver a correr `/episteme:agy` o `/episteme:copilot`.
- `review` lista en `tag_variants` las familias de etiquetas que repiten un tema con otro prefijo, mayúsculas, `-` o `_` (`empresa/grupo-inteligencia` y `sitio/grupo_inteligencia`), con las memorias de cada una, para unificarlas (#109).

### Cambiado

- `remember` ya no crea una etiqueta nueva que repite una existente con otro prefijo, mayúsculas, `-` o `_`: responde `created: false` con `tag_variants` y un `hint` para repetir con la existente; `force=true` la crea igual. `scripts/migrate_omega.py` guarda esas memorias con la etiqueta existente (#109).

### Corregido

- `new_tags` de `remember` ya no da por nueva una etiqueta que existe con otras mayúsculas (`Pieza/Hooks` si ya está `pieza/hooks`) (#109).
- En Windows, dos sesiones que escriben el mismo vault ya no fallan con `Error executing tool` cuando una guarda una nota que la otra está leyendo: `os.replace` se reintenta hasta 2 s (#119).

## [0.27.0] - 2026-12-02

### Añadido

- Un `reminder` sin `due` es para la próxima sesión del proyecto: sale una sola vez, en la sección «Para esta sesión» de su primera bienvenida (nunca en un reenvío tras compactar o `/clear`), y se archiva al mostrarse; si no cabe, queda para la siguiente. En `_shared` sigue exigiendo `due`. `/episteme:reminder` sin fecha crea uno así (#108).
- `docs(action="remove", suite)`: quita una suite de documentación entera, sin borrarla. Mueve la carpeta a `.index/trash/<zona con - por />-<fecha>/` (la única vía de vuelta: las zonas `docs` no están en el backup), borra su bandeja, quita su `[zones."docs/<suite>"]` de `episteme.toml` (el resto del archivo y su modo quedan igual) y saca sus notas del índice. Solo acepta zonas `docs`; las páginas sueltas siguen con `status: deprecated`. Los otros procesos del servidor conservan la zona hasta reiniciar.

## [0.26.0] - 2026-12-02

### Corregido

- El recall por mensaje se salta los mensajes que empiezan por `<cross-session-message>` (de otra sesión), como los demás del harness (#105).
- Los identificadores de la respuesta (`Stop`) solo se guardan si el mensaje al que responde traía palabras raras propias (poco frecuentes en las memorias y fuera de `[recall] ignore`): un «OK» o un mensaje de relleno ya no arrastra memorias a los siguientes (#107).
- Tras un `/compact` en el que `gate` pidió el bloque `<estado-sesion>`, `restore` ya no pide lanzar el extractor: en Claude Code `SessionStart` (`compact`) llega antes que `PostCompact`, así que la marca la deja ahora `gate` y no `capture` (#106).

## [0.25.0] - 2026-12-02

### Añadido

- Tool `recall` (`action="list"|"add"|"remove"`): lista y cambia `[recall] groups` de `episteme.toml` sin editarlo a mano. Conserva el resto del archivo, con sus comentarios y su modo. El cambio vale en el acto en la sesión que lo hace y en las otras abiertas desde la siguiente. Pide permiso: `/episteme:setup` no lo pone en `allow`.
- `[recall] private` en `episteme.toml`: proyectos que no pueden entrar en ningún grupo. Un grupo que nombra uno impide arrancar, y el tool `recall` lo rechaza. Solo la persona edita esa lista, a mano.

## [0.24.0] - 2026-12-02

### Añadido

- `[recall] groups` en `episteme.toml`: grupos de proyectos hermanos. El recall por mensaje busca también en los otros proyectos del grupo (como mucho 2 de las 5 memorias, con el proyecto en su línea: `- [decision p4 · otro] …`) y mide en todo el grupo qué palabras son poco frecuentes (#95).
- Hook `Stop` (`context` con `${last_assistant_message}`): guarda los identificadores de la respuesta del agente (correos, rutas, nombres con punto, código y nombres propios) y el recall del mensaje siguiente los usa, aunque el mensaje sea solo una captura. No devuelve nada. Vuelve a correr `/episteme:setup` para añadirlo (#95).
- Una memoria sugerida por el recall puede volver a sugerirse tras 10 mensajes; antes no volvía hasta compactar o limpiar. Las de la bienvenida siguen sin repetirse (#95).
- `scripts/measure_prompt_recall.py`: mide, desde los transcripts de Claude Code, qué memorias sugiere el recall por mensaje, cuáles se leen y qué palabra del mensaje las trajo (#98).
- `[recall] ignore` en `episteme.toml`: palabras que el recall por mensaje no usa (ni del mensaje ni de la respuesta anterior). `scripts/measure_prompt_recall.py --suggest` propone la lista: las palabras de tus mensajes que trajeron memorias 5 veces o más y nunca se leyeron (#98).

### Corregido

- El recall por mensaje ya no sugiere memorias a partir de lo que mete Claude Code como mensaje: notificaciones de tareas en segundo plano, mensajes de otras sesiones o subagentes y el resumen de continuación (#96).

## [0.23.0] - 2026-11-25

### Añadido

- `/episteme:copilot`: activa GitHub Copilot CLI con episteme en el proyecto (`.github/mcp.json`, hooks en `.github/hooks/` y la regla en `.github/instructions/`), con bienvenida al empezar y contexto por mensaje (#88).
- `/episteme:agy` deja en el proyecto hooks de agy (`.agents/hooks.json`): bienvenida al empezar y contexto de cada mensaje. Los dos clientes usan `plugin/hooks/episteme-hook.py`, un cliente MCP de un solo uso que llama a `context` (#88).

### Corregido

- `/episteme-docs:docs`: el `suggested_path` de una página nueva ya no sale como `.md` sin nombre (o `-apps.md`) cuando un `include` es una página exacta (`…/docs/hooks` para `…/docs/hooks.md`, o `…/docs/mcp` para `…/docs/mcp-apps.md`): el prefijo se corta en el último `/` y la página conserva su nombre.
- `docs/instalacion.md` ya no dice que `episteme-docs` no carga en agy: `agy plugin install` lo convierte desde el manifiesto de Claude Code.
- `/episteme:scaffold`, hook `python-serena.py remind`: las búsquedas y lecturas que no son de Python ya no cuentan para la racha de Serena. No cuentan un `.py` dentro de un heredoc o de un texto entre comillas, una búsqueda con `--include=*.md` (u otro tipo), una búsqueda que también abarca carpetas fuera de `src/`, `tests/` y `scripts/`, ni un archivo que no es Python dentro de ellas (#87).

## [0.22.1] - 2026-11-24

### Corregido

- agy: la regla `plugin/rules/AGENTS.md` ya no lleva frontmatter, que agy inyectaba como texto (en `rules/AGENTS.md` no se usa).
- `/episteme:agy` avisa de que un servidor `episteme` global de agy tapa al del proyecto (agy usa el global sin avisar), no da la activación por hecha mientras siga ahí y la comprueba con los tools `eager` del proyecto. Los permisos negados en `agy -p` se leen en `stderr`.
- `/episteme:agy` ya no copia una ruta absoluta en `.agents/mcp_config.json`. Si el registro de Claude Code usa `uv run --directory <raíz del proyecto>`, quita el `--directory`: agy no expande variables en esa config y lanza el servidor en la carpeta desde donde corre.

## [0.22.0] - 2026-11-24

### Añadido

- `README.en.md`: traducción al inglés del README, con selector de idioma en ambos.
- El README explica con qué agentes funciona (tabla de Claude Code, agy y otros clientes MCP) y dice que el servidor no se conecta a la red.
- Las memorias nuevas llevan el campo `agent` con el nombre del cliente MCP que las creó (por ejemplo `claude-code`), puesto por el servidor tras `source`; `revise(action="set")` no lo deja cambiar.
- `docs/desarrollo.md` publica el resultado de la medición de embeddings del 15-11-2026 (bge-m3, 147 consultas reales: solo 3 ganan un vecino nuevo claro) y por qué no se construye el módulo.
- `scripts/bench_calls.py ab` mide también los tokens de cada corrida (entrada total, de caché y salida) y compara la mediana de tokens de entrada entre variantes.

### Cambiado

- El README presenta episteme como una sola memoria para todos los agentes y plantea el límite de búsqueda como «palabras clave curadas, no embeddings», con enlace a la medición.
- **`review` ya no marca como vieja una memoria que se usa.** `stale` exigía más de 90 días y `helpful` en 0, y `helpful` casi nunca sube. Ahora además la memoria no debe haberse leído (`read`) ni entregado como contexto (`context`) en los últimos 90 días, según `.index/activity.db`. Un `search` no cuenta, y un `read` cuenta solo las notas que abrió: ni las vecinas de `links` ni los enlaces de su cuerpo. Sin registro de actividad, rige el criterio anterior.
- El autor firma como Kenno en `LICENSE`, `pyproject.toml`, el `README.md` y los manifiestos de los plugins y del marketplace; el `README.md` enlaza además a la página del proyecto en benjamincriado.dev.

### Corregido

- `revise` ya no pierde cambios cuando dos procesos editan la misma nota a la vez (por ejemplo, dos `feedback` seguidos): toma un bloqueo del vault y, si el archivo cambió justo antes de escribir, lo relee y reaplica la acción (hasta 3 intentos). Los tests de integración pasan ahora `TZ` al servidor que arrancan.

## [0.21.0] - 2026-11-21

### Cambiado

- **El script del extractor ya no necesita regla de permiso.** Un hook `PreToolUse` (`Bash`) del plugin (`plugin/hooks/digest-allow.py`) aprueba solo el comando exacto de `transcript_digest.py`, dentro del agente `episteme:extractor` y con la ruta de la versión instalada del plugin. Al actualizar el plugin ya no hay que volver a correr `/episteme:setup` por este permiso; basta reiniciar Claude Code. `/episteme:setup` ya no escribe la regla `Bash(uv run … transcript_digest.py *)` y quita las que quedaron de versiones anteriores.

## [0.20.0] - 2026-11-21

**Aviso de rotura:** tras actualizar, vuelve a correr `/episteme:setup` en cada proyecto (los hooks llaman ahora a `context` con `mode` y se quitan del `allow` los permisos de tools que ya no existen). De 13 a 9 tools, sin alias.

### Añadido

- Llamar a un tool quitado (`surface`, `constraints`, `links`, `docs_status`, `docs_write`) no ejecuta nada: sin `hook_event` da `not_found: tool "<nombre>" was removed. Use <reemplazo> instead, and re-run /episteme:setup …`, y con `hook_event` una respuesta sin error con el aviso como `additionalContext`. Las instrucciones del servidor recomiendan `description` y `link=true` al guardar y `read(note, links=…)` para seguir enlaces; el README, el plugin y los diagramas hablan de 9 tools (8 sin zona `docs`).
- `remember(link=true)` escribe en `related` de la memoria nueva las mejores `link_candidates` (hasta 3) y las lista en `linked` de la respuesta. Las memorias viejas no se editan: sus enlaces de vuelta los calcula el índice. Sin `link`, nada cambia.
- `review` suma `orphans_linkable` a `totals` (huérfanas con al menos una candidata de enlace) y la «mantención pendiente» de la bienvenida lo cuenta como «huérfanas enlazables».
- `read(note, links="out"|"in"|"both", depth=1-3)` añade la clave `links` (enlaces salientes, backlinks y notas alcanzables); con `content=false` da frontmatter, esquema y enlaces sin cuerpo. Con `notes` da `invalid_argument`.
- `search` filtra por `priority_min` (1-5), `valid` (`"current"` o `"expired"`, según `valid_until`) y `linked_to` (notas con un enlace hacia o desde la nota dada). Si un filtro no deja nada, `hints` lo dice.
- **`description` en las memorias.** `remember` acepta una `description` opcional (una línea, hasta 160 caracteres) que se guarda en el frontmatter, se pasa por el filtro de credenciales y se valida también con `revise(action="set")`. Se muestra en la bienvenida, el contexto de tarea, las memorias sugeridas y las filas de `search`; si falta, se muestra la primera frase del cuerpo sin guardarla, y `remember` devuelve `description_hint`. Lee la `description` de las propiedades que el índice ya guarda: el esquema del índice no cambia y no se reconstruye. Sin migración de memorias viejas.

### Cambiado

- **Rotura:** el tool `links` se fusiona en `read` y desaparece, sin alias: `read(note, links=...)` devuelve lo mismo en la clave `links`. Vuelve a correr `/episteme:setup` para quitar `mcp__episteme__links` de los permisos.
- Los tools `surface` y `constraints` pasan a `context` como modos: `context(mode="surface", file|relative_path, limit, session)` y `context(mode="constraints", file|relative_path)`, con la misma salida y el mismo modo hook. Sin `file` ni `relative_path`, error `invalid_argument`. Rotura sin alias: vuelve a correr `/episteme:setup` para que los hooks `PreToolUse` y `PostToolUse` llamen a `context` y se quiten `mcp__episteme__surface` y `mcp__episteme__constraints` del `allow`. `scripts/measure_uptake.py` cuenta las entregas nuevas (`context` con `mode=surface|constraints`) y las filas antiguas del registro de actividad.
- `docs_status` y `docs_write` pasan a ser un solo tool, `docs(action="status"|"write", …)`, con los mismos argumentos y las mismas salidas. Un argumento que no corresponde a la acción, o la falta de `suite` en `write`, responde `invalid_argument`. Sigue registrándose solo con una zona `docs` y no lleva `read_only_hint`, porque escribe. Rotura sin alias: actualiza el plugin `episteme-docs` (su skill ya llama a `docs`) y vuelve a correr `/episteme:setup`, que ya no pone `docs_status` en el `allow` (`docs` pide permiso). Un `docs_status` que quedara en el `allow` de un proyecto no hace nada: bórralo.
- `revise` en una zona `docs` pide `docs(action="write")` (antes `docs_write`).

### Quitado

- Los tools `surface`, `constraints`, `links`, `docs_status` y `docs_write`, sin alias: sus reemplazos son `context(mode="surface")`, `context(mode="constraints")`, `read(note, links=…)`, `docs(action="status")` y `docs(action="write")`. De 13 tools quedan 9 (8 sin zona `docs`).

## [0.19.0] - 2026-11-21

### Quitado

- `[session] block_manual_compact`, que se ignoraba desde 0.18. Si sigue en el `episteme.toml`, el servidor no arranca («unknown key»): bórrala.

### Corregido

- La línea de la bienvenida que nombra el estado de una sesión anterior ya no sale sin `project_dir`, no cuenta los estados guardados sin carpeta (`worktree`), que valían para cualquiera, y un `--resume` que vuelve a recibir la bienvenida no nombra su propio estado.
- `session(action="save")` sin `project_dir`, la llamada habitual del agente, guarda la carpeta (`worktree`) que mandó un hook de esta sesión: el estado ya no vale para cualquier carpeta.
- Las suites de documentación ya no duplican el frontmatter cuando la página descargada trae el suyo (las de mise desde noviembre de 2026): `docs_check.py` y `docs_write` lo quitan antes de calcular el hash y de escribir. Las notas que quedaron con dos bloques se arreglan solas en la próxima revisión con `/episteme-docs:docs`, que las ve como cambiadas.

## [0.18.0] - 2026-11-21

### Cambiado

- **Al compactar, el resumen escribe el estado de la sesión.** El hook `PreCompact` (`session(action="gate")`) ya no frena el `/compact` manual: devuelve instrucciones para que el resumen termine con el estado al día entre `<estado-sesion>` y `</estado-sesion>`, y `PostCompact` (`capture`) lo guarda como el estado. Si lo último lo guardó el extractor, las instrucciones llevan su cuerpo. Tras compactar, `restore` responde una línea en lugar de repetir el estado, y no hace falta extractor. Si el resumen no trae el bloque, todo sigue como antes, pero el estado vuelve sin el resumen, que ya está en el contexto. `[session] compact_state = false` lo apaga.
- **Un estado por sesión.** El estado en uso es el del proceso o el de esta sesión de Claude Code (`session_id`), nunca «el más reciente de la carpeta»: una sesión nueva, o una segunda ventana en la misma carpeta, ya no reescribe el estado de otra. `/episteme:sesion retomar` toma el más reciente a propósito.
- **Una sesión nueva no carga el estado anterior.** Su primera bienvenida lo nombra en una línea, con su ruta y cuándo se guardó, y dice cómo retomarlo.
- **Extracción al retomar.** El estado guarda la ruta de su transcript (`transcript`). Si se retoma en otra sesión, `restore` pide extraer lo que esa sesión dijo después del último guardado, aunque se cerrara sin compactar ni limpiar.
- El hook de despertar del plugin (`extract-wake.py`) solo actúa tras `/clear`.
- El aviso «el estado de la sesión no se actualiza desde hace N mensajes» está apagado por defecto (`[session] nudge_every = 0`; con 1 o más vuelve).
- El registro de actividad anota la sesión también en las llamadas del agente (la que pasaron los hooks).
- **Menos memorias repetidas.** La bienvenida lista hasta 8 memorias (antes 10), con una sola de `_shared` (antes 3) salvo que sobre sitio; tras compactar se reenvía breve, solo con los recordatorios vencidos y las normas. `surface` trae 3 por defecto (antes 5), solo cuenta una mención del archivo si la memoria tiene prioridad 4 o más (como mucho 2 así) y no repite lo que la sesión ya recibió por la bienvenida o por mensaje. `context(mode="task")` ya no repite las normas entregadas.
- El hook `constraints` solo corre antes de las tools que editan (`Edit`, `Write` y las de edición de Serena), no antes de las de lectura de Serena.

### Obsoleto

- `[session] block_manual_compact` se acepta y se ignora; se quitará en la versión menor siguiente. El parámetro `trigger` de `session` también se ignora.

**Tras actualizar el plugin, vuelve a correr `/episteme:setup`**: los hooks `UserPromptSubmit` y `PostCompact` pasan `${cwd}` y `${transcript_path}`, y `PreCompact` ya no pasa `${trigger}`.

### Corregido

- El servidor anuncia su versión al conectarse (`serverInfo.version`, antes vacía), y `episteme.__version__` se lee de los metadatos del paquete en lugar de estar escrita a mano (seguía en 0.11.0). La versión solo se fija en `pyproject.toml`.

## [0.17.0] - 2026-11-21

### Añadido

- `docs_write` acepta `body_ref`: el cuerpo de la página por su hash, desde la bandeja `.index/docs-inbox/<suite>/<hash>.md` del vault, en vez de `body`. Comprueba el hash, respeta el tope de 2 MiB y borra el archivo tras escribir. `docs_status` devuelve `inbox`, la ruta de la bandeja de cada suite.
- Claves opcionales del manifiesto de una suite: `suite.markdown`, una plantilla de URL con `{path}` o `{page}` desde la que `docs_check.py diff --markdown` baja cada página en Markdown (la `source` sigue siendo la pública), y `suite.manual: true`, para una suite que se mantiene a mano y `/episteme-docs:docs` salta. `docs_status` devuelve las dos (#32).
- Notas propias de una suite con `origin: local` en vez de `source`: son válidas, quedan fuera de la comparación con el origen y `docs_status` las cuenta en `local`.

### Cambiado

- `docs_status` y `docs_write` solo existen si `episteme.toml` declara al menos una zona `mode = "docs"` (cambiar las zonas pide reiniciar el servidor); sin ella, las instrucciones del servidor tampoco nombran la skill de documentación.
- La skill de documentación pasa al plugin aparte `episteme-docs` (`plugin-docs/`, depende de `episteme`): ahora es `/episteme-docs:docs` y se instala con `claude plugin install episteme-docs@episteme`. Ya no carga en agy.
- `docs_check.py diff` usa `--inbox <dir>` en vez de `--out`, guarda cada página como `<hash>.md` y devuelve `hash` (y `title` en las nuevas). `/episteme-docs:docs` ya no pasa cuerpos de página por el modelo: sincroniza suites grandes (uv, mise, render) sin copiar cientos de KB en las llamadas.
- Las entradas `new` de `docs_check.py diff` traen `excerpt`, el primer párrafo de la página: `/episteme-docs:docs` saca de él el `type` y el `summary` sin leer el archivo de la bandeja.

### Eliminado

- El tool `checkpoint` y `[checkpoint] state_glob` (obsoletos desde 0.15.0; usa `session`). Una tabla `[checkpoint]` que quede en `episteme.toml` se ignora en silencio. Se van también el aviso por stderr al arrancar, el guardado del `estado.md` que hacía `session` gate y la caída de `session(action="restore")` al `estado.md` o al último checkpoint: sin estado en `sesiones/`, responde `found: false`. Quien tenga hooks que llamen a `checkpoint`, vuelva a correr `/episteme:setup`.

### Corregido

- El registro de actividad guarda el `slug` de las llamadas a `plan` (antes no quedaba rastro de qué plan se mostraba o archivaba). El texto del plan sigue sin registrarse.
- La rotación de planes ya no deja un plan para siempre cuando le falta `saved_at` o no se lee: cuenta desde `created`.
- `docs_check.py diff` ya no da por «cambiadas» las páginas cuya fuente se guardó sin `.md`: las baja por su variante Markdown, como las nuevas, y si solo hay HTML lo cuenta como error (`HTML instead of Markdown`) sin guardar nada. Reconoce `X`, `X/`, `X.md`, `X/index.md` y `X#sec` como la misma página (adiós a los duplicados) y ya no ofrece como nuevas las plantillas con `{…}`, `/.well-known/`, los `.json` ni los `.txt`. Una página nueva del `llms.txt` que falla va a `skipped` y no a `errors` (un enlace roto de un tercero ya no impide poner `synced`), y las páginas `deprecated` no se descargan.
- `docs_check.py diff` reconoce mejor lo que no es Markdown: HTML con BOM, con un comentario antes del doctype o que empieza por `<head>`, `<body>`, `<?xml` o `<svg`, JSON (`JSON instead of Markdown`) y páginas vacías (`empty page`). Ya no rechaza Markdown que empieza por una etiqueta como `<html-tag-in-md>` o `<div>`.

## [0.16.0] - 2026-11-19

### Añadido

- Hook `SessionStart` (`compact|clear`) en el plugin (`plugin/hooks/hooks.json` y `extract-wake.py`): de tipo `command` con `asyncRewake`, despierta al modelo tras `/compact` o `/clear` para que lance `episteme:extractor` sin esperar al siguiente mensaje. Solo actúa en proyectos con el hook `restore` de episteme en su `settings` (o en el de usuario). Necesita `uv`, como el extractor.
- `session(action="save")` acepta `until` (solo con `origin="extractor"`): la hora de la última entrada del transcript que leyó el extractor. Se guarda como `extracted_until`, `show` la devuelve y la orden de extracción siguiente empieza ahí.

### Cambiado

- El módulo `serena-python` de `/episteme:scaffold` solo pasa al aviso de Serena (`serena-hooks remind`) las búsquedas y lecturas de Python; las de Markdown, JSON y demás ya no cuentan para la racha. El hook `python-serena.py` gana la acción `remind` y `serena-python.json` la usa en lugar de llamar a `serena-hooks` directamente.
- Autor del paquete en `pyproject.toml` y titular de la licencia en `LICENSE` y en el `README.md`: Kenno. `pyproject.toml` declara también Python 3.15 en sus clasificadores.
- Diagramas del `README.md` al día con 0.15.0: la arquitectura muestra las 14 tools, agy y las zonas `sesiones/` y `planes/`; el de hooks cubre el día a día (con la copia del plan al aprobarlo) y dos nuevos explican el ciclo de una memoria y qué pasa al compactar o con `/clear`. `docs/hooks.md` incrusta también el de compactar.
- `SECURITY.md` cuenta entre los riesgos aceptados el estado de sesión y las copias de planes, que `session` y `plan` guardan sin pedir permiso y vuelven al contexto.

### Corregido

- La extracción tras un `/clear` (o un segundo `/compact`) ya no pierde lo que la sesión dijo mientras corría el extractor anterior: empezaba en el `saved_at` de su guardado, posterior a lo que había leído. El extractor pasa ahora el `hasta` del resumen como `until`.
- `/episteme:docs` usa la versión Markdown (`<url>.md`) de las páginas que un `llms.txt` lista sin extensión (Antigravity), en vez de guardar el HTML.

## [0.15.0] - 2026-11-18

### Añadido

- Tool `plan` y zona `planes/`: una copia de cada plan de plan mode en `planes/<proyecto>/<slug>.md`, una nota por slug (el nombre del archivo del plan) que se sobrescribe. `save` redacta las credenciales y corta a 200 000 caracteres; `show` lista los planes activos o devuelve uno; `archive` lo archiva sin borrarlo; `restore` apunta a la copia tras «clear context». La zona se añade sola si `episteme.toml` no la declara; solo la escribe `plan` (`revise` y `remember` responden `read_only_zone`), `search` la encuentra (sin las archivadas) y no sale en la bienvenida ni en las notas relacionadas de `context`. Los planes de Claude Code no se leen ni se tocan. Ver `docs/planes.md`.
- Hooks de `/episteme:setup`: `plan` save en `PreToolUse` con matcher `ExitPlanMode` (responde siempre vacío y nunca frena `ExitPlanMode`) y `plan` restore en `SessionStart` (`compact|clear`), que solo tras `clear` devuelve una línea con la ruta de la copia del plan de la tarea. `mcp__episteme__plan` va en el `allow`.
- Tabla `[plans]` en `episteme.toml` (`archive_days = 7`): la mantención de la primera bienvenida archiva los planes con `saved_at` de más de `archive_days` días, salvo el que enlaza un estado de sesión activo.
- Clave `plan` en el estado de sesión: `session(action="save")` acepta `plan` (un slug) y, si no se pasa, conserva el que tenía el estado o toma el plan vigente del proceso.
- Skill `/episteme:agy [tarea]`: activa agy (Google Antigravity CLI) en un proyecto ya conectado (`<proyecto>/.agents/mcp_config.json` con los `args` del registro de Claude Code, aviso de la entrada global `episteme` que choca de nombre, `.agents/` en `.git/info/exclude` y una comprobación con `agy -p`) y le delega tareas en segundo plano con `--mode plan`; agy propone memorias y Claude guarda las que valgan, anotando «propuesto por agy».
- Plugin para agy: `plugin/.antigravity-plugin/plugin.json` y la regla `plugin/rules/AGENTS.md` (`trigger: always_on`), con lo esencial de las instrucciones del servidor, que en agy no llegan al modelo. Se instala con `agy plugin install`. En agy no hay hooks.
- Columna `client` en el registro de actividad (`activity.db`): el nombre del cliente MCP de cada llamada. La migración de v1 a v2 conserva el historial. Con agy, la sesión sale de `_meta` (`antigravity.google/root_conversation_id`).

### Cambiado

- Las skills `reminder`, `mantencion` y `sesion` sirven a Claude Code y a agy: la carga con `ToolSearch` solo vale «En Claude Code» y, en agy, los argumentos son lo que se escribió después del comando.
- Las instrucciones del servidor (`INSTRUCTIONS`) son neutras respecto del cliente.

## [0.14.0] - 2026-11-18

### Añadido

- Skill `/episteme:scaffold`: crea desde plantillas o audita `README.md`, `CLAUDE.md`, `CHANGELOG.md`, `.github/` (`CONTRIBUTING.md`, `ESTILO.md`, plantilla de PR y `.gitmessage`), `.claude/rules/docs.md` y `.gitignore`, con los comandos del stack detectado. Con `auditar` es de solo lectura; nunca hace commits. Ofrece módulos locales: `reglas-python`, `serena-python`, `session-brief`, `doc-review` y `claude-local`.
- Módulo `doc-review`: un hook de `SessionStart` que mide la actividad de git desde la marca `<!-- doc-review: … -->` de `README.md` y `CLAUDE.md` y pide a Claude revisarlos al cerrar la tarea cuando pasan del umbral.
- `/episteme:setup` sugiere `/episteme:scaffold` al final si al proyecto le falta `README.md`, `CLAUDE.md` o `.github/CONTRIBUTING.md`.
- Suites de documentación: un modo de zona nuevo, `docs`, para la documentación de terceros en `docs/` del vault. Solo la cambia el tool nuevo `docs_write`, que crea o actualiza una página y no la reescribe si el cuerpo no cambió; `docs_status` (solo lectura) lista las suites con sus conteos y, por suite, las páginas con el hash de su cuerpo. El manifiesto de cada suite va en el frontmatter de su `README.index.md` (`suite: {upstream, include, context7, synced}`). Ver `docs/documentacion.md`.
- La skill `/episteme:docs [suite]` pone al día todas las suites o la que se nombre: filtra por la fecha de Context7, baja las páginas con su script (`docs_check.py`, en la máquina de la persona: el servidor sigue sin HTTP), muestra cuántas cambiaron, son nuevas o desaparecieron, y las escribe con `docs_write`. Las que desaparecen pasan a `status: deprecated`; nada se borra.
- `/episteme:setup` añade `docs_status` al `allow`; `docs_write` sigue pidiendo permiso.
- Tool `session` y zona `sesiones/`: el estado de la sesión es una nota viva por hilo de trabajo en `sesiones/<proyecto>/`, con la plantilla de `session`. `save` lo crea o lo reescribe entero, `show` y `restore` lo devuelven (el de este proceso o el activo más reciente del mismo worktree), `template` da el esqueleto de cualquier tipo y `archive` lo archiva sin borrarlo. Rechaza credenciales como `remember`. La zona se añade sola si `episteme.toml` no la declara; solo la escribe `session` (`revise` y `remember` responden `read_only_zone`) y no sale en la bienvenida ni en las notas relacionadas de `context`. Ver `docs/sesion.md`.
- Tabla `[session]` en `episteme.toml` (`extract`, `block_manual_compact`, `archive_days = 7`, `nudge_every = 12`). La mantención de la primera bienvenida archiva los estados con `saved_at` de más de `archive_days` días, aunque `archive_expired` esté desactivado.
- El registro de actividad guarda también los argumentos `trigger`, `source`, `reason` y `origin`.
- Momentos de guardado del estado: las instrucciones del servidor piden `session(action="save")` en los hitos de la tarea, la bienvenida avisa tras 12 mensajes sin guardar (`[session] nudge_every`) y `session(action="gate")` en `PreCompact` frena una vez un `/compact` manual cuando el estado lleva 5 mensajes o más sin guardarse (repetirlo compacta igual).
- Acciones de hook de `session`: `capture` (`PostCompact`) guarda el resumen de la compactación en `## Resumen de compactación`, sin el bloque `<analysis>` y con las credenciales redactadas; `end` (`SessionEnd` con `clear`) recuerda el transcript; `restore` con `source` añade la orden de lanzar el agente `episteme:extractor`.
- Agente `episteme:extractor` del plugin (Sonnet, esfuerzo bajo, en segundo plano): resume el transcript con `transcript_digest.py`, reescribe el estado con la plantilla y guarda como mucho 3 memorias con el tag `origen/extractor`.
- Skill `/episteme:sesion` (`guardar`, `retomar`, `plantilla`), que reemplaza a `/episteme:pausa`.
- Plantillas de cuerpo para cada tipo de memoria (secciones `## …`, con «Nada.» en las vacías). `remember` avisa con `template_hint` cuando un cuerpo de 300 caracteres o más no trae las secciones de su tipo (sin contar mayúsculas, tildes ni la numeración: `## 1. Situación` vale); nunca rechaza por formato. Ver «Plantillas» en `docs/tools.md`.

### Cambiado

- `revise` responde `read_only_zone` en una zona `docs` y pide `docs_write`. `review` cuenta esas zonas como de solo lectura y el backup no las incluye.
- Las instrucciones del servidor dicen que las suites de `docs/` cambian solo con `/episteme:docs`.
- `search` oculta por defecto los estados de sesión archivados, como las memorias archivadas.
- Hooks de `/episteme:setup`: `session` gate en `PreCompact`, capture en `PostCompact`, end en `SessionEnd` (`clear`) y restore en `SessionStart` (`compact|clear`) en lugar de los de `checkpoint`. `session` y el script del extractor van al `allow`. Vuelve a correr `/episteme:setup` para fusionarlos.
- Los eventos `PostCompact` y `SessionEnd` se aceptan como `hook_event` y no devuelven nada.

### Eliminado

- Skill `/episteme:pausa`: usa `/episteme:sesion`. Las memorias que guardó siguen en `memory/` y caducan solas.

### Obsoleto

- `checkpoint` y `[checkpoint] state_glob`: siguen funcionando en esta versión y se eliminan en la próxima; usa `session`. Con `state_glob` configurado, el servidor avisa por stderr al arrancar y las respuestas de `checkpoint` traen `deprecated`. `session(action="restore")` cae a `checkpoint` cuando no hay estado gestionado.

## [0.13.2] - 2026-11-16

### Seguridad

- `checkpoint` (save) rechaza con `invalid` los patrones de `files` que casan con todo (`*`, `**`, `**/*`, `*.*`) copiados del `estado.md`, igual que `remember` y `revise`.

## [0.13.1] - 2026-11-16

### Cambiado

- Las consultas SQL de `index/store.py` que llevan nombres de tabla o de columna se arman con un helper en vez de f-strings. Ya no hacen falta los `# nosec B608` y bandit no da hallazgos ni avisos.

### Seguridad

- Los avisos y listados que llegan a la terminal quitan las secuencias de escape enteras (CSI, OSC, DCS…), no solo su carácter inicial. Antes quedaban restos como `[2J` o `]0;título` en el texto.

## [0.13.0] - 2026-11-16

### Añadido

- Licencia MIT (`LICENSE`), con sus metadatos en `pyproject.toml` (autor, palabras clave, clasificadores y URLs), `plugin.json` y `marketplace.json`, y la sección «Licencia» del README.
- Archivos de comunidad: `SECURITY.md`, `.github/CONTRIBUTING.md`, plantillas de issue y de PR, `CODEOWNERS`, `.gitmessage`, `copilot-instructions.md`, `.gitattributes` y `.editorconfig`.
- Workflows `stale` y `dependency-review`, y `zizmor` en el job `lint` del CI.

### Cambiado

- La instalación es por HTTPS (`git+https://github.com/Bajmein/episteme@<tag>`) y no pide credenciales; `git+ssh` queda como alternativa. La documentación, `/episteme:setup` y `scripts/bench_calls.py` ya no hablan de repo privado ni de colaboradores.
- `docs/instalacion.md` avisa de que `episteme` en PyPI es otro proyecto.
- El ejemplo de `keywords` en la descripción de `remember` usa un nombre ficticio.
- Los workflows fijan las acciones por SHA, declaran `permissions` mínimos y desvían los PR de forks y de Dependabot a `ubuntu-latest`.
- El CI de Windows vuelve a correr en `main` y en los PR que tocan código, tests o dependencias, pero solo en un repo público (en uno privado se omite).
- El vault de prueba (`tests/fixtures/vault/docs/claude-code/` y `docs/llms.txt`) ya no copia documentación de terceros: son 45 notas propias, breves y sintéticas, con títulos y aliases propios; conservan su ruta salvo cinco de `others/`, renombradas sin nombres de terceros. Solo afecta a los tests.
- Se quitan los `# nosec` que sobraban, y el de `yaml.load` pasa a una línea propia para que bandit no avise. Los de SQL en `index/store.py` se quedan: sin ellos sale B608, y bandit 1.9.4 avisa igual porque revisa cada trozo del f-string.

### Seguridad

- Una nota con alias YAML en el frontmatter (`&a` y `*a` anidados) ya no deja el servidor colgado: los alias se rechazan, la nota queda con `fm_valid` falso y el frontmatter no puede pasar de 64 KB. Efecto: una nota que reutilice un ancla (`<<: *base`) queda con `fm_valid` falso.
- El índice salta las notas de más de 2 MB (con un aviso en el log, una vez por nota y tamaño); `read` explica que la nota pesa demasiado en vez de dar `not_found`; `revise` rechaza un cambio que dejaría una nota por encima de 2 MB (antes la memoria desaparecía del índice), y `remember` rechaza un `body` de más de 100.000 caracteres.
- `search` y `context` (`task`) descartan lo que pase de 32 términos o 2.000 caracteres en la consulta.
- Los avisos y listados que llegan a la terminal o al contexto (`systemMessage` de `SessionStart`, el aviso de `checkpoint`, las líneas de bienvenida, `surface` y recordatorios) quitan los caracteres de control (`ESC`, `BEL`, C1, marcas bidi) de los títulos, de `task_title` y de la primera frase de cada línea, y cortan cada título a 120 caracteres. El aviso de `SessionStart` conserva sus líneas. Antes, un `estado.md` o una memoria podían cambiar el título de la ventana o borrar la pantalla.
- El filtro de credenciales detecta más casos: claves `sk-proj-…`, `Authorization: Bearer …` (sin distinguir mayúsculas), asignaciones como `DB_PASSWORD=…`, `AWS_SECRET_ACCESS_KEY=…` o `"password": "…"` (en una asignación, el valor tiene que tener un dígito y no llevar corchetes ni paréntesis, para que «token: identificador» no bloquee), claves con caracteres de ancho cero (se normaliza antes de buscar) y `$secreto` en una URL (solo `$NOMBRE` en mayúsculas cuenta como marcador). Ahora también revisa `project` en `remember` y los valores anidados de `revise(action="set")`; `edit` rechaza un texto con más credenciales que el que reemplaza.
- `remember` y `revise` rechazan en `files` los patrones que casan con todo (`*`, `**`, `**/*`, `*.*`).
- `project` solo admite `[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}`: ya no se crean carpetas ocultas ni nombres de 300 caracteres, y una ruta con byte nulo o demasiado larga da `invalid_argument` sin mostrar la ruta absoluta del vault.
- `/episteme:setup` ya no copia la base y la clave de OMEGA a una ruta fija de `/tmp`: usa una carpeta privada (`mktemp -d`) y pide borrarla al terminar. `docs/migracion-omega.md` también usa `mktemp -d`.
- La skill de setup y la documentación dejan de llamar «de solo lectura» a `context` (su primera bienvenida puede archivar memorias vencidas y lanzar el backup) y aclaran que el `deny` de `Read`/`Edit` sobre el vault no cubre Bash: es una barrera contra el uso accidental, no un aislamiento.
- El backup ya no sigue enlaces simbólicos: un `episteme.toml` que es un symlink se rechaza al arrancar, y los temporales del backup llevan el prefijo `.episteme-backup-` (la rotación solo borra esos, no los `.tmp-*` de otros programas en `backup.dir`).
- `.index/` se crea con permisos 0700 y sus bases (`index.db`, `activity.db`, `maintenance.db`) con 0600 en Linux y macOS.
- El registro de actividad sustituye por `[redacted: <tipo>]` los argumentos que parecen una credencial.
- `checkpoint` (save) copia del frontmatter de `estado.md` solo `estado`, `etapa`, `tags`, `keywords` y `files`, y rechaza con `invalid_argument` un `estado.md` que parece contener una credencial.

## [0.12.0] - 2026-11-16

### Añadido

- `scripts/measure_semantic.py` lista las memorias huérfanas con sus candidatas a enlazar por significado, y dice cuáles ya ofrece `review` (`--link-score`).

### Cambiado

- `index.db` ocupa cerca de la mitad: el índice de búsqueda ya no guarda su propia copia del texto (con SQLite 3.43 o posterior) y el cuerpo solo se guarda para las memorias. Al arrancar la versión nueva, el índice se rehace una vez y devuelve al disco el espacio que sobra.

## [0.11.0] - 2026-11-16

### Añadido

- `remember` avisa con `keywords_hint` cuando una memoria se guarda sin `keywords`.
- `remember` avisa con `links_hint` cuando una memoria se guarda sin enlaces.
- `scripts/measure_index.py`: mide cuánto tarda el indexado completo, el incremental y la comprobación sin cambios, sobre una copia del vault.
- `scripts/measure_semantic.py`: compara la búsqueda por palabras con los vecinos semánticos de un modelo de Ollama.
- `scripts/measure_links.py`: mide cuántas memorias están enlazadas por `related` y qué aportarían sus vecinas.
- `scripts/measure_links.py` mide además todos los wikilinks en ambos sentidos (qué alcanzan los backlinks), separa los enlaces migrados de OMEGA de los nativos, da una línea base con los pares del mismo proyecto y, con el registro de actividad (`--days`), cuenta las memorias leídas tras un `search` que no estaban en el resultado pero eran vecinas de uno.

### Cambiado

- El aviso de mantención y `/episteme:mantencion corta` ofrecen una ronda corta con los 3 casos más claros.
- `context(mode="task")` sigue los enlaces de cualquier tipo, no solo `related`.
- `review` entrega cada huérfana con hasta 3 candidatas a enlazar y solo cuenta las memorias activas; `/episteme:mantencion huerfanas` las recorre por tandas.

### Corregido

- `surface` ya no deja de mostrar memorias nuevas cuando las primeras ya habían salido en la sesión.
- `scripts/measure_uptake.py` ya empareja las entregas con las lecturas del agente. Las llamadas del agente no traen sesión, así que el informe daba 0 entregas seguidas de lectura y 0 sesiones con lecturas. Ahora cada llamada sin sesión toma la última que informó un hook desde el mismo proceso del servidor.

## [0.10.1] - 2026-11-13

### Cambiado

- Refactor interno para bajar la complejidad del código (PR #63 a #75), guiado por el análisis de CodeScene: funciones más cortas y con menos anidación en el motor de búsqueda y lectura, el vault, el parser de Markdown, el índice, las memorias y los hooks. No cambia nada de lo que se usa: las herramientas, sus parámetros, sus respuestas y sus mensajes de error son los mismos.
- Segunda ronda del mismo refactor (PR #77 a #84): el motor, la memoria de cada mensaje, el registro de las herramientas y los scripts `migrate_omega.py`, `bench_calls.py` y `measure_uptake.py`. Tampoco cambia nada de lo que se usa: las opciones y la salida de los scripts son las mismas.

### Corregido

- El archivado automático de memorias vencidas (`archive_expired = true`) ya no archiva una memoria a la que se le quitó `valid_until` a mano después de indexarla. Antes, si el índice aún no se había puesto al día, la daba por vencida. Ahora todas las comprobaciones de vencimiento leen `valid_until` como fecha, y una fecha ausente o ilegible nunca vence.

## [0.10.0] - 2026-11-13

### Añadido

- El plugin `episteme` de Claude Code, con el propio repo como marketplace (`claude plugin marketplace add Bajmein/episteme` y `claude plugin install episteme@episteme`). Trae las skills y no el servidor, que se sigue registrando por proyecto. Además de `/episteme:setup`, suma tres skills: `/episteme:pausa` (guarda el estado de la tarea antes de `/clear` o de cerrar y lo retoma después, para los proyectos sin `estado.md`), `/episteme:mantencion` (guía la revisión de memorias que informa `review`, con aprobación grupo por grupo) y `/episteme:reminder` (un recordatorio de prioridad 5 del proyecto). Las skills se actualizan con `claude plugin update episteme@episteme` cuando sale una versión nueva.
- Después de compactar o de `/clear`, la bienvenida trae además las memorias que el agente escribió o leyó antes en esa sesión («De esta sesión», hasta 8), y la persona ve en el terminal una línea en verde que dice qué se recuperó y qué tarea se retomó. El hook `SessionStart` de `context` pasa a recibir `"source": "${source}"`: quien ya tenga los hooks instalados puede añadirlo con `/episteme:setup` (sin él, el aviso no distingue entre compactar y `/clear`).

### Cambiado

- La skill `episteme-setup` pasa a ser `/episteme:setup` y se instala con el plugin, no enlazando una carpeta del clone. Quien la tenía enlazada borra el enlace (`~/.claude/skills/episteme-setup`) e instala el plugin; si no, quedan las dos.
- El `README.md` pasa a ser una presentación en lenguaje simple, con dos diagramas (arquitectura y hooks de una sesión, en `static/diagrams/`). El detalle que tenía se mueve sin cambios a `docs/`: instalación, configuración, tools y memorias, hooks, mantención, migración de OMEGA y desarrollo.

## [0.9.1] - 2026-11-13

### Cambiado

- `review` solo marca como contradicción posible un par de decisiones o constraints con similitud de texto de 0,15 o más. Antes bastaba con compartir un archivo de `files`, y las decisiones que tocan un archivo concurrido (`server.py`) salían todas emparejadas entre sí.
- El paquete se construye con `uv_build` en lugar de hatchling. El wheel no cambia; el sdist ya solo lleva `src/`, `README.md` y `pyproject.toml` (antes arrastraba `tests/`, `.claude/` y `.github/`).

## [0.9.0] - 2026-11-13

### Añadido

- Mantención automática configurable (`[maintenance]` y `[backup]` en `episteme.toml`): en la primera bienvenida de cada sesión, `context` avisa de los pendientes de `review`, archiva las memorias vencidas (opcional) y deja un `.tar.gz` rotado del vault (opcional), una vez por periodo y coordinado entre procesos con `.index/maintenance.db`. `context` deja de ser de solo lectura.
- Dependabot: PR semanal del ecosistema `uv` y mensual de GitHub Actions.
- Este `CHANGELOG.md`.

### Cambiado

- El paquete pide Python 3.14 o superior (antes 3.11); el repo y el CI usan 3.15, fijado en `.python-version`.
- Dependencias actualizadas en `uv.lock` (pydantic 2.14.3, pytest 9.2.0, ruff 0.17.5).
- El `README.md` abre con banner y badges.

## [0.8.0] - 2026-11-13

### Añadido

- `remember` rechaza el texto que parece una credencial (también en tags y archivos) y, cuando bloquea un duplicado, dice qué hacer.
- Aviso para guardar cuando la sesión no ha escrito ninguna memoria, registro de lo entregado por sesión y `surface` por memoria.
- La bienvenida reserva 160 caracteres y avisa de las normas y los recordatorios vencidos que quedaron fuera.
- `review` informa de las memorias vencidas.
- `checkpoint`: marca de corte, aviso de checkpoint guardado y filtro por worktree.
- `episteme-setup` desactiva la memoria automática nativa, carga los tools diferidos y revisa los settings.
- `scripts/measure_uptake.py`: cruza entregas y lecturas del registro de actividad.

### Corregido

- `checkpoint` archiva lo obsoleto solo dentro del worktree y no usa el worktree sin `project_dir`.
- La reserva de la bienvenida se calcula con la línea de aviso real.
- `measure_uptake` conserva las llamadas de la sesión con `--project` y respeta las rutas de lectura pedidas.

## [0.7.0] - 2026-11-12

### Añadido

- `search(match="any")`: varias palabras o variantes en una sola llamada.
- `read(notes=[…])`: varias notas en una sola llamada.
- `scripts/bench_calls.py`: reproduce una ráfaga de llamadas y corre un A/B con un agente.

### Cambiado

- Rendimiento: el snippet de `search` se busca por líneas y se omite en las llamadas internas; `fold_with_map` pliega de una vez los tramos ASCII.
- Las instrucciones del servidor, el `README.md` y las reglas explican las consultas por lote.

## [0.6.0] - 2026-11-11

### Añadido

- Registro de las llamadas a los tools en `.index/activity.db`.
- `context`: recordatorios, memorias que coinciden con el mensaje del usuario y bienvenida reenviada tras compactar.
- `remember`: `keywords`, similares de otros ámbitos, tags nuevos y candidatas a enlazar.
- `read`: outline a pedido y modo solo outline.
- `search`: filas más completas, filtro por zona, facetas y pistas cuando no hay resultados.
- `review`: grupos de memorias similares, títulos cortados y alcance de todos los proyectos.
- `surface` corre también en `Read` y no repite dentro de una sesión.
- `scripts/measure_recall.py`: mide el recall con lematización y trigramas sobre un vault.
- `episteme-setup`: registro multicuenta con scope local o de proyecto.

### Cambiado

- La bienvenida limita las memorias compartidas y el contexto de tarea se filtra por relevancia.
- Instrucciones del servidor más precisas, con la regla para cuando el servidor no aparece.

### Corregido

- La salida de `UserPromptSubmit` y `SessionStart` se entrega como `additionalContext`.
- `surface` vuelve a entregar tras una compactación.

## 0.5.0 - 2026-10-29

### Añadido

- `revise` con `set` mueve la memoria cuando cambia su `type` o su `project`.
- `migrate_omega.py`: rutas de Windows, informe de los proyectos omitidos y `--unassigned`.
- `episteme-setup`: migración en Windows, reinicio tras registrar y `settings.local.json`.

## 0.4.1 - 2026-10-29

### Añadido

- Instalación en Windows por `git+https` y skill `episteme-setup`.
- El CI corre también en `windows-latest`.

### Corregido

- `project_relative` reconoce `project_dir` con rutas de Windows.
- El índice cierra la conexión cuando un pragma falla sobre un índice corrupto.

## 0.4.0 - 2026-10-24

### Añadido

- `remember` nombra el archivo con un slug corto, sin palabras vacías, y acepta el parámetro `slug`.

### Corregido

- Los nombres y las fechas de las memorias usan la fecha local.

## 0.3.3 - 2026-10-22

### Corregido

- La migración de OMEGA reconoce el texto del harness después del prefijo «Decision:».

## 0.3.2 - 2026-10-22

Sin tag propio: salió dentro de `v0.3.3`.

### Corregido

- La migración de OMEGA acepta frontmatter en estilo de bloque y se salta el texto del harness.

## 0.3.1 - 2026-10-22

### Corregido

- `search` encuentra palabras con guion, `review` agrupa las notas de solo lectura y las líneas de las listas se calculan a demanda.

## 0.3.0 - 2026-10-22

### Añadido

- `search`: búsqueda solo por tags, reintento con OR, términos por prefijo y palabras vacías del español.
- La bienvenida trae las normas y los recordatorios próximos; `revise` acepta `dismiss`.
- `checkpoint` restaura desde el `estado.md` vivo, con `task_title`, y archiva lo obsoleto.
- `surface` y `constraints` aceptan `relative_path` y se saltan las memorias vencidas y los tipos que son ruido.
- Los enlaces se resuelven primero en la misma carpeta; `review` da totales y filtra por zona; la extracción de tags es más estricta.
- `migrate_omega.py` asocia rutas a archivos, limpia prefijos y lee la prioridad y los recordatorios de `omega.db`.

### Cambiado

- Rendimiento del índice: caché de los listados de directorio y reenlace incremental.

### Corregido

- El parser reinicia el estado de código indentado alrededor de los bloques con cerca.

## 0.2.0 - 2026-10-20

### Cambiado

- **Incompatible:** `episteme-mcp` pasa a llamarse `episteme` (paquete y comando) y el índice se mueve de `<vault>/.episteme/` a `<vault>/.index/`.
- Sin `--vault` ni `EPISTEME_VAULT`, el servidor usa `~/.episteme` y lo crea con un `episteme.toml` mínimo si no existe.

## 0.1.0 - 2026-10-19

### Añadido

- Primera versión: servidor MCP por stdio sobre un vault Markdown, con configuración de zonas y confinamiento de rutas.
- Parser de Markdown, resolución de enlaces e índice en SQLite.
- Tools `search`, `read` y `links`; `remember` y `revise` con validación del esquema; `review` y `context`; los tools para hooks.
- `scripts/migrate_omega.py` para migrar un export de OMEGA.

[Sin publicar]: https://github.com/Bajmein/episteme/compare/v0.42.0...HEAD
[0.42.0]: https://github.com/Bajmein/episteme/compare/v0.41.0...v0.42.0
[0.41.0]: https://github.com/Bajmein/episteme/compare/v0.40.0...v0.41.0
[0.40.0]: https://github.com/Bajmein/episteme/compare/v0.39.0...v0.40.0
[0.39.0]: https://github.com/Bajmein/episteme/compare/v0.38.0...v0.39.0
[0.38.0]: https://github.com/Bajmein/episteme/compare/v0.37.0...v0.38.0
[0.37.0]: https://github.com/Bajmein/episteme/compare/v0.36.0...v0.37.0
[0.36.0]: https://github.com/Bajmein/episteme/compare/v0.35.0...v0.36.0
[0.35.0]: https://github.com/Bajmein/episteme/compare/v0.34.0...v0.35.0
[0.34.0]: https://github.com/Bajmein/episteme/compare/v0.33.0...v0.34.0
[0.33.0]: https://github.com/Bajmein/episteme/compare/v0.32.0...v0.33.0
[0.32.0]: https://github.com/Bajmein/episteme/compare/v0.31.1...v0.32.0
[0.31.1]: https://github.com/Bajmein/episteme/compare/v0.31.0...v0.31.1
[0.31.0]: https://github.com/Bajmein/episteme/compare/v0.30.0...v0.31.0
[0.30.0]: https://github.com/Bajmein/episteme/compare/v0.29.0...v0.30.0
[0.29.0]: https://github.com/Bajmein/episteme/compare/v0.28.0...v0.29.0
[0.28.0]: https://github.com/Bajmein/episteme/compare/v0.27.0...v0.28.0
[0.27.0]: https://github.com/Bajmein/episteme/compare/v0.26.0...v0.27.0
[0.26.0]: https://github.com/Bajmein/episteme/compare/v0.25.0...v0.26.0
[0.25.0]: https://github.com/Bajmein/episteme/compare/v0.24.0...v0.25.0
[0.24.0]: https://github.com/Bajmein/episteme/compare/v0.23.0...v0.24.0
[0.23.0]: https://github.com/Bajmein/episteme/compare/v0.22.1...v0.23.0
[0.22.1]: https://github.com/Bajmein/episteme/compare/v0.22.0...v0.22.1
[0.22.0]: https://github.com/Bajmein/episteme/compare/v0.21.0...v0.22.0
[0.21.0]: https://github.com/Bajmein/episteme/compare/v0.20.0...v0.21.0
[0.20.0]: https://github.com/Bajmein/episteme/compare/v0.19.0...v0.20.0
[0.19.0]: https://github.com/Bajmein/episteme/compare/v0.18.0...v0.19.0
[0.18.0]: https://github.com/Bajmein/episteme/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/Bajmein/episteme/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/Bajmein/episteme/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/Bajmein/episteme/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/Bajmein/episteme/compare/v0.13.2...v0.14.0
[0.13.2]: https://github.com/Bajmein/episteme/compare/v0.13.1...v0.13.2
[0.13.1]: https://github.com/Bajmein/episteme/compare/v0.13.0...v0.13.1
[0.13.0]: https://github.com/Bajmein/episteme/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/Bajmein/episteme/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/Bajmein/episteme/compare/v0.10.1...v0.11.0
[0.10.1]: https://github.com/Bajmein/episteme/compare/v0.10.0...v0.10.1
[0.10.0]: https://github.com/Bajmein/episteme/compare/v0.9.1...v0.10.0
[0.9.1]: https://github.com/Bajmein/episteme/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/Bajmein/episteme/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/Bajmein/episteme/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/Bajmein/episteme/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/Bajmein/episteme/releases/tag/v0.6.0
