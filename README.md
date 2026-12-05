<div align="center">

![episteme: Agentic Memory & Knowledge Vault. Persistent Knowledge Engine for AI Workflows.](https://raw.githubusercontent.com/Bajmein/episteme/main/static/banner-episteme.jpg)

<a href="https://github.com/Bajmein/episteme/tags"><img alt="Versión" src="https://img.shields.io/badge/versi%C3%B3n-v0.42.0-8B5CF6?style=for-the-badge"></a>
<a href="https://www.python.org/"><img alt="Python" src="https://img.shields.io/badge/python-3.14+-3670A0?style=for-the-badge&logo=python&logoColor=ffdd54"></a>
<a href="https://github.com/Bajmein/episteme/blob/main/LICENSE"><img alt="Licencia MIT" src="https://img.shields.io/badge/licencia-MIT-yellow?style=for-the-badge"></a>
<a href="https://github.com/Bajmein/episteme/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/Bajmein/episteme/ci.yml?branch=main&style=for-the-badge&logo=githubactions&logoColor=white&label=CI"></a>
<a href="https://codecov.io/gh/Bajmein/episteme"><img alt="Cobertura" src="https://img.shields.io/codecov/c/github/Bajmein/episteme/main?style=for-the-badge&logo=codecov&logoColor=white&label=cobertura"></a>

# episteme

**Una sola memoria de proyecto, curada, para todos tus agentes.**

<b>Español</b> · <a href="https://github.com/Bajmein/episteme/blob/main/README.en.md">English</a>

</div>

---

## Qué es

Un agente de IA es como un colega brillante que cada mañana llega sin recordar nada de ayer. **episteme le da una memoria que dura**: una carpeta de notas en Markdown (el *vault*) con las decisiones, las lecciones y la documentación de tus proyectos. Claude Code, agy (Google Antigravity, con Gemini) y GitHub Copilot CLI comparten las mismas memorias.

| | Qué hace por ti |
| :-- | :-- |
| **Recuerda** | Decisiones, lecciones, errores y preferencias, por proyecto |
| **Encuentra** | Busca en todo el vault, sin importar mayúsculas ni tildes |
| **Avisa a tiempo** | Muestra las normas de un archivo antes de editarlo |
| **Retoma** | Recupera en qué ibas tras compactar o `/clear` |
| **Guarda tus planes** | Copia cada plan que apruebas |
| **Cuida el orden** | Detecta duplicados y vencidas; rechaza contraseñas |

**Tus notas son archivos Markdown tuyos y no salen de tu máquina** (se abren con [Obsidian](https://obsidian.md/) o cualquier editor). Solo usa la red al instalar y con `/episteme-docs:docs`, si la usas.

> [!NOTE]
> **Versión actual: v0.42.0.** Funciona en Linux, macOS y Windows. Las novedades, en el [CHANGELOG](https://github.com/Bajmein/episteme/blob/main/.github/CHANGELOG.md).

### Cómo funciona

<p align="center">
  <img src="https://raw.githubusercontent.com/Bajmein/episteme/main/static/diagrams/arquitectura.png" alt="Claude Code (el agente y sus hooks) y, si los activas, agy y Copilot CLI llaman al servidor episteme, que lee y escribe las notas Markdown del vault (memorias, documentación, sesiones y planes) y mantiene un índice de búsqueda; Obsidian puede abrir el mismo vault" width="880">
</p>

episteme es un programa pequeño que corre en tu máquina y es la única puerta al vault: valida lo que se guarda y lo indexa para buscar rápido. Los agentes lo usan con sus herramientas; en Claude Code, además, los *hooks* lo llaman solos en momentos fijos, y en agy y Copilot CLI al empezar y en cada mensaje.

| | Claude Code | agy | Copilot CLI | Otro cliente MCP |
| :-- | :-: | :-: | :-: | :-: |
| Herramientas (buscar, leer, guardar) | Sí | Sí | Sí | Sí |
| Automatismos (hooks) | Sí | Parcial: bienvenida y contexto por mensaje | Parcial: bienvenida y contexto por mensaje | No |

<details>
<summary><b>Glosario rápido</b></summary>

| Término | Qué significa |
| :-- | :-- |
| **Vault** | La carpeta con todas las notas: memorias, documentación, sesiones y planes |
| **Memoria** | Una nota corta con algo que vale la pena recordar |
| **Herramienta (tool)** | Una acción que Claude le pide a episteme: buscar, leer, guardar |
| **Hook** | Un automatismo del agente (Claude Code, agy o Copilot CLI) que llama a una herramienta sin que nadie lo pida |
| **MCP** | El protocolo con el que los agentes se conectan a programas como episteme |

</details>

## Instalación

**Necesitas** [uv](https://docs.astral.sh/uv/). uv consigue Python si falta. Git solo hace falta para instalar desde GitHub en vez de PyPI.

### Opción A · Con la skill (recomendada)

Una vez por máquina (y por cuenta de Claude Code), igual en Linux, macOS y Windows ([más detalles](https://github.com/Bajmein/episteme/blob/main/docs/instalacion.md#los-plugins)):

```bash
claude plugin marketplace add Bajmein/episteme
claude plugin install episteme@episteme
```

Después, en cada proyecto:

1. Reinicia Claude Code y ábrelo en la raíz del proyecto.
2. Escribe `/episteme:setup`.
3. Aprueba los cambios: registra el servidor, configura hooks y permisos, y añade la regla al `CLAUDE.md`.

> [!TIP]
> `claude mcp list` debe mostrar `episteme` conectado. La primera vez tarda, porque se descarga. Para actualizar, corre el script `episteme-update.py` del plugin (el aviso de versión nueva trae el comando) o cambia la versión `==X.Y.Z` en el `.mcp.json` del proyecto; con el comando instalado también sirve `uv tool upgrade episteme-memory`.

<details>
<summary><b>Opción B · A mano (sin la skill)</b></summary>

Primero instala el comando con `uv tool install episteme-memory` (el paquete de PyPI se llama `episteme-memory`; el comando es `episteme`). Después, un archivo `.mcp.json` en la raíz del proyecto registra el servidor, en Linux, macOS y Windows. Cambia `<proyecto>` por el nombre del tuyo. Otras vías (pipx, GitHub, pip) están en [docs/instalacion.md](https://github.com/Bajmein/episteme/blob/main/docs/instalacion.md).

```json
{
  "mcpServers": {
    "episteme": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "episteme-memory==0.42.0", "episteme", "--project", "<proyecto>"]
    }
  }
}
```

Sácalo de git con `.git/info/exclude` y apruébalo con `"enabledMcpjsonServers": ["episteme"]` en `.claude/settings.local.json`.

Faltan los hooks, los permisos y la regla del `CLAUDE.md`: están en la [guía de instalación](https://github.com/Bajmein/episteme/blob/main/docs/instalacion.md#después-de-registrar).

</details>

## Uso diario

No hay comandos que aprender: se usa conversando con Claude.

<p align="center">
  <img src="https://raw.githubusercontent.com/Bajmein/episteme/main/static/diagrams/ciclo-memoria.png" alt="Ciclo de una memoria en episteme, alrededor del vault: guardar con remember, encontrar con search y read, avisar a tiempo con context, corregir con revise y ordenar con /episteme:mantencion" width="720">
</p>

| Tú | episteme |
| :-- | :-- |
| Empiezas una sesión | Entrega las normas, los recordatorios y las memorias clave |
| Escribes un mensaje | Sugiere las memorias que vienen al caso, también de los proyectos hermanos que declares y de lo que nombró Claude en su última respuesta |
| Dices «recuerda que…» | Guarda una memoria, salvo que ya exista una casi igual |
| Preguntas «¿qué decidimos sobre…?» | Claude busca en el vault antes de responder |
| Claude va a editar un archivo | Le muestra las normas de ese archivo |
| Apruebas un plan | Guarda una copia y dice dónde quedó tras limpiar el contexto |
| Compactas o usas `/clear` | Recupera el estado del trabajo |

Para algunas tareas hay atajos:

| Atajo | Para qué |
| :-- | :-- |
| `/episteme:sesion` | Guardar en qué estás (`guardar`) y retomarlo (`retomar`) |
| `/episteme:mantencion` | Revisar contigo duplicados, contradicciones y vencidas |
| `/episteme:reminder <texto>` | Dejar un recordatorio para una fecha o, sin fecha, para la próxima sesión |
| `/episteme:scaffold` | Crear o revisar `README.md`, `CLAUDE.md`, `CHANGELOG.md`, `.github/`, las reglas y `.gitignore` |
| `/episteme:agy [tarea]` | Activar agy y pasarle tareas |
| `/episteme:copilot` | Activar Copilot CLI en el proyecto |
| `/episteme:convenciones` | Escribir commits, PR e issues con un formato común |
| `/episteme-docs:docs [suite]` | Poner al día la documentación de terceros, o quitar una suite entera (va a una papelera, no se borra; plugin aparte: `claude plugin install episteme-docs@episteme`) |

Las skills también cargan en agy. `/episteme:agy` y `/episteme:copilot` dejan en el proyecto hooks de bienvenida y contexto por mensaje, sin el resto de automatismos ([agy](https://github.com/Bajmein/episteme/blob/main/docs/instalacion.md#agy-opcional), [Copilot CLI](https://github.com/Bajmein/episteme/blob/main/docs/instalacion.md#copilot-cli-opcional)).

Al abrir una sesión, episteme avisa si hay una versión nueva, como lo hace Claude Code con las suyas ([Aviso de versión nueva](https://github.com/Bajmein/episteme/blob/main/docs/hooks.md#aviso-de-versión-nueva)), y pone al día la config del proyecto (hooks, permisos y las copias de agy y Copilot CLI) con la del plugin instalado ([Puesta al día de los proyectos](https://github.com/Bajmein/episteme/blob/main/docs/hooks.md#puesta-al-día-de-los-proyectos)).

Si activas `[messages]` en `episteme.toml`, los agentes de Claude Code pueden recibir mensajes de otros agentes aunque estén ociosos: un hook de espera los despierta cuando llega uno ([Mensajes entre agentes](https://github.com/Bajmein/episteme/blob/main/docs/hooks.md#mensajes-entre-agentes-messages)). agy los recibe al empezar cada llamada al modelo y al terminar el turno; esperarlos estando ocioso es opcional (`agy_wait_seconds`, ver [Mensajes en agy](https://github.com/Bajmein/episteme/blob/main/docs/hooks.md#mensajes-en-agy)). Copilot CLI los recibe con cada mensaje tuyo y tras cada herramienta, pero no estando ocioso ([Mensajes en Copilot CLI](https://github.com/Bajmein/episteme/blob/main/docs/hooks.md#mensajes-en-copilot-cli)). Desactivado, no hace nada.

Por dentro, Claude usa 10 herramientas: buscar, leer, guardar, corregir, revisar, agrupar proyectos para el recall y otras (con `[messages]` activo, una más: `messages`, para que agentes de distintas cuentas, agy y Copilot CLI se escriban entre sí). Cada memoria tiene un tipo (decisión, norma, lección…) y una prioridad del 1 al 5; las de 5 son las normas que Claude ve al empezar. Detalle en [Tools y memorias](https://github.com/Bajmein/episteme/blob/main/docs/tools.md#memorias).

<details>
<summary><b>Qué hacen los hooks en cada sesión</b></summary>

<p align="center">
  <img src="https://raw.githubusercontent.com/Bajmein/episteme/main/static/diagrams/hooks-sesion.png" alt="Secuencia del día a día: con cada mensaje, antes y después de usar un archivo y al aprobar un plan, un hook de Claude Code llama a una herramienta de episteme, que responde con la bienvenida, memorias o normas, o guarda una copia del plan en el vault" width="880">
</p>

Los hooks nunca bloquean a Claude ni deciden por él: solo le acercan contexto. Con `[messages]` activo hay dos excepciones, que hacen seguir al agente y nunca lo frenan: el `Stop` de agy devuelve `decision: "continue"` para que lea un mensaje nuevo o un urgente sin atender, y el `agentStop` de Copilot CLI devuelve `decision: "block"` para que atienda un urgente antes de parar. Configuración en [Hooks](https://github.com/Bajmein/episteme/blob/main/docs/hooks.md).

<p align="center">
  <img src="https://raw.githubusercontent.com/Bajmein/episteme/main/static/diagrams/compactar-clear.png" alt="Secuencia de cómo el estado del trabajo sobrevive a /compact y a /clear: al compactar, el resumen escribe el estado al día y episteme lo guarda; lo devuelve con la bienvenida al volver a empezar y, tras /clear, el agente extractor lo pone al día en segundo plano" width="880">
</p>

Al compactar, episteme guarda el estado del trabajo; en una sesión nueva lo retomas con `/episteme:sesion retomar`. Detalle en [Estado de la sesión](https://github.com/Bajmein/episteme/blob/main/docs/sesion.md).

</details>

## Límites

- **Busca por palabras, no por significado.** «marketing» no encuentra «mkt»: por eso cada memoria lleva `keywords` con sinónimos. Con bge-m3 y 147 consultas reales, solo 3 encontraron algo nuevo ([medición](https://github.com/Bajmein/episteme/blob/main/docs/desarrollo.md#medir-si-los-embeddings-aportan)).
- **Avisa, no obliga.** Las normas llegan a tiempo, pero Claude puede ignorarlas.
- **No se ordena solo.** Unificar y resolver contradicciones lo apruebas tú, con `/episteme:mantencion` ([Mantención](https://github.com/Bajmein/episteme/blob/main/docs/mantencion.md)).
- **El filtro de contraseñas no es perfecto.** Conoce los formatos habituales: no dictes secretos. Lo que se trata como dato y lo que se acepta como límite está en [Seguridad](https://github.com/Bajmein/episteme/blob/main/docs/seguridad.md).

## Documentación

| Documento | Contenido |
| :-- | :-- |
| [Instalación](https://github.com/Bajmein/episteme/blob/main/docs/instalacion.md) | A mano, el plugin, agy y Copilot CLI |
| [Configuración](https://github.com/Bajmein/episteme/blob/main/docs/configuracion.md) | Argumentos, variables y `episteme.toml` |
| [Tools y memorias](https://github.com/Bajmein/episteme/blob/main/docs/tools.md) | Las herramientas, las memorias y los errores |
| [Estado de la sesión](https://github.com/Bajmein/episteme/blob/main/docs/sesion.md) | Retomar el trabajo tras compactar o `/clear` |
| [Planes](https://github.com/Bajmein/episteme/blob/main/docs/planes.md) | La copia de cada plan |
| [Suites de documentación](https://github.com/Bajmein/episteme/blob/main/docs/documentacion.md) | Documentación de terceros en el vault |
| [Hooks](https://github.com/Bajmein/episteme/blob/main/docs/hooks.md) | Configuración y permisos |
| [Seguridad](https://github.com/Bajmein/episteme/blob/main/docs/seguridad.md) | Qué es dato y qué es orden, defensas y límites aceptados |
| [Mantención](https://github.com/Bajmein/episteme/blob/main/docs/mantencion.md) | Archivado, backup y revisión |
| [Migración de OMEGA](https://github.com/Bajmein/episteme/blob/main/docs/migracion-omega.md) | Traer las memorias de OMEGA |
| [Desarrollo](https://github.com/Bajmein/episteme/blob/main/docs/desarrollo.md) | Tests, lint, CI y release |
| [CHANGELOG](https://github.com/Bajmein/episteme/blob/main/.github/CHANGELOG.md) | Cambios de cada versión |

## Licencia

[MIT](https://github.com/Bajmein/episteme/blob/main/LICENSE), © 2026 Kenno ([benjamincriado.dev](https://benjamincriado.dev/episteme/)).
