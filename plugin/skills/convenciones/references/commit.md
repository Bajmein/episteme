# Mensaje de commit

```text
tipo(alcance): resumen

Cuerpo opcional: qué cambia y por qué, no cómo.

Part of #N
```

- **Primera línea.** En inglés, en imperativo (`add`, `fix`, no `added`), sin punto final, de 72 caracteres o menos.
- **Tipos.** `feat`, `fix`, `perf`, `refactor`, `docs`, `test`, `ci`, `build`, `chore`.
- **Alcance.** Opcional. Usa los que ya usa el proyecto: míralos con `git log --format=%s -200`. Si ninguno encaja, uno corto y nuevo, o ninguno.
- **Cuerpo.** Opcional, en inglés, separado por una línea en blanco: qué cambia y por qué.
- **Referencias.** Al final: `Closes #N` si cierra el issue entero; si no, `Part of #N`.
