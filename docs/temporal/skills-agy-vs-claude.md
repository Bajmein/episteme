# Skills de agy y de Claude (2026-12-05)

## agy

**Usuario** (`~/.gemini/antigravity-cli/skills/`)
- `agy-config-layout`: estructura de `~/.gemini/` y `<workspace>/.agents/`
- `claude-multicuenta`: configuración multicuenta de Claude Code y claude-shared
- `commit`: commits atómicos tras revisar git
- `compact-focus`: redacta el `/compact <mensaje>` con el estado del trabajo
- `context7-mcp`: documentación oficial vía MCP Context7
- `episteme`: guía de uso de la memoria de episteme
- `reporte-diario`: reporte diario de TI de gpalm (HTML y PDF carta)
- `reporte-semanal`: reporte semanal de TI de gpalm a partir de los diarios

**Incluidas en agy** (`~/.gemini/antigravity-cli/builtin/skills/`)
- `agy-customizations`, `antigravity_guide`, `automation`, `conversations`, `generative_ui`
- `mcp-app-development`, `migrate-agent-settings`, `migrate-workflows`
- `native_swarm`, `native_swarm_coordination`, `swarm_monitor`, `swarm_narrator`, `swarm_pane`
- `permissioned-github`, `plugin`, `run-workflow`, `ui-plugin-navigation`

**Plugins** (`~/.gemini/config/plugins/`)
- episteme: `agy`, `convenciones`, `copilot`, `mantencion`, `reminder`, `scaffold`, `sesion`, `setup`
- episteme-docs: `docs`

## Claude

**Proyecto** (`.claude/skills/`): `pr-watch`, `publish`, `serena` (y `build`, como comando)

**Plugin episteme** (`plugin/skills/`): `agy`, `convenciones`, `copilot`, `mantencion`, `reminder`, `scaffold`, `sesion`, `setup`; docs en `episteme-docs:docs`

**Usuario** (`~/.config/claude-shared/skills/`): `boost`, `claude-multicuenta`, `commit`, `compact-focus`, `context7`, `exportar`, `goal`, `grill-me`, `grow`, `multi-acc-help`, `run-workflow`, `swarm`, `teamwork`, `todiagram`

**Incluidas en Claude Code o de otros plugins**: `diagram-design:*`, `dataviz`, `update-config`, `keybindings-help`, `code-review`, `simplify`, `ship-local`, `steward`, `fewer-permission-prompts`, `claude-approvals`, `loop`, `schedule`, `claude-api`, `workflow-authoring`, `run`, `plugin-authoring`, `init`, `security-review`

## Diferencias entre las skills de usuario

- **En las dos:** `claude-multicuenta`, `commit`, `compact-focus`, `context7` (en agy, `context7-mcp`), `run-workflow`, y el plugin de episteme con las mismas 8 skills
- **Solo en agy:** `agy-config-layout`, `episteme`, `reporte-diario`, `reporte-semanal`
- **Solo en Claude:** `boost`, `exportar`, `goal`, `grill-me`, `grow`, `multi-acc-help`, `swarm`, `teamwork`, `todiagram`, `pr-watch`, `publish`, `serena`
