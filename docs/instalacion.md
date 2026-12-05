# Instalación

[← Volver al README](../README.md)

Se distribuye en PyPI como `episteme-memory` (el comando sigue siendo `episteme`). Orden de preferencia: 1. `uv tool install episteme-memory` (o `uvx`), 2. `pipx install episteme-memory`, 3. desde GitHub (ver más abajo), 4. `pip install episteme-memory`, solo si no hay uv ni pipx. Basta [uv](https://docs.astral.sh/uv/); git solo hace falta para la vía GitHub. uv consigue Python 3.14 o superior si falta (el servidor comprueba al arrancar que SQLite tiene FTS5).

Lo más corto es instalar el plugin (ver [El plugin](#el-plugin)) y correr `/episteme:setup` en cada proyecto: registra el servidor, fusiona permisos y hooks en `.claude/settings.json` y añade la regla al `CLAUDE.md`. A mano, son estos pasos.

## Linux y macOS

El servidor se registra en un `.mcp.json` en la raíz del proyecto, excluido de git (`.git/info/exclude`) y aprobado con `"enabledMcpjsonServers": ["episteme"]` en `.claude/settings.local.json`. Un solo archivo sirve a todas las cuentas de Claude Code de la máquina y a Copilot CLI. Fijando la versión de PyPI:

```json
{
  "mcpServers": {
    "episteme": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "episteme-memory==0.42.0", "episteme", "--project", "fabrik"]
    }
  }
}
```

Si tienes el binario `episteme` en el PATH (`uv tool install episteme-memory`; con pipx, `pipx install episteme-memory`), pon en `command` su ruta absoluta (`command -v episteme`) y en `args` solo `["--project", "fabrik"]`: la ruta va completa porque agy, que copia esta entrada, no expande variables. Los hooks de agy y Copilot solo arrancan el servidor de un proyecto si su registro pasa la lista de [Qué acepta el hook de un proyecto](hooks.md#qué-acepta-el-hook-de-un-proyecto): `--from` solo del repo de episteme o de `episteme-memory`, `--directory` y `--vault` fuera del proyecto, y `uv run` siempre con `--directory`. Un registro propio entra con `EPISTEME_HOOK_COMMANDS`. Una cuenta que no aceptó la confianza de la carpeta ve `episteme` como «⏸ Pending approval» en `/mcp` hasta aceptarla.

Si el proyecto estaba registrado en scope local (`claude mcp get episteme` dice «Local config»), quita ese registro en cada cuenta (`claude mcp remove --scope local episteme`, con un respaldo del `.claude.json` antes): el scope local tiene prioridad sobre el `.mcp.json` y lo taparía.

Alternativa desde GitHub (repo público, sin credenciales por HTTPS): `uv tool install git+https://github.com/Bajmein/episteme@<tag>`, o `git+ssh://git@github.com/Bajmein/episteme@<tag>` si ya usas SSH con GitHub; el paquete se llama `episteme-memory`. En `.mcp.json`, `"args": ["--from", "git+https://github.com/Bajmein/episteme@<tag>", "episteme", "--project", "fabrik"]`: con `uvx --from <origen>`, lo que sigue al origen es el ejecutable (`episteme`). Sin `--vault` usa el vault global `~/.episteme` y lo crea, con un `episteme.toml` mínimo (zona `memory`), si no existe.

Actualizar es correr [`episteme-update.py`](#actualizar-episteme) (con el binario instalado reinstala la tool con `==`; un registro `uvx` con `==X.Y.Z` en `args` del `.mcp.json` lo cambias a mano). Para desarrollo, una entrada aparte `episteme-dev` en el mismo `.mcp.json` (y en `enabledMcpjsonServers`) que no fija versión: `"command": "uv", "args": ["run", "--directory", "<ruta del clone>", "episteme", "--project", "fabrik"]`.

## Windows

Requiere [uv](https://docs.astral.sh/uv/); [Git for Windows](https://git-scm.com/download/win) solo para la vía GitHub (Claude Code ya lo pide):

```powershell
winget install --id=astral-sh.uv -e
```

Se instala por HTTPS, sin iniciar sesión en GitHub, con el mismo `.mcp.json` de arriba (cambia `fabrik` por tu proyecto; el binario se busca con `(Get-Command episteme).Source`). El vault por defecto es `%USERPROFILE%\.episteme`; `--vault` acepta una ruta absoluta de Windows (`"C:\\Users\\ana\\notas"` en el JSON). El bloque de hooks es el mismo. Dentro de WSL, sigue la instalación de Linux.

## Después de registrar

1. `claude mcp list` (o `/mcp` dentro de Claude Code) muestra `episteme` conectado. La primera vez tarda: uv descarga el paquete y las dependencias. Una sesión abierta antes del registro no ve los tools (ni sus subagentes) hasta reiniciar Claude Code.
2. Copia el bloque de [Hooks](hooks.md) y los permisos recomendados en `.claude/settings.local.json` del proyecto, o en `.claude/settings.json` si todo el equipo tiene episteme registrado (con el servidor en un `.mcp.json` sin versionar, a quien no lo tenga le fallarían los hooks). En modo auto, Claude Code no deja que el agente edite estos archivos: lo hace la persona.
3. Añade al `CLAUDE.md` del proyecto: «Vault `episteme`: solo los tools de episteme; ni CLI, ni Bash, ni Read/Edit/Write sobre el vault. Si los tools `mcp__episteme__*` salen como diferidos, cárgalos con ToolSearch (`select:mcp__episteme__context,mcp__episteme__search,mcp__episteme__read,mcp__episteme__remember,mcp__episteme__revise`) antes de usarlos; si no aparecen ni diferidos, dilo antes de seguir.»

## Los plugins

El repo es también un marketplace de Claude Code con dos plugins. `episteme` que trae las skills (en [`plugin/skills/`](../plugin/skills/)) y el agente `episteme:extractor` (en [`plugin/agents/`](../plugin/agents/extractor.md)), que pone al día el estado de la sesión tras `/compact` o `/clear` cuando un hook lo pide, y un hook `SessionStart` (en [`plugin/hooks/`](../plugin/hooks/hooks.json)) que despierta al modelo para que lo lance sin esperar al siguiente mensaje, otro `SessionStart` que da al modelo el estado del trabajo en git y GitHub (ver [Estado del trabajo](hooks.md#estado-del-trabajo)), y un hook `PreToolUse` que aprueba el comando del script del extractor sin regla de permiso (ver [Estado de la sesión](sesion.md)). El servidor no va en el plugin: se sigue registrando en el `.mcp.json` de cada proyecto, fijado a un tag. `episteme-docs` (en [`plugin-docs/`](../plugin-docs/)) trae solo la skill `/episteme-docs:docs` y es opcional: sirve si el vault tiene suites de documentación (zonas `mode = "docs"`); depende de `episteme`, que se instala con él.

```bash
claude plugin marketplace add Bajmein/episteme
claude plugin install episteme@episteme
claude plugin install episteme-docs@episteme   # opcional
```

Los mismos comandos sirven en PowerShell. Después, reinicia Claude Code.

- **Por máquina y por cuenta.** Los plugins viven en el directorio de configuración de Claude Code. Si usas varias cuentas (`CLAUDE_CONFIG_DIR` o lanzadores que lo cambian), repite la instalación con cada una.
- **Sin credenciales.** El repo es público, así que el marketplace se clona sin iniciar sesión. El atajo `Bajmein/episteme` puede clonar por SSH: si no tienes clave SSH, usa `CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1` o la URL completa (`claude plugin marketplace add https://github.com/Bajmein/episteme`). En Windows hace falta Git for Windows en el `PATH`.
- **Actualizar.** Lo hace [`episteme-update.py`](#actualizar-episteme) (o a mano: `claude plugin update episteme@episteme` y reinicia Claude Code, o `/reload-plugins`). Llegan cambios cuando sube la versión del plugin, que es la del release. La actualización automática viene apagada en los marketplaces de terceros; se enciende en `/plugin` → Marketplaces.
- **Quitar.** `claude plugin uninstall episteme@episteme`.
- **Quien tenía la skill enlazada** (versiones anteriores, en `~/.claude/skills/episteme-setup`): borra el enlace; si no, quedan las dos, `/episteme-setup` y `/episteme:setup`.

| Skill | Quién la usa | Qué hace |
|---|---|---|
| [`/episteme:setup`](../plugin/skills/setup/SKILL.md) | La persona | Conecta un proyecto: registro, hooks, permisos y `CLAUDE.md`; comprueba la configuración, migra desde OMEGA y explica cómo actualizar |
| [`/episteme:sesion`](../plugin/skills/sesion/SKILL.md) | La persona y el agente | Guarda el estado de la sesión en `sesiones/<proyecto>/` con la plantilla (`guardar`), lo recupera (`retomar`) o muestra la plantilla de un tipo (`plantilla`). Reemplaza a `/episteme:pausa` (ver [Estado de la sesión](sesion.md)) |
| [`/episteme:mantencion`](../plugin/skills/mantencion/SKILL.md) | Claude, cuando la bienvenida avisa de mantención pendiente o se le pide ordenar las memorias; o la persona | Recorre lo que informa `review`, propone grupo por grupo qué unificar, reemplazar o archivar, y aplica solo lo aprobado |
| [`/episteme:reminder <texto>`](../plugin/skills/reminder/SKILL.md) | La persona | Guarda un recordatorio de prioridad 5 del proyecto: `reminder` con `due` si el texto trae fecha; sin fecha, `reminder` sin `due`, que sale una vez en la próxima sesión del proyecto |
| [`/episteme:scaffold`](../plugin/skills/scaffold/SKILL.md) | La persona; o Claude, cuando el hook `doc-review` avisa | Crea o audita `README.md`, `CLAUDE.md`, `.github/` (con `CHANGELOG.md`), `.claude/rules/docs.md` y `.gitignore` desde plantillas, y ofrece módulos locales de desarrollo. No hace commits |
| [`/episteme-docs:docs [suite]`](../plugin-docs/skills/docs/SKILL.md) | La persona, o Claude cuando se le pide poner al día la documentación | Revisa las suites de documentación de `docs/` del vault contra su fuente y escribe lo que cambió con `docs(action="write")` (ver [Suites de documentación](documentacion.md)) |
| [`/episteme:agy [tarea]`](../plugin/skills/agy/SKILL.md) | La persona, o Claude cuando se le pide «pásale esto a agy» | Activa agy con episteme en el proyecto o le delega una tarea en modo headless (ver «agy (opcional)») |
| [`/episteme:copilot`](../plugin/skills/copilot/SKILL.md) | La persona | Activa Copilot CLI con episteme en el proyecto: MCP, hooks y regla (ver «Copilot CLI (opcional)») |
| [`/episteme:convenciones`](../plugin/skills/convenciones/SKILL.md) | Claude, al hacer un commit o abrir un PR o un issue; o la persona | Formato de commits (Conventional Commits), del cuerpo de un PR y de los issues de error y propuesta. El `CONTRIBUTING.md` o el `CLAUDE.md` del proyecto mandan sobre ella |

El plugin sigue a la versión del release y el servidor a la versión fijada en cada proyecto: [`episteme-update.py`](#actualizar-episteme) pone al día los dos, en orden. Al pasar de una versión anterior a 0.20.0, vuelve a correr `/episteme:setup` en cada proyecto: los hooks llaman ahora a `context` con `mode`, y la skill quita del `allow` los tools que ya no existen (`surface`, `constraints`, `links` y `docs_status`). Al pasar de una versión anterior a 0.24.0, vuelve a correrlo para añadir el hook `Stop`: el recall del mensaje siguiente usa lo que nombró el agente en su respuesta.

Al abrir una sesión, el plugin avisa en verde si hay una versión nueva (`episteme vA.B.C disponible (tienes vX.Y.Z): …`); agy y Copilot CLI avisan igual con su copia del hook. La pista es el comando del script con la ruta real del plugin (en las copias de agy y Copilot CLI, que no traen el script, `mira «Actualizar episteme» en /episteme:setup`). Si actualizas de otra forma (por ejemplo, con una tarea de mise), pon el comando en la variable de entorno `EPISTEME_UPDATE_HINT` y el aviso lo mostrará en su lugar. Detalle en [Aviso de versión nueva](hooks.md#aviso-de-versión-nueva).

### Actualizar episteme

```sh
uv run --no-config --script <plugin>/hooks/episteme-update.py --root <carpeta de tus proyectos> [--root …] [--check]
```

Necesita red y no es un hook: lo corres tú. Con `--check` solo dice qué haría (no corre el paso de los plugins de Claude). Orden:

1. **Servidor.** La última versión sale de PyPI; si difiere, reinstala la tool de uv `episteme-memory` con `uv tool install episteme-memory==X.Y.Z` (antes quita la tool vieja `episteme`, de git, si está). Sin esa tool (registro `uvx`) no instala nada: solo informa. En POSIX, con servidores corriendo, o si no puede comprobarlo (sin `pgrep`, o `pgrep` falla), no la toca y dice qué cerrar. En Windows no lo comprueba: cierra tus sesiones antes.
2. **Registros `uvx`.** Los `.mcp.json` bajo cada `--root` con `episteme-memory==X.Y.Z` en otra versión solo se nombran: se cambian a mano.
3. **Plugins de Claude Code** de la cuenta actual, si hay `claude`: `claude plugin marketplace update` y `claude plugin update` de `episteme` y `episteme-docs`. Reinicia Claude Code después.
4. **Proyectos.** `episteme-sync.py --global` en cada `--root` (ver [Puesta al día de los proyectos](hooks.md#puesta-al-día-de-los-proyectos)).
5. **Coherencia.** Una línea final compara las versiones.

En agy y Copilot CLI, corre el script desde la instalación del plugin de Claude Code o con la ruta del checkout. Detalle en [Actualizar episteme](hooks.md#actualizar-episteme).

La config de cada proyecto (los hooks y permisos de `/episteme:setup`, y las copias de `/episteme:agy` y `/episteme:copilot`) se pone al día sola al abrir Claude Code en él. Para todos a la vez, con el plugin de agy y el de Copilot: `uv run --no-config --script <plugin>/hooks/episteme-sync.py --root <carpeta> --global`. Detalle en [Puesta al día de los proyectos](hooks.md#puesta-al-día-de-los-proyectos).

Para desarrollar las skills desde un clone, `claude --plugin-dir plugin` en la raíz carga los archivos en su sitio para esa sesión (los cambios valen con `/reload-plugins`). También se puede instalar desde el clone (`claude plugin marketplace add ./` y el `install`), pero Claude Code copia el plugin a su caché: los cambios llegan solo al subir `version` y hacer `claude plugin update episteme@episteme`.

### `/episteme:setup`

Se invoca a mano (`/episteme:setup`), desde la raíz del proyecto que se quiere conectar; Claude no la carga solo.

Además de registrar el servidor, la skill fusiona en el proyecto la clave `autoMemoryEnabled: false` (con permiso de la persona): la memoria automática de Claude Code (`MEMORY.md`) compite con episteme. También hace una comprobación de solo lectura de la configuración: compara `.claude/settings.local.json`, `.claude/settings.json` y el `settings.json` de usuario con el de la skill, y lista hooks que faltan, repetidos o con `matcher`/`input` distintos, permisos que faltan y `autoMemoryEnabled`. Muestra el diff y solo fusiona si la persona lo aprueba.

### `/episteme:scaffold`

Deja definida la base de un proyecto. La invoca la persona (`/episteme:scaffold`) o Claude, cuando el hook `doc-review` le pide revisar un documento. Nunca hace commits y nunca escribe en el vault.

- **Modo.** Sin argumentos crea lo que falta desde las plantillas y audita lo que existe: lista los hallazgos con su evidencia (`ruta:línea`), propone el diff y aplica solo lo aprobado. Un archivo existente se completa; nunca se reemplaza entero. Con `auditar` es de solo lectura.
- **Partes.** `readme`, `claude`, `changelog`, `github` (`CONTRIBUTING.md` y `ESTILO.md`), `reglas` (`.claude/rules/docs.md`), `gitignore` y `modulos`. Se puede acotar a una o varias: `/episteme:scaffold auditar readme`.
- **Convenciones por defecto.** Docs en español; código y commits en inglés, con Conventional Commits; Keep a Changelog; PR con squash. Si el repo sigue otra convención, la auditoría lo informa y pregunta.
- **Stack.** Detecta Python con uv, Node, PHP, WordPress y las tareas de mise, y rellena los comandos (instalar, lint, tests) y los bloques de `.gitignore`. Lo que no detecta lo pregunta: nunca inventa un comando.
- **Módulos.** Se ofrecen solo si se cumplen sus precondiciones:

  | Módulo | Qué instala | Precondición |
  |---|---|---|
  | `reglas-python` | Reglas de estilo, pruebas y seguridad en `.claude/rules/python-*.md` | `pyproject.toml` |
  | `serena-python` | Regla y hook para usar Serena con ty, `.serena/` y sus permisos y hooks | `uv.lock`, `ty` en el grupo `dev`, `serena` y `serena-hooks` en el `PATH` |
  | `session-brief` | Hook de `SessionStart` con el mapa de módulos Python y el índice de reglas (el estado de git y GitHub lo da el hook `work-state.py` del plugin) | Ninguna |
  | `doc-review` | Hook de `SessionStart` que avisa cuando `README.md` o `CLAUDE.md` llevan tiempo y actividad sin revisar | `README.md` o `CLAUDE.md` |
  | `claude-local` | `CLAUDE.local.md` con el índice de la config local | Se crea con cualquier otro módulo |

- **Qué queda local.** La base se versiona. Los módulos son locales por defecto: sus rutas van a `.git/info/exclude`, sus hooks a `.claude/settings.local.json` y se indexan en `CLAUDE.local.md`. La skill pregunta si versionarlos.
- **Registro.** Al terminar guarda en episteme una memoria `decision` del proyecto («Convenciones del proyecto: scaffold de episteme»).

#### Revisión periódica (`doc-review`)

`README.md` y `CLAUDE.md` llevan en la línea 1 una marca de última revisión completa, `<!-- doc-review: 2026-11-16 03ec174 -->` (fecha y sha de `HEAD`), que GitHub no muestra. Solo la escribe una revisión completa; un retoque no la mueve. Sin marca, o con un sha que ya no existe, se usa la fecha del último commit que tocó el archivo.

Al empezar la sesión, el hook suma puntos por cada commit desde la marca que no toque solo `*.md`:

| Documento | `feat` | `fix` | `refactor` / `perf` | `ci` / `build` / `chore` | Archivo nuevo, borrado o renombrado | Tag nuevo |
|---|---|---|---|---|---|---|
| `README.md` | 3 | 1 | 0 | 0 | 0 | 10 |
| `CLAUDE.md` | 2 | 1 | 2 | 2 | 2 por archivo | 10 |

Un tipo que no está en la tabla suma 1. El documento está vencido con 7 días y 15 puntos, con 30 días y 1 punto, o con un tag nuevo; con 0 puntos, nunca. Avisa una vez por sesión (no en `compact` ni en `clear`): la persona ve una línea y Claude, al cerrar la tarea en curso, revisa el documento con `/episteme:scaffold auditar <parte>`, corrige lo que contradice al repo, actualiza la marca y dice qué cambió, sin commit. Con `MODE = "propose"` en el hook, propone el diff y espera la aprobación. Para posponerlo: `uv run --no-project python -I .claude/hooks/doc-review.py snooze README.md 7`. El estado se guarda en `.git/doc-review.json` (`git rev-parse --git-path`), fuera del repo versionado.

### agy (opcional)

El mismo plugin sirve a agy (Google Antigravity CLI): agy lee `plugin/.antigravity-plugin/plugin.json`, las skills de `plugin/skills/` y la regla `plugin/rules/AGENTS.md` (siempre activa, sin frontmatter), que le da lo esencial de las instrucciones del servidor, porque en agy no llegan al modelo. El plugin de agy es global; la regla se ignora en los workspaces sin episteme. La skill de documentación está en el plugin `episteme-docs`, que no tiene manifiesto de agy. Aun así, `agy plugin install` lo convierte desde el de Claude Code y deja la skill `docs` instalada (agy 1.5.16), y `agy plugin validate plugin-docs` da 1 error esperado por ese manifiesto. Al instalar desde la raíz del repo (`agy plugin install <repo>`), agy toma el marketplace e instala los dos plugins. `setup`, `scaffold`, `agy` y `copilot` cargan en agy, pero no hacen nada útil ahí. `agy plugin validate` informa 1 error esperado: agy salta el agente `extractor` (`model: sonnet` no es un tier de agy), y el resto carga. También informa 1 aviso esperado, `hooks/hooks.json: never loaded`: esos son los hooks de Claude Code y agy solo lee `hooks.json` en la raíz del plugin.

`/episteme:agy`, sin argumentos y desde Claude Code, activa agy en el proyecto ya conectado con `/episteme:setup`:

1. Comprueba `agy --version` y lee `command` y `args` de `episteme` en el `.mcp.json` de la raíz (respaldo: `claude mcp get episteme`, si el proyecto sigue en scope local).
2. Si falta, propone instalar el plugin en agy (`agy plugin install <ruta del plugin | URL del repo>`).
3. Escribe o fusiona `<proyecto>/.agents/mcp_config.json` con los mismos `command` y `args` del registro de Claude Code (con `--directory` como ruta absoluta del clone, escrita literal: agy no expande variables en esa config, y el hook rechaza `uv run episteme` sin `--directory`) y `eager: true` para `context`, `search`, `read`, `remember`, `revise` y `messages` (`agy mcp add` solo escribe en global; `messages` solo existe con `[messages] enabled = true`).
4. Copia `plugin/hooks/episteme-hook.py` y `plugin/hooks/episteme-messages.py` a `<proyecto>/.agents/hooks/` y escribe o fusiona `<proyecto>/.agents/hooks.json` con la entrada `episteme` de `plugin/skills/agy/hooks.json` (`SessionStart`, `PreInvocation` y `Stop`, `uv run --no-config --quiet --script hooks/episteme-hook.py --client agy --event <evento>`; `Stop` con `timeout` de 900 s). Si `~/.gemini/config/hooks.json` trae un hook `episteme`, propone quitarlo: duplicaría la bienvenida.
5. Si `~/.gemini/config/mcp_config.json` trae una entrada global `episteme`, explica que agy usa esa y no la del proyecto, y propone quitarla: sin eso la activación no queda hecha.
6. Pregunta si añadir `.agents/` a `.git/info/exclude`.
7. Lo comprueba con una ejecución corta de `agy -p … --mode plan` que muestra los tools `eager` del proyecto (`agy mcp list` no muestra el MCP de proyecto), y `/hooks` en una sesión de agy muestra `episteme`.
8. Muestra las reglas `mcp(episteme/*)` para el `settings.json` global de agy, sin tocarlo: agy no aplica permisos de proyecto.

Todo lo que toca fuera del proyecto lo hace solo con la aprobación de la persona.

**Qué no hay en agy.** Los hooks de `.agents/hooks.json` dan la bienvenida (`SessionStart`) y el contexto de cada mensaje (`PreInvocation`, solo en la primera llamada al modelo). Con `[messages] enabled = true`, también los mensajes entre agentes: cada `PreInvocation` entrega un mensaje nuevo (el aviso al modelo y una línea `› Message from …` para la persona) y el `Stop` sigue el turno con `decision: "continue"` si hay uno nuevo o un urgente sin `done` (como mucho 2 recordatorios por urgente). Con `agy_wait_seconds` > 0, el `Stop` además espera ese tiempo a que llegue uno, para despertar a agy ocioso; mientras espera, agy retiene los prompts de la persona (también con alt+m). El defecto es 0 (ver [Configuración](configuracion.md)). No hay los modos `surface` y `constraints` de `context` (en agy, `PostToolUse` no inyecta nada), el extractor tras compactar ni la copia de planes: agy no tiene eventos de compactación ni de plan mode. Para lo demás, agy usa los tools cuando la regla o el prompt se lo piden. Las respuestas de más de ~10 KB llegan truncadas, así que la regla pide lecturas acotadas.

**Delegar.** `/episteme:agy <tarea>` (o «pásale esto a agy») corre en segundo plano `agy -p '<prompt>' --output-format json --mode plan --print-timeout 15m --settings '{"permissions":{"allow":["mcp(episteme/*)"]}}'`; `--mode accept-edits` solo si se piden cambios, y nunca `--dangerously-skip-permissions`. agy no guarda memorias: termina con «Resultado», «Memorias propuestas» y «Tools de episteme usados», y Claude guarda con `remember` lo que valga, anotando «propuesto por agy». Un permiso denegado no da error: sale 0 con `status: SUCCESS` y agy lo avisa en `stderr`. Para seguir la conversación, `--conversation <conversation_id>`.

### Copilot CLI (opcional)

GitHub Copilot CLI usa episteme con su propia config de proyecto, que solo carga si la carpeta es de confianza. `/episteme:copilot`, desde Claude Code y en un proyecto ya conectado con `/episteme:setup`:

1. Comprueba `copilot --version` y lee `command` y `args` de `episteme` en el `.mcp.json` de la raíz.
2. Escribe o fusiona `<proyecto>/.github/mcp.json` con `episteme` (`"type": "local"`, el mismo `command` y los mismos `args` del registro, `"tools": ["*"]`). Claude Code no lee ese archivo. Copilot lee `.mcp.json` **o** `.github/mcp.json` de la raíz, nunca los dos: si la raíz tiene un `.mcp.json` (p. ej. para otro MCP), Copilot ignora `.github/mcp.json`. Entonces:
   - si `.mcp.json` ya trae `episteme` (el registro de `/episteme:setup`), Copilot lo usa tal cual y no hace nada más;
   - si no lo trae y git no lo versiona, le añade `episteme` (`"type": "stdio"`, mismo `command` y `args`);
   - si está versionado, no lo toca (llevaría rutas de la máquina al repo) y avisa de que Copilot no verá `episteme`.
3. Copia `plugin/hooks/episteme-hook.py` y `plugin/hooks/episteme-messages.py` a `<proyecto>/.github/hooks/` y `plugin/skills/copilot/episteme.json` a `<proyecto>/.github/hooks/episteme.json`, con `sessionStart`, `userPromptSubmitted`, `postToolUse`, `agentStop` y `sessionEnd` (`uv run --no-config --quiet --script "$COPILOT_PROJECT_DIR/.github/hooks/episteme-hook.py" --client copilot --event <evento>`).
4. Escribe la regla `<proyecto>/.github/instructions/episteme.instructions.md` (`applyTo: "**"` y el cuerpo de `plugin/rules/AGENTS.md`).
5. Pregunta si añadir esos archivos a `.git/info/exclude`.
6. Lo comprueba con `copilot mcp list`; en una sesión de Copilot, `/env` lista el hook y el primer mensaje trae «episteme · welcome». El primer uso pide aprobar `episteme(*)`.
7. Opcional y con aprobación (es global): `copilot plugin marketplace add Bajmein/episteme` y `copilot plugin install episteme@episteme`, para tener las skills.

**Aviso esperado.** Copilot también lee `.claude/settings.local.json` y `.claude/settings.json` como «repository settings». Si tienen hooks de Claude Code de tipo `mcp_tool` (los de `/episteme:setup`), Copilot descarta ese archivo entero con `Invalid hook type`: no tiene `mcp_tool`. Los hooks de Claude Code siguen igual y Copilot usa los suyos de `.github/hooks/`.

**Mensajes entre agentes.** Con `[messages] enabled = true`, `userPromptSubmitted` y `postToolUse` entregan un mensaje nuevo con su cuerpo entero (la persona ve una línea `› Message from …`), y `agentStop` sigue el turno con `decision: "block"` si hay un urgente sin `done` (como mucho 2 recordatorios por urgente; nunca con `copilot -p`). Copilot también envía con el tool `messages`: el servidor lo reconoce por la variable `COPILOT_AGENT_SESSION_ID` con que Copilot lo lanza. Copilot no se despierta estando ocioso: un mensaje normal espera al próximo tool o mensaje de la persona. Detalle en [Mensajes en Copilot CLI](hooks.md#mensajes-en-copilot-cli).

**Qué no hay en Copilot CLI.** Los modos `surface` y `constraints` de `context`, el extractor, la copia de planes ni el estado al compactar: Copilot no tiene `postCompact` y su `sessionStart` no trae `clear`.

## Uso

Con el servidor conectado, Claude recibe las instrucciones de uso en el handshake de MCP: carga el contexto de la tarea con `context`, busca antes de decidir con `search` y guarda decisiones, lecciones y errores con `remember`. Los hooks hacen el resto: bienvenida al primer mensaje de cada sesión y otra vez tras compactar, recordatorios vencidos y memorias que vienen al caso según cada mensaje y lo que nombró Claude en su última respuesta (también de los proyectos hermanos de `[recall] groups`), `context(mode="constraints")` antes de editar un archivo, `context(mode="surface")` después de leerlo o editarlo (sin repetir lo que la sesión ya recibió), el estado de la sesión al compactar o con `/clear` y una copia de cada plan al salir de plan mode. Para que Claude guarde algo, basta con decirle «recuerda que…». El detalle de cada tool está en [Tools](tools.md).
