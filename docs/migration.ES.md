# 🔁 Cambia de integración

🌐 **[English](migration.md) · Español** · [EvoSpec](../README.ES.md) ·
[Compatibilidad](#matrix) · [Cambio](#switch) · [Reversión](#rollback)

<a id="matrix"></a>

## 🧭 Compatibilidad

| Versión y modalidad | Entrada | Canal de decisión |
| --- | --- | --- |
| v0.22.0 · OpenCode | `/evospec.review 001` | Aprueba la selección. Confirma el cierre en `/evospec.complete`. |
| v0.22.0 · Codex | `$evospec-review 001` | Aprueba la selección. Confirma el cierre en `$evospec-complete`. |
| v0.22.0 · terminal | `evospec review 001` | Confirmaciones separadas para revisión y cierre. |

**En desarrollo (#303).** Actualizá todos los lectores y ambas integraciones antes de usar la
[revisión con asesor](standalone-cli.md#independent-review). Los proyectos en auto heredan esa modalidad.
Para conservar el flujo anterior usá `evospec integrate --global --reviewer INDEPENDENT_SESSION`.
Los clientes anteriores no leen el índice de esquema 3 ni los recibos de asesor.
Cambiar de política conserva el historial.

**v0.24.0** Los proyectos nuevos heredan `auto`. Los existentes conservan los permisos vigentes.
Actualiza ambos clientes antes de [elegir el modo de aprobación](standalone-cli.md#delegation).

**v0.23.2** Actualiza las acciones del proyecto para ver propuestas de delegación más breves.
Los permisos vigentes se conservan.

**v0.23.1** corrige la revisión delegada de materiales cuando el título menciona participantes reales.
Desde v0.23.0 se conservan el historial y los permisos vigentes sin migración.

**v0.23.0** agrega la [delegación por chat o con firmas](standalone-cli.md#delegation).
Actualiza los dos clientes y todos los lectores antes de conceder el primer permiso.
Las versiones anteriores rechazan el historial nuevo incluso después de revocar el permiso.
Los lectores que solo admiten firmas tampoco pueden leer permisos concedidos por chat.
Para volver a las decisiones humanas, revoca el permiso en la versión actual y conserva el historial.

En v0.25.0, actualiza todos los lectores y ejecuta
`evospec integrate --refresh` antes de guardar decisiones de chat. Los lectores anteriores
pueden rechazar el nuevo historial. Para conservar la aprobación humana elige
`evospec integrate --approval manual` antes de actualizar. Esto también pausa la delegación.

La versión v0.21.0 retiró el plugin, MCP, Direct, la confirmación privada y
`direct --ordinary`. El [paquete v0.20.0][release] aún usa los adaptadores anteriores.
Carece de `init`, de las skills individuales y de la revisión en terminal. `NO_GO` queda fuera de la
[revisión en el chat](standalone-cli.md#chat-review).

En el chat confías en el agente para transmitir tu respuesta. Core comprueba la propuesta
exacta y registra al intermediario. No puede verificar quién respondió. Revisa la cantidad
seleccionada antes de aprobar. Si varias tareas comparten un criterio, indica qué informes
quieres aprobar. Cancelar el cierre conserva las aprobaciones. Tras una
interrupción, comprueba las decisiones registradas antes de repetir la consulta.
El permiso para ejecutar un comando nunca equivale a una aprobación.

- 🔎 **Detección en v0.22.0** · Las [pruebas aisladas](../tests/explicit_native_smoke.py) encontraron las
  17 acciones de cada cliente en Windows con OpenCode 2.6.7 y Codex CLI 0.180.0, solos y juntos.
- 🧪 **Ejecución por CLI** · Las [pruebas con sesiones simuladas](../tests/test_explicit_workflow.py)
  comprueban selección, evidencia, permisos y recuperación entre los tres clientes.
- 👤 **Validación humana** · Estas pruebas dejan sin verificar la ejecución con modelos reales,
  la aparición del diálogo de permisos y la aprobación personal.

La [prueba real con Build](release-readiness.md#live-chat) usó respuestas distintas para
aprobar y cerrar. Conserva la misma sesión de OpenCode.
[Pruebas con Kael global](release-readiness.md#global-validation).

<a id="cancel"></a>

### Cancelar una corrección sin iniciar

La versión v0.22.0 permite usar `$evospec-discontinue` o `/evospec.discontinue`
con la corrección activa y un motivo. Comprueba el proyecto, ID, ciclo, revisión y motivo
antes de confirmar. Core confía en que el agente transmita tu respuesta. La cancelación
es permanente y conserva el historial sin registrar entrega, aceptación ni cierre.
Solo se admite una corrección abierta sin mandato, intentos ni evidencias.
Actualiza todos los lectores y las acciones antes de usarla. v0.21.0 rechaza los nuevos
recibos con `CORRUPT_CONTINUITY`. Usa un lector compatible antes de intentar reparaciones
y consérvalo para cualquier reversión.

### 🔐 Comprueba los lectores

Antes de registrar datos nuevos, actualiza todos los lectores, incluidos los del equipo, las
automatizaciones y los intérpretes vinculados. Comprueba el commit de origen. Una compilación
de desarrollo puede mostrar el mismo número de versión que la publicada.

| Registro | Revisión mínima del código o sucesora compatible |
| --- | --- |
| Veredictos agrupados en terminal | [5237752][review] |
| Evidencia `CLI_PYTHON_OBSERVED` | [522a7e6][evidence] |
| Aprobación y cierre desde el chat | [a5dba89][relay] |
| Cancelación de correcciones | [b588aea][cancel-reader] |

La versión publicada v0.20.0 no puede leer el historial completo. Incluso [a7402f8][prior]
rechaza las aprobaciones agrupadas del chat. Conserva un lector compatible con todo el historial.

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

Si ya usas integraciones explícitas, actualiza el ejecutable y los archivos de acciones juntos.
Previsualiza los cambios. Aplica solo si reconoces todos los archivos y vuelve a cargar el cliente.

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
[prior]: https://github.com/Edulynch/OpenCode-EvoSpec/commit/a7402f860941e524c4bfae2a7bb3036e57ea6ee9
[cancel-reader]: https://github.com/Edulynch/OpenCode-EvoSpec/commit/b588aeaded35cd2767cbaacaed768982d397a4d2
[relay]: https://github.com/Edulynch/OpenCode-EvoSpec/commit/a5dba89c18773135c271ef2a81595714f078d485
