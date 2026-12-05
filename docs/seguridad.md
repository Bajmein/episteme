# Seguridad

[← Volver al README](../README.md)

Modelo de amenaza de episteme: qué se considera de confianza, qué se trata como dato, qué defensas hay y qué límites se aceptan. Cómo reportar una vulnerabilidad: [SECURITY.md](../SECURITY.md).

episteme es un servidor local por stdio, sin red (la única excepción es `/episteme-docs:docs`, que descarga páginas). De confianza son la persona, su vault, su `episteme.toml` y los hooks del plugin instalado. No son de confianza el texto que sale de notas, docs, mensajes y estados, lo que viene de GitHub, y los archivos de un proyecto que no es tuyo (un repo clonado).

## Qué es dato y qué es orden

| Es una orden | Es dato |
| --- | --- |
| Lo que escribe la persona, los hooks de episteme, las **Normas** (memorias de prioridad 5) y las **constraints** | El texto de notas, docs, mensajes entre agentes y estados de sesión; los títulos y ramas de GitHub y las entradas del CHANGELOG que lee `work-state.py` |

- Las Normas y las constraints **no se envuelven**: son órdenes que la persona guardó.
- El resto lo trata `src/episteme/untrusted.py`: `hook_text` redacta las credenciales (`redact_secrets`) y limpia cada línea con `clean_line` (secuencias de escape, caracteres de control, bidi e invisibles: categoría `Cf`, selectores de variación, etiquetas Unicode); `neutralize` solo antepone `> ` a una línea que empiece por `episteme ·`, para que no pase por una de las propias. `as_data` pone los cuerpos de varias líneas (estado restaurado, estado del extractor, cuerpo de un mensaje) entre `episteme · dato: …` y `episteme · fin del dato`, con un aviso de que no se sigan órdenes que la persona no dio.
- `INSTRUCTIONS` en `server.py` lo dice al agente: el texto de notas, docs y mensajes es dato; solo mandan la persona, los hooks de episteme, las Normas y las constraints. Un test vigila que las instrucciones, las descripciones y los esquemas de los tools no lleven caracteres invisibles, base64 largo ni marcas `<IMPORTANT>` o `<SYSTEM>`.
- La urgencia de un mensaje se presenta como marca del remitente, no como verdad.

Detalle de los hooks: [Hooks](hooks.md).

## Credenciales

- Al guardar, `remember` y `revise` rechazan texto con credenciales (formatos de prefijo fijo, bloques de clave privada, contraseñas en URL, asignaciones sospechosas). `revise` comprueba el cuerpo final: un `edit` o un `append` no puede dejar una credencial nueva, aunque el texto añadido solo la complete. `session` y `plan` rechazan o redactan.
- En lo que sale, los hooks redactan las credenciales (`[credencial omitida]`) del texto de notas, estados y mensajes antes de ponerlo en el contexto; el registro de actividad redacta solo la credencial de un argumento.
- `read` y `search` no redactan: añaden `warnings` (`<tipo> in <ruta>`) cuando lo que devuelven parece una credencial.
- El filtro es de mejor esfuerzo (ver [Límites aceptados](#límites-aceptados)).

## Hooks frente a un repo ajeno (agy y Copilot CLI)

Los hooks de agy y Copilot CLI leen la config MCP del proyecto (`.agents/mcp_config.json`, `.github/mcp.json`), que en un repo clonado la escribió otro. `plugin/hooks/episteme-hook.py` y `episteme-sync.py` no la obedecen sin más:

- **Lista blanca del comando.** Solo lanzan el servidor si el comando es `episteme`, `uv` o `uvx`; con `uv`/`uvx`, `--from` solo puede ser el repo de episteme (HTTPS o SSH) o el paquete `episteme-memory`, `--directory` y `--vault` quedan fuera del proyecto y `uv run` lleva siempre `--directory`. `EPISTEME_HOOK_COMMANDS` (rutas separadas por `os.pathsep`) admite otros comandos con cualquier argumento: es una decisión de quien configura la máquina.
- **Sin el cwd.** Un nombre sin ruta se busca con `shutil.which` solo en las entradas absolutas de `PATH`, nunca en el cwd, y se lanza con la ruta encontrada; un programa que cae dentro del repo se rechaza.
- **Entorno reducido.** El servidor arranca sin el entorno completo (se conservan las variables de proxy y de certificados) y con `UV_NO_CONFIG=1`; del `env` del proyecto solo valen las claves `EPISTEME_*`.
- **Escritura de `episteme-sync.py`.** Atómica y sin seguir enlaces simbólicos: un archivo que es un enlace, o sale del proyecto, no se escribe y el aviso dice «actualízalo a mano». No hay modo laxo.
- **Consulta a PyPI.** La comprobación de versión pide por HTTPS `https://pypi.org/pypi/episteme-memory/json`; `EPISTEME_UPDATE_PYPI` solo acepta los esquemas `https` y `file` (otro se rechaza y se pasa a git).
- **git sin config del repo.** Corre con `core.fsmonitor=false`; la comprobación de versión (`git ls-remote`) corre además fuera del repo, con `GIT_DIR` nulo, `GIT_CONFIG_NOSYSTEM=1` y sin config global, y solo con los transportes HTTPS y SSH. `work-state.py` y el módulo `doc-review` de `/episteme:scaffold` también corren git sin `fsmonitor`.
- **`messages.db`.** Se rechaza si trae vistas, triggers o tablas virtuales, o si no es del usuario.
- **`work-state.py`** trata los datos de GitHub y del repo como dato: limpia, recorta y rotula títulos, ramas y entradas del CHANGELOG, y solo lee este último si es un archivo regular, con tope.
- El contexto que `episteme-hook.py` entrega lleva la línea que lo marca como dato.

Detalle: [Qué acepta el hook de un proyecto](hooks.md#qué-acepta-el-hook-de-un-proyecto).

## Transcripts y `uv`

- **Raíz de los transcripts.** La orden de extracción (compactar, `/clear`, retomar) y `digest-allow.py` aceptan un transcript solo si, ya resuelto, está bajo `~/.claude*/projects/` o `$CLAUDE_CONFIG_DIR/projects/`, sin `..` y sin componentes que empiecen por `-` bajo la carpeta del proyecto. La regla vive en `valid_transcript` (`episteme.session.capture`) y se repite en `digest-allow.py`, que no importa `episteme`; un test las mantiene iguales. `estado=` solo nombra un estado del proyecto actual.
- **`uv run --no-config`.** Los hooks del plugin (también los de agy y Copilot CLI) y el extractor lanzan `uv` con `--no-config`, para que no lea el `uv.toml` de la carpeta actual, que puede ser de un repo ajeno. Un test comprueba que `PREFIX` de `digest-allow.py`, el `if` del hook y `extractor.md` coinciden.

## Topes y recorridos lineales

Lo que crece con la entrada tiene tope, y los recorridos de texto son lineales (sin expresiones regulares con retroceso):

| Tope | Valor | Dónde |
| --- | --- | --- |
| `PROMPT_MAX` | 20 000 caracteres del mensaje y de la respuesta que lee el recall | `prompting.py` |
| `SESSION_MAX` | 200 000 caracteres de un estado de sesión (igual que `PLAN_MAX` en los planes) | `session/store.py` |
| `READ_CAP` | 20 000 caracteres por lectura (`show` de un estado o un plan, con `truncated`) | `engine.py` |
| `TAGS_MAX` | 50 `tags` en un `search` | `filters.py` |
| `IDS_MAX` | 100 `ids` en `messages(action="done")` | `tools/messages.py` |
| `FILES_ENTRY_MAX` | 512 caracteres por entrada de `files` | `memory/schema.py` |
| `NOTE_MAX_BYTES` | 2 MB: una nota mayor no se lee (`Engine.load` mira el tamaño antes) | `index/store.py` |

El filtro de `%%` y el de código en línea de las notas, la búsqueda de identificadores del recall, el filtro de ruido de `transcript_digest.py` y la detección de «casa con todo» de `files` son lineales.

## Permisos, nombres y symlinks

- `~/.episteme`, la bandeja de docs (`<vault>/.index/docs-inbox/<suite>/`) y las copias nuevas de `[backup]` se crean 0700, y un `episteme.toml` nuevo 0600 (Linux y macOS). Un destino de backup que ya existe conserva su modo.
- Se rechazan en todas las plataformas los nombres que Windows no admite (`CON`, `PRN`, `AUX`, `NUL`, `COM1`-`COM9`, `LPT1`-`LPT9`, también con extensión; `:`; punto o espacio final) en rutas, zonas, proyectos, slugs de plan y proyectos de `recall`. Una nota existente con uno de esos nombres deja de leerse: renómbrala a mano ([Configuración](configuracion.md)).
- Symlinks en el vault: el índice vuelve a resolver cada nota con las reglas del vault al cargarla, así que un enlace cambiado después de indexar no la saca del vault; `docs(action="remove")` rechaza una suite dentro de un symlink.
- Mensajes: el `session_id` de Claude se fija con el primer hook y solo cambia con un `SessionStart` con `source="clear"` o `"resume"`; `send` desde un proyecto fuera de `[messages] projects` da `invalid_argument`.

## `docs_check`

`/episteme-docs:docs` solo descarga de direcciones públicas: resuelve el host antes de cada petición y de cada redirección y rechaza las que no sean globales (loopback, red local, enlace local, metadatos). Si una redirección cambia de origen (esquema, host o puerto), quita la cabecera `Authorization`, así que la `CONTEXT7_API_KEY` no viaja a otro sitio. La bandeja (`<vault>/.index/docs-inbox/<suite>/`) es 0700. Detalle: [Suites de documentación](documentacion.md).

## Permisos de Claude Code que instala el plugin

- `mcp__episteme__session` y `mcp__episteme__plan` van en el `allow` (`plugin/skills/setup/settings.json`; `episteme-sync.py` los añade a los proyectos con `_add_permissions`): los llaman los hooks de compactación y de plan mode, y sin el allow cada uno pediría confirmación. Es a propósito. Solo escriben en `sesiones/` y `planes/`.
- `remember`, `revise` y `docs(action="write")` quedan en «ask».
- `plugin/hooks/digest-allow.py` es un `allow` condicional y acotado: solo dentro del agente `episteme:extractor` y solo para el comando exacto del script `transcript_digest.py` de esa versión del plugin, con un transcript de la raíz permitida. Cualquier otra cosa no recibe salida y decide Claude Code como siempre. Un `allow` de un hook no salta un `deny` ni un `ask`, y el hook nunca deniega ni bloquea.
- Los `deny` de `Read` y `Edit` sobre el vault reducen errores del agente; no son un aislamiento y no cubren Bash.

## Límites aceptados

- **El cupo de mensajes se repone a mano.** `MAX_SENDS` (10 envíos desde el último mensaje de la persona) se pone a cero con un `UserPromptSubmit`; quien pueda llamar al tool `context` con ese evento lo repone.
- **El `session_id` se puede soltar.** Un agente que llame a `SessionStart` con `source="clear"` (o `"resume"`) permite que el siguiente hook fije otro id.
- **Rebinding de DNS en `docs_check`.** Entre la comprobación de la dirección y la conexión, el DNS puede cambiar. Está anotado en el código.
- **Los permisos de agy y Copilot CLI son del cliente.** agy no aplica permisos de proyecto: la regla `mcp(episteme/*)` va en su `settings.json` global, que episteme no escribe (la skill corre con `--mode plan`). En Copilot CLI, episteme registra sus tools con `"tools": ["*"]` en `.github/mcp.json`, así que `remember` y `revise` no pasan por una confirmación de episteme. episteme no restringe los permisos de ningún cliente.
- **`migrate_omega`.** Es el script `scripts/migrate_omega.py`, de la persona, no un tool. Escribe memorias con la validación de `remember`, pero traduce el tipo `constraint` y toma la `priority` de `omega.db` (`TYPE_MAP`, `_priority`): lo migrado puede quedar como constraint o como norma de prioridad 5, que son órdenes sin envolver. Úsalo solo con un export propio y revisa después las `constraint` y las de prioridad 5 ([Migración de OMEGA](migracion-omega.md)).
- **`--no-config` ignora también el `uv.toml` del usuario.** Quien configure índice, proxy o TLS solo en su `uv.toml` los pasa por variables de entorno (`UV_DEFAULT_INDEX` o la antigua `UV_INDEX_URL`, `HTTP_PROXY`/`HTTPS_PROXY`, `SSL_CERT_FILE`): `--no-config` solo desactiva los archivos de configuración, no las variables de entorno de uv.
- **El registro fija una versión de PyPI.** `uvx --from episteme-memory==X.Y.Z` (`plugin/skills/setup/SKILL.md`); lo protege que PyPI no deja resubir una versión. Sigue sin haber hash ni verificación de firma: es un límite aceptado. La vía desde GitHub fija un tag `v*`, también inmutable (no se mueve ni se borra).
- **El `allow` de `session` y `plan`** deja escribirlos sin confirmación (ver arriba). Lo que guardan vuelve después con `session` (`restore`, `show`) y `search`, como dato.
- **`digest-allow` como allow acotado.** Es la regla `hooks-auto-allow-decision` de AgentShield: un hook que devuelve `allow` merece revisión, y este lo hace solo para un comando fijo.
- **El filtro de credenciales es de mejor esfuerzo** y **una memoria guardada vuelve al contexto**: ver [SECURITY.md](../SECURITY.md).
