# Pull request

**Título:** como la primera línea de un commit (`tipo(alcance): resumen`, en inglés, ≤72 caracteres).

**Cuerpo:**

```markdown
## Qué cambia

## Por qué

Closes #N

## Cómo se probó

## Lista

- [ ] Checks del proyecto (lint, tipos, tests) en verde
- [ ] `CHANGELOG.md` actualizado en «Sin publicar», si lo nota quien usa el proyecto
- [ ] Documentación al día
- [ ] Sin rutas ni datos personales
```

- «Por qué» lleva `Closes #N` si el PR cierra el issue entero; si no, `Part of #N`.
- Las casillas concretas de «Lista» (comandos, archivos que hay que tocar) salen del `.github/CONTRIBUTING.md` o el `CLAUDE.md` del proyecto si los hay; sin ellos, usa la lista genérica.
- Escribe el cuerpo en un archivo temporal y ábrelo con:

```sh
gh pr create --title "feat(search): add tag filter" --body-file <archivo>
```
