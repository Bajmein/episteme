---
name: docs
description: Actualiza las suites de documentación de terceros en docs/ del vault de episteme (claude-code, mise, uv…) con el tool docs (status y write) y un script que descarga las páginas. Úsala cuando pidan revisar «docs vencidas», «actualiza la documentación», poner al día una suite, o con /episteme-docs:docs.
argument-hint: "[suite en lenguaje natural]"
---

# /episteme-docs:docs: poner al día las suites de documentación

Argumentos: $ARGUMENTS

Una **suite** es una zona del vault con `mode = "docs"` (`docs/mise`, `docs/uv`…): páginas de documentación de terceros copiadas tal cual. Solo `docs(action="write")` las cambia, y `docs(action="remove")` las quita enteras (la papelera está en `.index/trash/`). episteme no tiene HTTP: las descarga el script de esta skill, en la máquina de la persona, y deja cada cuerpo en la **bandeja** de la suite (`.index/docs-inbox/<suite>/<hash>.md`, dentro del vault), de donde `docs(action="write", body_ref=<hash>)` lo toma: ningún cuerpo de página pasa por tu contexto. Nunca se editan las suites a mano ni con Bash, Read, Edit o Write. La única excepción es el script, que escribe solo en la carpeta `inbox` que da `docs(action="status")`; nada más del vault se toca fuera de los tools.

Herramientas: los tools de episteme son diferidos. Cárgalos antes de empezar: `ToolSearch select:mcp__episteme__docs,mcp__episteme__read`. Si no aparecen, dilo y detente.

El script se corre siempre así (biblioteca estándar, sin dependencias):

```bash
uv run --no-config --no-project --python '>=3.14' python -I ${CLAUDE_SKILL_DIR}/scripts/docs_check.py <comando> …
```

Los archivos de trabajo van en el scratchpad de la sesión: `<scratchpad>/docs-<suite>/`.

## Fase A: revisión rápida (agente principal)

1. `docs(action="status")`. Resuelve `$ARGUMENTS` contra el nombre de cada suite (`docs/claude-code`, `claude-code`), su `title` y sus `aliases` (léelos con `read(notes=["<suite>/README.index.md", …])`, todas en una llamada, si hace falta): «claude code» → `docs/claude-code`. Si queda ambiguo, pregunta. Sin argumentos entran todas.
2. **Suite sin manifiesto válido** (`manifest_valid: false`): configúrala primero, con la persona.
   - `upstream`: la URL de la línea `Fetch the complete documentation index at: <url>` de sus notas (búscala con `search`).
   - `include`: el prefijo común de sus `source` (míralo en `docs(action="status", suite, pages=true)`).
   - `context7`: el ID que devuelva `docs_check.py context7 <id>` con fecha (prueba `/<org>/<repo>`); confírmalo con la persona. Si no hay, `null`.
   - Guárdalo con `docs(action="write", suite, path="README.index.md", fields={"suite": {"upstream": [...], "include": [...], "context7": ..., "synced": null}})`. `suite` se reemplaza entero: manda siempre las cuatro claves y, si el manifiesto ya las tenía (`docs(action="status")` las devuelve), también las opcionales `markdown` (plantilla de URL con `{path}` o `{page}` que sirve cada página en Markdown) y `manual`; si no, se pierden. Si el frontmatter del manifiesto no se puede leer, `fields` tiene que traer además `title`, `type: index`, `status`, `lang`, `created`, `updated` y `tags`.
3. `docs_check.py context7 <id>…` con los ID de las suites. Si `lastUpdateDate` (su fecha) es anterior a `synced`, la suite está **al día según Context7** y no se revisa más. Las demás, y las que tienen `context7: null` o `synced: null`, pasan a la fase B. Las suites con `manual: true` se mantienen a mano: no se revisan, no se corre el script ni se pone `synced`; solo se nombran en el resumen.

## Fase B: conteo (un subagente por suite, en paralelo)

Lanza todos los subagentes en **un solo mensaje**: `general-purpose`, `model: "sonnet"`, `effort: "medium"`. El brief de cada uno trae la suite, la ruta de trabajo y estas instrucciones:

1. Cargar `mcp__episteme__docs` con ToolSearch; si no aparecen, decirlo y parar.
2. `docs(action="status", suite="<suite>", pages=true)`: guardar `inbox` (la bandeja) y escribir `pages` tal cual en `<scratchpad>/docs-<suite>/pages.tsv`.
3. Correr `docs_check.py diff --pages <scratchpad>/docs-<suite>/pages.tsv --inbox <inbox> --upstream <upstream…> --include <include…>`, más `--markdown <markdown>` si la suite tiene plantilla (`markdown` no es `null`): entonces cada página se pide solo a la URL de la plantilla, y la `source` sigue siendo la pública.
4. Devolver solo los conteos (cambiadas, nuevas, desaparecidas, omitidas, errores) y el JSON del diff. No escribir nada todavía.

Muestra una tabla con suite, cambiadas, nuevas, desaparecidas, errores y «al día según Context7».

## Fase C: actualización (`SendMessage` al mismo subagente)

Si una suite tiene **más de 100 cambiadas**, pregunta antes de seguir con ella: puede ser un cambio de formato en la fuente.

El subagente conserva su contexto; mándale con `SendMessage` que escriba:

| Caso | Llamada |
| --- | --- |
| `changed` | `docs(action="write", suite, source=…, body_ref=<hash>)`. Solo cambia `summary` o `description` si cambió el sentido de la página (no leas el archivo de la bandeja; basta con saber que cambió) |
| `new` | `docs(action="write", suite, path=<suggested_path>, source=…, body_ref=<hash>, fields={"title": <el `title` de la entrada; si es `null`, deduce uno del `excerpt` o de `suggested_path`>, "type": <reference, guide, concept o how-to>, "status": "stable", "lang": "en", "tags": [<suite>, <suite>/<primera carpeta>], "summary": <una frase en español>, "up": "[[README.index]]"})` |
| `gone` | `docs(action="write", suite, source=…, fields={"status": "deprecated"})`. Nada se borra |
| Sin `errors` al final | `docs(action="write", suite, path="README.index.md", fields={"suite": {…las cuatro claves…, "synced": <hoy>}})` |

`type` y `summary` de una página `new` salen de su `title` y su `excerpt` (el primer párrafo de texto, en una línea y cortado a 300 caracteres; `null` si no hay): no leas el archivo de la bandeja, el vault no se lee con Read. Un error `HTML instead of Markdown` en `errors` (una página de la suite; también `JSON instead of Markdown` o `empty page`, si vuelve JSON o nada) significa que esa fuente solo sirve HTML y la suite necesita una fuente Markdown; no impide escribir las demás páginas, pero deja `synced` sin poner, como cualquier error del `diff`. Si la página es una nota curada sin fuente Markdown y sin equivalente, márcala con `docs(action="write", suite, source=…, fields={"status": "deprecated"})`: el `diff` no descarga las `deprecated` y deja de dar error. Las páginas nuevas del `llms.txt` que fallan (HTTP 4xx/5xx, HTML en vez de Markdown, más de 2 MB) van a `skipped` con su `reason`, sin archivo en la bandeja: no bloquean `synced` (solo lo bloquean los `errors`), se listan en el resumen y la próxima corrida las intenta de nuevo. `docs(action="write")` lee el cuerpo de la bandeja, comprueba que su hash es `body_ref`, no reescribe lo que no cambió y borra el archivo al terminar. No se escanea en busca de secretos (es texto público); los `fields` sí. Si `docs(action="write")` responde `not_found` para un `body_ref` (dos páginas con el mismo cuerpo comparten archivo, o la bandeja se vació), al final vuelve a correr `diff` de esa suite y escribe lo que quede. Con `errors`, `synced` no se toca: la próxima corrida vuelve a revisar la suite.

El subagente devuelve lo que escribió y lo que falló. Cierra con una tabla final por suite. El cuerpo del `README.index.md` (la lista de páginas) **no** se reescribe: las páginas nuevas se informan para enlazarlas a mano en Obsidian.

## Límites

- Una segunda corrida seguida tiene que dar 0 cambiadas; si no, la fuente cambia en cada descarga (fechas, contadores): dilo en vez de escribir otra vez.
- `docs(action="write")` responde `read_only_zone` fuera de una zona `docs` y `outside_vault` si `path` se sale de la suite. No lo rodees: el `episteme.toml` lo cambia la persona (salvo que `docs(action="remove")` quita la zona de una suite).

## Quitar una suite

Solo si la persona lo pide («quita la suite render»): `docs(action="remove", suite="<suite>")`. No hay forma de quitar una página suelta: las que desaparecen se marcan `deprecated`. No borra nada; mueve la carpeta a `<vault>/.index/trash/<suite con - por />-<fecha>/`, quita su zona de `episteme.toml`, borra su bandeja y la saca del índice. Responde `{"suite", "removed", "trash", "notes"}`: dile a la persona la ruta de `trash`.

Para recuperarla (lo hace la persona, a mano): mover esa carpeta de `.index/trash/` de vuelta a `docs/<suite>`, volver a declarar `[zones."docs/<suite>"]` con `mode = "docs"` en `episteme.toml` y reiniciar Claude Code.
