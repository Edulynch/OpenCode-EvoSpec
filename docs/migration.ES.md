# 🔁 Cambia de integración

🌐 **[English](migration.md) · Español** · [EvoSpec](../README.ES.md) ·
[Compatibilidad](#matrix) · [Cambio](#switch) · [Reversión](#rollback)

<a id="matrix"></a>

## 🧭 Compatibilidad

| Versión y modalidad | Entrada | Canal de decisión |
| --- | --- | --- |
| Código fuente · comandos de OpenCode | `/evospec.status` | Propuestas. Aplicarlas exige un canal de confianza. |
| Código fuente · skills de Codex | `$evospec-status` | Mismos límites que los comandos explícitos. |
| Código fuente · terminal | `evospec review 001` | Confirmaciones separadas para revisión y cierre. |

El código de esta rama retira el plugin, MCP, Direct, la confirmación privada y
`direct --ordinary`. El [paquete publicado][release] aún usa los adaptadores anteriores.
Carece de `init`, de las skills individuales y de la revisión en terminal. La adopción, las
decisiones de gobierno, la política, la interrupción definitiva y los veredictos selectivos
quedan pendientes. No uses el chat ni un permiso de ejecución para suplir la confirmación.

- 🔎 **Detección** · Las [pruebas aisladas](../tests/explicit_native_smoke.py) encontraron las
  17 acciones de cada cliente en Windows con OpenCode 2.6.7 y Codex CLI 0.180.0, solos y juntos.
- 🧪 **Ejecución por CLI** · Las [pruebas con sesiones simuladas](../tests/test_explicit_workflow.py)
  comprueban selección, evidencia, permisos y recuperación entre los tres clientes.
- 👤 **Validación humana** · Estas pruebas dejan sin verificar la ejecución con modelos reales,
  la aparición del diálogo de permisos y la aprobación personal.

### 🔐 Comprueba los lectores

Antes de registrar datos nuevos, actualiza todos los lectores, incluidos los del equipo, las
automatizaciones y los intérpretes vinculados. Comprueba el commit de origen. Una compilación
de desarrollo puede mostrar el mismo número de versión que la publicada.

| Registro | Revisión mínima del código o sucesora compatible |
| --- | --- |
| Veredictos agrupados en terminal | [5237752][review] |
| Evidencia `CLI_PYTHON_OBSERVED` | [522a7e6][evidence] |

v0.20.0 rechaza estos registros. Conserva un lector compatible con todo el historial.

<a id="switch"></a>

## 🔀 Cambio

1. 📋 Termina de informar la tarea en su sesión original. Resuelve cualquier publicación pendiente.
   Detén los escritores y guarda una copia completa de la carpeta, incluidos archivos ignorados,
   `.evospec/`, `specs/`, configuración y cambios locales. Anota la ruta y la versión exactas.
2. 🔌 Si existe una instalación anterior, usa su propio ejecutable para desconectarla.
   Consulta la [guía de esa versión][old]. Si hay conflictos, detente. La versión nueva bloquea
   los registros antiguos. Nunca borres manifiestos ni bloques de configuración a mano.
3. 🧰 Instala la [versión de código fuente](standalone-cli.md#install-from-source).
   En la raíz original, elige [OpenCode](opencode.ES.md) o [Codex](codex.ES.md).
   Retira las llamadas de automatización anteriores. Revisa alcance, permisos, sesión y revisión
   antes de adaptar cada operación a la [CLI](standalone-cli.md#ordinary-writes).
4. 🔍 Comprueba la misma funcionalidad, revisión y evidencia con `list` y `status`.

## 🩺 Actualización

Previsualiza los cambios. Aplica solo si reconoces todos los archivos administrados.

```sh
evospec integrate --refresh --dry-run
evospec integrate --refresh
evospec doctor
```

Conserva los cambios locales si hay conflictos. Compara cada archivo con el original antes
de restaurar contenido administrado. No fuerces la actualización de una copia del proyecto.

<a id="rollback"></a>

## ↩️ Reversión

Para desconectar una integración, elige solo su bloque. Revisa la simulación antes de continuar.

```sh
evospec integrate opencode --remove --dry-run
evospec integrate opencode --remove
```

```sh
evospec integrate codex --remove --dry-run
evospec integrate codex --remove
```

La desconexión conserva el historial y la configuración ajena. Vuelve a cargar el cliente.
Para volver a otra versión, comprueba primero que lea **todos** los registros. Si no puede,
mantén el lector compatible. Restaura una copia completa en la raíz original solo después de
conciliar el trabajo posterior. Nunca dividas ni reescribas recibos.

[old]: https://github.com/Edulynch/OpenCode-EvoSpec/blob/v0.20.0/docs/standalone-cli.md
[release]: https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.20.0
[review]: https://github.com/Edulynch/OpenCode-EvoSpec/commit/5237752b7698a4ce884c2a4f49ec7baaac42668a
[evidence]: https://github.com/Edulynch/OpenCode-EvoSpec/commit/522a7e6e0d346c0a907e3c754c07b13cb1fffce2
