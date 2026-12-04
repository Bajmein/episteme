# Issue

Dos tipos. Título corto que diga el problema; cuerpo con las secciones del tipo, como encabezados `##`.

## Error (label `bug`)

Antes de escribir: no pegues credenciales, secretos ni datos privados. Si es una vulnerabilidad, no abras un issue público: repórtala en privado con «Report a vulnerability» de la pestaña Security del repo.

Obligatorios:

- **Qué pasó**
- **Qué se esperaba**
- **Cómo reproducirlo**: pasos mínimos.
- **Versión (tag)**: `vX.Y.Z`.
- **Sistema operativo**: Linux, macOS o Windows.

Opcional:

- **Cliente y versión**: el agente o la herramienta con que se usó.

## Propuesta (label `enhancement`)

Obligatorios:

- **Problema**: qué no se puede hacer hoy, o qué cuesta.
- **Propuesta**

Opcional:

- **Alternativas consideradas**

## Abrirlo

Escribe el cuerpo en un archivo temporal y abre el issue con:

```sh
gh issue create --title "search ignores tags with accents" --label bug --body-file <archivo>
```
