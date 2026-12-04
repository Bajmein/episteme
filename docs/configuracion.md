# Configuración

[← Volver al README](../README.md)

## Argumentos del servidor

| Argumento | Qué hace |
| --- | --- |
| `--vault <ruta absoluta>` | Opcional (o la variable `EPISTEME_VAULT`; manda el argumento). Por defecto, `~/.episteme`, que se crea si falta. Una ruta explícita que no es absoluta, no existe o no tiene `episteme.toml` impide arrancar: el servidor sale con código ≠ 0 sin crear nada |
| `--project <nombre>` | Opcional. Proyecto por defecto de `remember`, `context`, `session`, `plan` y `review` |

Variables:

- `EPISTEME_TODAY=AAAA-MM-DD` fija la fecha de hoy (por defecto, la fecha local). Existe para los tests.
- `EPISTEME_ACTIVITY=0` desactiva el registro de actividad (no se crea `activity.db`). Sin registro, `review` marca las memorias viejas solo por antigüedad: no sabe si se leyeron.

Cada llamada a un tool deja una fila en `<vault>/.index/activity.db`: tool, hook y sesión, proyecto, argumentos de orientación (consulta, ruta, modo; nunca el cuerpo de las notas ni los mensajes), rutas de las notas que devolvió (en `read`, solo las que abrió: ni las vecinas de `links` ni los enlaces del cuerpo), tamaño de la respuesta, milisegundos, si fue bien y el cliente MCP (`client`: el `clientInfo.name` del `initialize` o, si no lo hubo, del `_meta` de la petición). Cuando la llamada no trae `session`, la sesión sale del `_meta` `antigravity.google/root_conversation_id` (agy). Un `activity.db` del esquema 1 gana la columna `client` sin perder filas. Si un argumento parece una credencial, se guarda `[redacted: <tipo>]` en su lugar (filtro de mejor esfuerzo). Sirve para diagnosticar y como señal de uso. No se borra al reconstruir el índice, y se descartan las filas de más de 180 días.

```sh
sqlite3 <vault>/.index/activity.db "select at, tool, hook_event, ok, ms from calls order by id desc limit 20"
sqlite3 <vault>/.index/activity.db "select tool, count(*) from calls where at >= date('now') group by tool"
```

El índice vive en `<vault>/.index/index.db`: es una caché que se reconstruye sola. Junto a él, `.index/maintenance.db` guarda cuándo corrió cada tarea de mantención y qué cambió (no se reconstruye), y `.index/messages.db` los mensajes entre sesiones de agentes (solo con `[messages] enabled = true`; sesiones, mensajes, entregas y presupuesto anti-bucle; tampoco se reconstruye, y su esquema solo crece con migraciones aditivas porque varias versiones de episteme comparten `.index/`). En Linux y macOS, `.index/` se crea con permisos 0700 y sus bases con 0600 (en Windows no aplica). Añade `.index/` al `.gitignore` del vault. Dentro está también `.index/docs-inbox/<suite>/`, la bandeja donde `docs_check.py` deja las páginas descargadas hasta que `docs(action="write")` las toma con `body_ref`; no es caché del índice. `revise` toma un bloqueo en `.index/write.lock`, que tampoco es caché.

## `episteme.toml`

Marca la carpeta como vault y declara las zonas:

```toml
[zones."docs/claude-code"]
mode = "read-only"

[zones."memory"]
mode = "memory"        # escritura solo vía remember/revise, con validación del esquema

[zones."plans"]
mode = "read-write"    # revise puede editar; no hay tools para crear ni borrar

[zones."docs/mise"]
mode = "docs"          # suite de documentación: solo docs(action="write") escribe (ver documentacion.md)

[zones."sesiones"]
mode = "session"       # estado de la sesión: solo el tool session escribe; se añade si no se declara

[zones."planes"]
mode = "plan"          # copias de los planes: solo el tool plan escribe; se añade si no se declara

[session]                     # opcional; estos son los valores por defecto
extract = true                # orden de extracción tras /clear, compact sin gate y al retomar
compact_state = true          # el resumen de compactación escribe el estado de la sesión
archive_days = 7              # días sin guardar antes de archivar el estado
nudge_every = 0               # mensajes sin guardar antes del aviso (0: apagado)

[plans]                       # opcional; este es el valor por defecto
archive_days = 7              # días sin guardar antes de archivar la copia de un plan

[recall]                      # opcional; sin groups, el recall busca en el proyecto y en _shared
groups = [["empresa", "filial-norte", "filial-sur"]]   # proyectos hermanos: cada uno ve las memorias de los otros
ignore = ["revisa", "encargo"]   # palabras que el recall no usa (una palabra por entrada)
private = ["perfiles"]           # proyectos que no pueden entrar en ningún grupo (solo a mano)

[maintenance]            # opcional; estos son los valores por defecto
every_days = 1           # periodo mínimo entre ejecuciones de cada tarea
notify = true            # avisa de los pendientes de review
archive_expired = false  # archiva las memorias con valid_until pasado

[backup]                 # opcional; sin dir no hay backup
dir = '/ruta/absoluta/fuera/del/vault'   # entre comillas simples, también en Windows
keep = 14                # copias que se conservan (entra también .index/messages.db, si existe)

[messages]               # opcional; sin esta sección (o con enabled = false) no hay mensajería
enabled = false          # true activa la mensajería entre sesiones de agentes
projects = []            # proyectos que participan; vacío = todos
isolated = []            # prefijos de cliente aislados, p. ej. ["claude-work"]
expire_hours = 24        # una entrega sin leer vence a las N horas (entero >= 1)
agy_wait_seconds = 0     # segundos que el Stop de agy espera mensajes; 0 = no espera; máximo 840
```

- `[maintenance]`, `[backup]`, `[session]`, `[plans]` y `[recall]` rechazan claves desconocidas. `every_days`, `keep` y `archive_days` son enteros >= 1 y `nudge_every`, un entero >= 0; `notify`, `archive_expired`, `extract` y `compact_state`, booleanos (`block_manual_compact` ya no existe desde 0.19: bórrala si sigue ahí); `[backup]` exige un `dir` absoluto fuera del vault. `[recall] groups` es una lista de grupos de 2 proyectos o más (textos no vacíos, sin `_shared`, que siempre entra); si un proyecto está en varios grupos, ve la unión. `[recall] ignore` es una lista de palabras sueltas (las tildes y mayúsculas no importan; «wp-connector» son dos palabras y no vale). `[recall] private` es una lista de proyectos que no pueden entrar en ningún grupo (por ejemplo, uno con datos confidenciales): un grupo que nombra uno impide arrancar.
- `[messages]` rechaza claves desconocidas. `enabled` es un booleano; `projects` e `isolated`, listas de textos no vacíos; `expire_hours`, un entero >= 1; `agy_wait_seconds`, un entero entre 0 y 840 (el hook de agy caduca a los 900 s): con 0, el defecto, agy recibe los mensajes al empezar cada llamada al modelo (`PreInvocation`) y al terminar el turno; con un valor mayor, su `Stop` espera ese tiempo a que llegue uno y lo despierta estando ocioso. **Costo:** mientras el `Stop` espera, agy retiene los prompts que escribas (también con alt+m) hasta que la espera termina, así que cada prompt puede tardar hasta ese número de segundos. Sin `enabled = true` no hay mensajes. Un cliente de `isolated` (`claude-<cuenta>`, `agy` o `copilot`) solo habla con su mismo cliente, en los dos sentidos; `projects` limita los proyectos destino. La base `.index/messages.db` guarda sesiones, mensajes y entregas: los mensajes y sesiones de más de 90 días se borran al abrirla.
- Con `[recall] groups`, el recall por mensaje busca en el proyecto, en los otros proyectos de su grupo y en `_shared`, y mide en todo ese alcance qué palabras son poco frecuentes. De los otros proyectos entran como mucho 2 de las 5 memorias, con el proyecto en su línea (`- [decision p4 · filial-norte] …`). La bienvenida, `task` y `surface` no usan los grupos. El tool `recall` lista y cambia `groups` sin editar el archivo a mano: conserva el resto, rechaza los proyectos de `private` y nunca cambia esa lista, que solo edita la persona. El cambio vale en el acto en la sesión que lo hizo y en las otras abiertas desde la siguiente.
- Con `[recall] ignore`, el recall por mensaje no usa esas palabras, ni del mensaje ni de la respuesta anterior del agente. La lista la propone `uv run scripts/measure_prompt_recall.py --vault … --suggest` (ver [Desarrollo](desarrollo.md#medir-qué-trae-el-recall-por-mensaje)). Vale desde la sesión siguiente, porque `episteme.toml` se lee al arrancar.
- `mode` es `read-only`, `read-write`, `memory`, `docs`, `session` o `plan`. Un valor distinto o una zona repetida impiden arrancar.
- Una zona `docs` es una suite de documentación de terceros: solo la cambian `docs(action="write")` y `docs(action="remove")`, que la quita entera moviéndola a `.index/trash/` (lo usa la skill `/episteme-docs:docs`, del plugin `episteme-docs`); el tool `docs` existe solo si hay al menos una zona `docs`, y cambiar las zonas pide reiniciar el servidor; `revise` responde `read_only_zone`, `review` la trata como de solo lectura y el backup no la incluye, porque las páginas se pueden volver a bajar. Ver [Suites de documentación](documentacion.md).
- Una zona `session` guarda el estado de la sesión: solo la cambia el tool `session`; `revise` y `remember` responden `read_only_zone` y `review` la trata como de solo lectura. Si `episteme.toml` no declara ninguna, se añade `sesiones` con ese modo (declarar `sesiones` con otro modo impide arrancar). A diferencia de `docs`, entra en el backup. Ver [Estado de la sesión](sesion.md).
- Una zona `plan` guarda las copias de los planes de plan mode: solo la cambia el tool `plan`; `revise` y `remember` responden `read_only_zone` y `review` la trata como de solo lectura. Si `episteme.toml` no declara ninguna, se añade `planes` con ese modo (declarar `planes` con otro modo impide arrancar). Entra en el backup. No tiene que ver con una zona `read-write` llamada `plans`. Ver [Planes](planes.md).
- Una tabla `[checkpoint]` de versiones anteriores se ignora: el tool `checkpoint` ya no existe.
- Lo que no está en ninguna zona es de solo lectura. Si dos zonas se anidan, manda la más específica.
- Se ignoran `.obsidian/`, `.index/`, `.git/`, toda carpeta que empiece por `.` y los archivos que no son `.md`.
- Toda ruta se confina al vault: se rechazan `..`, las rutas absolutas y los symlinks que salen (`outside_vault`).
- **Nombres que Windows no admite.** En todas las plataformas, para que el vault sea el mismo en todas, se rechazan (`invalid_argument`) las rutas con un componente que sea un nombre de dispositivo (`CON`, `PRN`, `AUX`, `NUL`, `COM1`-`COM9`, `LPT1`-`LPT9`, en cualquier caja y con o sin extensión: `con.md`), que lleve `:` o que termine en punto o espacio. Lo mismo vale para los nombres de zona de `episteme.toml`, de proyecto (`project`, grupos de `[recall]`) y de slug de `plan`. Una nota que ya existía con uno de esos nombres deja de leerse con `read` y el índice la salta: renómbrala a mano, fuera de episteme (por ejemplo en Obsidian), y episteme la recoge en la siguiente reconstrucción del índice.
- `~/.episteme` y las carpetas que episteme crea (la bandeja `.index/docs-inbox/`, las copias de `[backup]`) se crean con permisos 0700 en Linux y macOS, y `episteme.toml` nuevo con 0600; lo que ya existe no se cambia.
- `docs(action="remove")` rechaza una suite que sea un symlink o esté dentro de uno, no solo la carpeta final.
- Cada entrada de `files` de una memoria admite hasta 512 caracteres.
