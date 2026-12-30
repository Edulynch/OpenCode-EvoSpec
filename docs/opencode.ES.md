# 🖥️ EvoSpec en OpenCode

🌐 **[English](opencode.md) · Español** · [EvoSpec](../README.ES.md) ·
[18 acciones](../README.ES.md#actions) · [Migración](migration.ES.md)

## ⚡ Conecta el proyecto

Los comandos Markdown están en el [código fuente](standalone-cli.md#install-from-source)
de v0.26.1. Si ya usas el plugin, sigue la [migración](migration.ES.md#switch).
En una carpeta nueva o existente, comprueba primero los archivos que se instalarán.

```sh
evospec init --agent opencode --dry-run
evospec init --agent opencode
evospec doctor
```

Busca `OpenCode actions readiness: READY`. Abre OpenCode en esa raíz.
Los comandos están en `.opencode/commands/`. No necesitas el plugin.
Si la primera lista parece vacía, vuelve a consultarla en el mismo servidor después del arranque.
Las skills compartidas de Codex tienen la invocación automática desactivada.

## 🎯 Prueba el recorrido

- 📋 `/evospec.list` · Revisa las funcionalidades antes de crear otra.
- 🎯 `/evospec.specify Exporta los gastos a CSV y conserva las tildes.`
- 🛠️ `/evospec.implement` · Solicita el trabajo acordado cuando el alcance esté claro.
- 🧪 `/evospec.test` · Comprueba el CSV sin modificar el producto ni registrar evidencia.
- 🔎 `/evospec.review 001` · Sustituye `001` por tu código y revisa los informes.

<a id="delegation"></a>

## Delega la revisión, la aceptación y el cierre

En v0.26.0, `INDEPENDENT_ADVISOR` permite terminar en el mismo hilo con un asesor por acción.
Para exigir otra sesión usá `evospec integrate --reviewer INDEPENDENT_SESSION`.
Para aplicarlo globalmente agregá `--global`. [Guía de revisión](standalone-cli.md#independent-review).

Los proyectos nuevos heredan `auto`. Con `/evospec.delegation` consulta el modo y los permisos.
Si aparece `AUTO_AVAILABLE`, el cliente activa la delegación antes de implementar. Un revisor
independiente puede aprobar la evidencia, aceptar la Feature y cerrarla. Si falta ese revisor,
la decisión queda pendiente. Para decidir en el chat, usa `evospec integrate --approval manual`
en la raíz o `evospec integrate --global --approval manual` para los proyectos que heredan
la preferencia. Para volver al modo global usa `evospec integrate --approval inherit`.
Si aparece `ADVISOR_UNAVAILABLE`, el agente informa el bloqueo técnico sin pedir aceptación manual.
Consulta [precedencia y migración](standalone-cli.md#delegation).

Si usas Kael en OpenCode, sustituye `001` por el código de tu funcionalidad y escribe en el chat:

> Kael, usa la delegación activa de `/evospec.delegation` para la Feature 001. Encarga a un
> revisor independiente que compruebe la evidencia. Si justifica la aprobación, aprueba los
> informes, acepta la funcionalidad y ciérrala. Muéstrame los recibos y el estado final.

Las tres decisiones delegadas se pueden completar sin pedirte otra confirmación.
Comprueba que haya un recibo `DELEGATED` por cada acción, cero informes pendientes y estado
`CLOSED`. Si el agente pide confirmación tras mostrar una propuesta, comprueba los permisos
activos y qué flujo eligió antes de continuar. La propuesta por sí sola deja la decisión
pendiente. Si el trabajo exige una decisión humana, decides tú.

Consulta la [prueba de Kael en la CLI](release-readiness.md#global-validation) y los
[límites de la delegación](standalone-cli.md#delegation).

## 💬 Decide en la conversación

Pide a `/evospec.review 001` que muestre todos los informes pendientes o elige algunos.
Revisa la evidencia y el total antes de aprobar. El agente indica cuántos quedan.
Cuando quieras cerrar la funcionalidad activa, invoca `/evospec.complete`. Confirma por separado
la aceptación y el cierre. Comprueba que aparezca `CLOSED`. Cancelar conserva las aprobaciones previas.

La [revisión por chat](standalone-cli.md#chat-review) confía en que OpenCode transmita tu decisión.
Un permiso de ejecución no aprueba informes. Si se pierde la sesión, detente y revisa de nuevo.

## 📥 Examina el trabajo existente

Usa `/evospec.adopt` con archivos autorizados para revisar su alcance y limitaciones.
Completa la adopción antes de crear la primera Feature. Mantén la sesión durante la
[publicación](standalone-cli.md#chat-decisions). En modo manual revisa el contenido y confirma
en el chat. En automático comprueba el recibo y el historial.

## 🔄 Retoma el trabajo

Usa `/evospec.status` para ver un resumen. Pide solo la página de tareas o criterios que falte.
Cada conversación conserva su propio identificador de trabajo de la CLI. Si lo pierdes, revisa
el estado y concilia la tarea antes de volver a ejecutarla.
Una denegación de permisos exige detenerse. Concede solo el acceso necesario a la misma raíz.
Consulta la [matriz](migration.ES.md#matrix) antes de pedir una decisión protegida.
