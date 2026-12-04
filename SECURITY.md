# Política de seguridad

## Versiones con soporte

Solo el último tag publicado.

## Cómo reportar una vulnerabilidad

Usa «Report a vulnerability» en la pestaña Security del repositorio (reporte privado). No abras un issue público ni pegues notas del vault, memorias o credenciales.

La respuesta es de mejor esfuerzo: es un proyecto personal y no hay plazo garantizado.

## Modelo de amenaza

episteme es un servidor local que habla por stdio y no usa la red. El vault y su `episteme.toml` son de confianza: quien puede escribir en ellos ya controla el servidor. Lo que se considera una vulnerabilidad es lo que permite a una entrada no confiable (el contenido de una nota o de una memoria, o los argumentos de un tool) salirse de ese marco.

El modelo completo (qué es dato y qué es orden, las defensas de los hooks y los topes) está en [`docs/seguridad.md`](docs/seguridad.md).

## Riesgos aceptados

- **Una memoria guardada vuelve al contexto.** Lo que el agente guarda con `remember` o `revise` se entrega después en `context` y `search`. No se restringen `priority=5` ni `project="_shared"`: el uso normal depende de que el agente guarde normas y memorias compartidas. El freno es que esos dos tools, y `docs(action="write")`, quedan en «ask» en los permisos que instala `/episteme:setup`.
- **El estado de sesión y las copias de planes también vuelven.** `session` y `plan` van en el `allow` porque los llaman los hooks de compactación y de plan mode: lo que guardan sale después con `session` (`restore`, `show`) y `search`. Solo escriben en sus zonas (`sesiones/` y `planes/`), rechazan o redactan las credenciales y no salen en la bienvenida.
- **El filtro de credenciales es de mejor esfuerzo.** Evita guardar los formatos más comunes, no todos los de todos los proveedores.
- **Los `deny` de la skill no son un aislamiento.** Reducen errores del agente; no sustituyen a un sandbox. Los `deny` de `Read` y `Edit` sobre el vault no cubren Bash.
- **El `episteme.toml` de un vault es configuración de confianza**, incluida `backup.dir`. No abras con episteme un vault de origen desconocido.

## CI

Todo el CI corre en runners de GitHub (`ubuntu-latest` y `windows-latest`), nunca en un equipo propio. Todos los workflows tienen permisos de solo lectura (salvo `id-token: write` en los jobs `test`, para el OIDC de Codecov), y los de colaboradores externos exigen aprobación manual: no se aprueba la ejecución de un PR que toca `.github/` sin leerlo entero.
