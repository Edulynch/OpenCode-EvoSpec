# 🧩 EvoSpec en Codex

🌐 **[English](codex.md) · Español** · [EvoSpec](../README.ES.md) ·
[18 acciones](../README.ES.md#actions) · [Migración](migration.ES.md)

## ⚡ Conecta el proyecto

Los archivos de las skills individuales están en el [código fuente](standalone-cli.md#install-from-source)
de v0.27.2. Si ya usas MCP o Direct, sigue la [migración](migration.ES.md#switch).
En una carpeta nueva o existente, comprueba primero los archivos que se instalarán.

```sh
evospec init --agent codex --dry-run
evospec init --agent codex
evospec doctor
```

Busca `Codex actions readiness: READY`. Abre Codex en esa raíz.
Las skills de `.agents/skills/` requieren una llamada explícita. Abre un hilo nuevo.
El cliente debe proporcionar su propio identificador de hilo. Nunca lo definas a mano.
La instalación deja intacta la configuración de MCP y los hooks.

En v0.26.0, `INDEPENDENT_ADVISOR` permite terminar en el mismo hilo con un asesor por acción.
Para exigir otra sesión usá `evospec integrate --reviewer INDEPENDENT_SESSION`.
Para aplicarlo globalmente agregá `--global`. [Guía de revisión](standalone-cli.md#independent-review).

Los proyectos nuevos heredan `auto`. Con `$evospec-delegation` consulta el modo y los permisos.
Si aparece `AUTO_AVAILABLE`, el cliente activa la delegación antes de implementar. Un revisor
independiente puede aprobar la evidencia, aceptar la Feature y cerrarla. Si falta ese revisor,
la decisión queda pendiente. Para decidir en el chat, usa `evospec integrate --approval manual`
en la raíz o `evospec integrate --global --approval manual` para los proyectos que heredan
la preferencia. Para volver al modo global usa `evospec integrate --approval inherit`.
Si aparece `ADVISOR_UNAVAILABLE`, el agente informa el bloqueo técnico sin pedir aceptación manual.
Consulta [precedencia y migración](standalone-cli.md#delegation).

Pide a `$evospec-adopt` que adopte los archivos seleccionados antes de crear una Feature.
EvoSpec v0.25.0 aplica el [modo del proyecto](standalone-cli.md#chat-decisions).
Mantén el mismo hilo para revisar y publicar. En modo manual confirma el contenido exacto.

## 🎯 Prueba el recorrido

- 📋 `$evospec-list` · Revisa las funcionalidades antes de crear otra.
- 🎯 `$evospec-specify Exporta los gastos a CSV y conserva las tildes.`
- 🛠️ `$evospec-implement` · Solicita el trabajo acordado cuando el alcance esté claro.
- 🧪 `$evospec-test` · Comprueba el CSV sin modificar el producto ni registrar evidencia.
- 🔎 `$evospec-review 001` · Sustituye `001` por tu código y revisa los informes.

## 💬 Decide en el mismo hilo

Pide a `$evospec-review 001` que muestre los informes de los criterios que quieres aprobar.
Comprueba el proyecto, la revisión, cada informe y el total. Puedes pedir detalles o cambiar
la selección antes de responder. Por ejemplo, «Apruebo los dos informes que acabas de mostrar».
Comprueba cuántos quedan. Para aceptar y cerrar la funcionalidad activa, invoca `$evospec-complete`
y confirma esa nueva propuesta por separado. Verifica que aparezca `CLOSED`.

La [revisión por chat](standalone-cli.md#chat-review) confía en que Codex transmita tu decisión.
Un hilo nuevo requiere otra propuesta. Si cancelas o no respondes, la decisión queda pendiente.

## 🔄 Retoma el trabajo

Usa `$evospec-status` para ver un resumen. Pide solo la página de tareas o criterios que falte.
El hilo que inició la tarea debe informar el resultado. En otro hilo, comprueba la selección
con `$evospec-use` antes de continuar.
Una denegación de permisos exige detenerse. Concede solo el acceso necesario a la misma raíz.
Consulta la [matriz](migration.ES.md#matrix) antes de pedir una decisión protegida.
