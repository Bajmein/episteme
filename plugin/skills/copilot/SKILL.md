---
name: copilot
description: Activa GitHub Copilot CLI con episteme en el proyecto actual (MCP, hooks de bienvenida, contexto por mensaje y mensajes entre agentes, y regla). Úsala con /episteme:copilot, o cuando la persona pida que Copilot CLI use episteme.
---

# /episteme:copilot: Copilot CLI con episteme

Trabaja desde la raíz del proyecto (`<proyecto>`). No toques nada fuera del proyecto sin la aprobación de la persona.

En Copilot CLI hay hooks de bienvenida (`sessionStart`) y de contexto por mensaje (`userPromptSubmitted`). Con `[messages] enabled = true` en el vault, `userPromptSubmitted` y `postToolUse` entregan los mensajes de otros agentes con su cuerpo, y `agentStop` devuelve `decision: "block"` solo con un urgente sin `done` (como mucho 2 veces, nunca con `copilot -p`). No hay `surface`, `constraints`, extractor, copia de planes ni estado al compactar: Copilot no tiene hooks `mcp_tool`, ni `postCompact`, ni un `sessionStart` tras `/clear`.

## Activar

1. **Precondiciones.**
   - `copilot --version` responde. Si no, dilo y detente: no lo instales sin permiso.
   - El proyecto ya está conectado con `/episteme:setup`: `claude mcp get episteme` muestra el registro. Si no, pide correr `/episteme:setup` primero y detente. Anota su `command` y sus `args` tal cual, también `--directory` si lo lleva: Copilot lanza el servidor con esos `args`. No los inventes ni cambies el tag.
2. **MCP del proyecto.** Copilot lee `.mcp.json` **o** `.github/mcp.json` de la raíz, nunca los dos: si la raíz tiene `.mcp.json`, ignora `.github/mcp.json` (`copilot help mcp`). Copilot solo carga la config de workspace si la carpeta es de confianza.
   - Escribe siempre `<proyecto>/.github/mcp.json`. Si existe, léelo y fusiona: conserva los demás servidores y reemplaza solo `episteme`.

     ```json
     {
       "mcpServers": {
         "episteme": {
           "type": "local",
           "command": "<command del registro>",
           "args": ["<args del registro, en el mismo orden>"],
           "tools": ["*"]
         }
       }
     }
     ```

   - Si la raíz tiene `.mcp.json`:
     - Ya trae `episteme` (registro de Claude Code con `--scope project`): nada más, Copilot lo lee.
     - No trae `episteme` y git no lo versiona (`git ls-files --error-unmatch .mcp.json` falla): añade a sus `mcpServers` `"episteme": {"type": "stdio", "command": …, "args": […]}` con el mismo registro, y `"disabledMcpjsonServers": ["episteme"]` en `<proyecto>/.claude/settings.local.json` (fusiona, con un respaldo antes), para que Claude Code no pida aprobarlo y siga con su registro local.
     - No trae `episteme` y está versionado: no lo toques (llevaría rutas de la máquina al repo). Di a la persona que Copilot no verá `episteme` mientras siga así.
3. **Hook.**
   - Copia `${CLAUDE_SKILL_DIR}/../../hooks/episteme-hook.py` y `${CLAUDE_SKILL_DIR}/../../hooks/episteme-messages.py` (la mensajería, que el hook carga desde su misma carpeta) a `<proyecto>/.github/hooks/`. Al abrir Claude Code en el proyecto, el plugin pone al día las copias, `episteme.json`, la regla y la entrada de `.mcp.json` (`hooks/episteme-sync.py`); también sirve volver a correr esta skill.
   - Copia `${CLAUDE_SKILL_DIR}/episteme.json` a `<proyecto>/.github/hooks/episteme.json`, tal cual.

   El script lee `.github/mcp.json` (aunque Copilot use `.mcp.json`), lanza el servidor, llama a `context` y devuelve `additionalContext`. Ante cualquier fallo devuelve `{}` y no frena a Copilot. Los hooks de mensajes (`postToolUse`, `agentStop`) miran antes `.index/messages.db` en solo lectura y solo arrancan el servidor si hay algo que entregar.
4. **Regla.** Escribe `<proyecto>/.github/instructions/episteme.instructions.md` con este frontmatter, una línea en blanco y el cuerpo de `${CLAUDE_SKILL_DIR}/../../rules/AGENTS.md` tal cual:

   ```markdown
   ---
   applyTo: "**"
   ---
   ```

5. **Git.** Pregunta si añadir a `.git/info/exclude` `.github/mcp.json`, `.github/hooks/episteme*` y `.github/instructions/episteme.instructions.md` (la config es de la máquina, como `.mcp.json` en `setup`). Solo con un sí.
6. **Aviso esperado.** Si el proyecto tiene hooks de Claude Code con `"type": "mcp_tool"` (en `.claude/settings.local.json` o `.claude/settings.json`), Copilot lee ese archivo como «repository settings» y lo descarta entero con `Invalid hook type`: Copilot no tiene `mcp_tool`. Explícalo a la persona: los hooks de Claude Code siguen igual y Copilot usa los suyos de `.github/hooks/`. No lo intentes arreglar.
7. **Comprobación.**
   - `copilot mcp list` muestra `episteme` (workspace). Si no sale, revisa el paso 2: un `.mcp.json` en la raíz sin `episteme` lo tapa.
   - Pide a la persona abrir `copilot` en el proyecto: `/env` lista `episteme.json` y el primer mensaje trae «episteme · welcome».
   - El primer uso de un tool pide aprobar `episteme(*)`: que elija «siempre».
8. **Plugin (opcional, global).** Para tener las skills en Copilot: `copilot plugin marketplace add Bajmein/episteme` y `copilot plugin install episteme@episteme`. Solo con la aprobación de la persona. Si Copilot avisa por `hooks/hooks.json` (son los hooks de Claude Code), anótalo en el informe sin intentar arreglarlo.
9. **Informe.** Di qué escribiste y dónde, y qué propuestas quedaron sin aprobar.
