<div align="center">

# 🧬 EvoSpec

<img src="docs/assets/evospec-cover.png" alt="EvoSpec — un libro abierto y una hélice de ADN" width="100%">

**Tu intención. Tus decisiones. Tu proyecto. IA que puede retomar el trabajo donde lo dejaste.**

🌐 **[English](README.md) · Español**

**[⚡ Instalación](#fast-install) · [🎯 Primera funcionalidad](#your-first-task) ·
[🔄 Retomar](#resume) · [🧭 Acciones](#actions) · [🩺 Ayuda](#help) · [📚 Guías](#guides)**

</div>

EvoSpec guarda requisitos, decisiones y avances en tu proyecto. Abre la misma carpeta en
OpenCode o Codex para ver qué pruebas pasaron y qué decisiones tienes pendientes.

**¿Solo quieres corregir una errata?** Pídelo en el chat habitual. Con las integraciones explícitas,
EvoSpec deja ese cambio sin seguimiento. Invoca una acción cuando quieras definir una funcionalidad,
preparar un plan o registrar el trabajo.

**[Mantenimiento estable y evolución bajo demanda](ROADMAP.md#current-focus).** Priorizamos los errores
reproducibles, las correcciones de seguridad y la compatibilidad con Codex y OpenCode. Añadimos funciones
cuando el uso en proyectos reales demuestra una necesidad concreta.

<a id="fast-install"></a>

## ⚡ Instalación

Elige la guía que corresponde a tu versión. Necesitas [uv][uv], Git y Python 3.11 o posterior.

- 📦 **v0.25.0.**
  Los proyectos nuevos heredan `auto`. Usa `evospec integrate --approval manual` para decidir personalmente.
  Sigue la [guía de instalación][source] para usar las acciones de esta página.
  Comprueba `evospec init --help` antes de conectar el proyecto.
- **Instalaciones de v0.20.0.** La [guía anterior][stable] cubre el plugin de OpenCode,
  MCP y Direct, retirados en v0.21.0.
- 🔁 **¿Ya conectaste el proyecto?** Lee la [guía de migración](docs/migration.ES.md) antes de cambiar.

En una carpeta vacía o en la raíz de un proyecto existente, elige OpenCode, Codex o ambos.

```sh
evospec init
evospec doctor
```

Busca `Readiness: READY` y vuelve a abrir el cliente en esa raíz. La instalación añade solo las
acciones elegidas. Conserva el historial sin crear funcionalidades. Para incorporar trabajo previo,
pide a `/evospec.adopt` o `$evospec-adopt` que examine archivos concretos. Revisa la propuesta
y completa la adopción antes de crear la primera Feature.

<a id="your-first-task"></a>

## 🎯 Primera funcionalidad

Una funcionalidad (Feature) describe un cambio y cómo comprobarlo. Prueba una de estas solicitudes.

- 🖥️ **OpenCode** · `/evospec.specify Conserva el registro de hoy al reabrir la app sin conexión.`
- 🧩 **Codex** · `$evospec-specify Conserva el registro de hoy al reabrir la app sin conexión.`

Acuerda el resultado. Pide `plan` si necesitas dividir el trabajo y luego solicita `implement`.
Vuelve a abrir la aplicación sin conexión. Usa `review` para comparar lo ocurrido con los criterios.
Un informe puede estar listo para revisión mientras la funcionalidad sigue abierta.

**Aprobación manual en el chat.** Usa `/evospec.review 001` o `$evospec-review 001` para examinar y elegir
los informes. Confirma la selección que se muestra. Para aceptar y cerrar la funcionalidad activa,
invoca `/evospec.complete` o `$evospec-complete` y confirma por separado. Cancelar conserva lo aprobado.
En la [revisión por chat](docs/standalone-cli.md#chat-review) confías en que el agente transmita
tu respuesta. Core no puede comprobar quién respondió. Para confirmar directamente sigue disponible
la [revisión en terminal](docs/standalone-cli.md#terminal-review).

En la versión de desarrollo, `INDEPENDENT_ADVISOR` permite terminar en el mismo hilo con un asesor por acción.
Para exigir otra sesión usá `evospec integrate --reviewer INDEPENDENT_SESSION`.
Para aplicarlo globalmente agregá `--global`. [Guía de revisión](docs/standalone-cli.md#independent-review).

**Aprobación automática.** Los proyectos nuevos usan `auto`. Un revisor independiente puede
aprobar informes, aceptar la funcionalidad y cerrarla. Para decidir tú, ejecuta
`evospec integrate --approval manual` en el proyecto o `evospec integrate --global --approval manual`
para tu usuario. Consulta la [configuración y los límites](docs/standalone-cli.md#delegation).

<a id="resume"></a>

## 🔄 Retomar

- 📋 Busca el código con `/evospec.list` o `$evospec-list`.
- 📍 Selecciona la funcionalidad con `/evospec.use 001` o `$evospec-use 001`. Sustituye `001` por tu código.
- 📊 Consulta `/evospec.status` o `$evospec-status`. Si el resumen omite detalles, pide una tarea
  concreta o una página de la revisión. La documentación se consulta cuando hace falta.

Antes de cambiar de cliente, informa el resultado de la tarea en la sesión que la inició.
Si hubo una interrupción, consulta el estado y aclara qué se guardó antes de repetir la operación.
Si se denegó el permiso, detente y solicita acceso al mismo proyecto.

<a id="how-it-works"></a>

El índice está en `specs/README.md`. Cada carpeta contiene `spec.md`, `tasks.md` y, si hay un plan,
`plan.md`. Conserva `.evospec/` junto con esos documentos. Nunca edites el registro a mano.

<a id="opencode-commands"></a>
<a id="codex"></a>
<a id="actions"></a>

## 🧭 Acciones

Elige la columna de tu cliente. Las guías de [OpenCode](docs/opencode.ES.md) y
[Codex](docs/codex.ES.md) explican la instalación y los límites de cada modalidad.

| OpenCode | Codex | Para qué sirve |
| --- | --- | --- |
| 🏛️ `/evospec.constitution` | `$evospec-constitution` | Consulta las reglas o propone una revisión. |
| 🧱 `/evospec.stack` | `$evospec-stack` | Consulta o propone tecnologías. |
| 📥 `/evospec.adopt` | `$evospec-adopt` | Revisa fuentes y prepara la adopción. |
| 🎯 `/evospec.specify` | `$evospec-specify` | Define el resultado y cómo comprobarlo. |
| 💬 `/evospec.clarify` | `$evospec-clarify` | Aclara dudas y prepara decisiones. |
| 🗺️ `/evospec.plan` | `$evospec-plan` | Organiza las tareas y las pruebas. |
| 🔐 `/evospec.delegation` | `$evospec-delegation` | Gestiona la [delegación](docs/standalone-cli.md#delegation). |
| 🔎 `/evospec.review` | `$evospec-review` | Revisa la evidencia y aprueba los informes elegidos. |
| 🛠️ `/evospec.implement` | `$evospec-implement` | Implementa y verifica lo acordado. |
| 🧪 `/evospec.test` | `$evospec-test` | Prueba el comportamiento sin guardar evidencia. |
| 🔧 `/evospec.converge` | `$evospec-converge` | Corrige una falla comprobada y vuelve a probar. |
| ⚙️ `/evospec.policy` | `$evospec-policy` | Solicita un cambio de política de notas. |
| 🛑 `/evospec.discontinue` | `$evospec-discontinue` | [Cancela una corrección](docs/migration.ES.md#cancel). |
| ✅ `/evospec.complete` | `$evospec-complete` | Confirma por separado la aceptación y el cierre. |
| 📋 `/evospec.list` | `$evospec-list` | Consulta las funcionalidades y sus códigos. |
| 📊 `/evospec.status` | `$evospec-status` | Consulta avance, evidencia y bloqueos. |
| 📍 `/evospec.use` | `$evospec-use` | Consulta o elige una funcionalidad en esta sesión. |
| ✏️ `/evospec.change` | `$evospec-change` | Ajusta el alcance y conserva el historial. |

EvoSpec v0.25.0 permite aplicar la adopción, la Constitución, el Stack, las aclaraciones,
la política de notas y la cancelación de correcciones elegibles desde ambos chats. Sigue el
[modo de aprobación](docs/standalone-cli.md#chat-decisions) del proyecto. Actualiza todos los
lectores y ambas integraciones antes de registrar decisiones. La [matriz de compatibilidad][matrix]
distingue la detección de acciones, las pruebas por CLI y la validación en sesiones reales.

<a id="evospec-cli"></a>
<a id="help"></a>

## 🩺 Ayuda

- 🔍 **Faltan acciones** · Ejecuta `evospec doctor` en la raíz y vuelve a abrir el cliente.
- 📖 **Sintaxis** · Usa `evospec help implement` para ver el alcance o `evospec implement --help` para las opciones.
- 🔄 **Actualización** · Prueba `evospec integrate --refresh --dry-run`. Conserva tus cambios si hay conflictos.
- 🧹 **Desconectar** · Sigue la [guía de reversión](docs/migration.ES.md#rollback) para conservar el historial.

<a id="guides"></a>

## 📚 Guías

- 🧭 [OpenCode](docs/opencode.ES.md) · [Codex](docs/codex.ES.md) · [Migración](docs/migration.ES.md)
- 🛠️ [Referencia CLI](docs/standalone-cli.md) · [Actualizaciones](docs/standalone-cli.md#update-or-uninstall)
- 📐 [Metodología](docs/methodology.md) · [Arquitectura](docs/architecture.md) · [Protocolo](docs/agent-protocol.md)
- 🛡️ [Seguridad](SECURITY.md) · [Contribuye](AGENTS.md) · [Hoja de ruta](ROADMAP.md)
- 📦 [Última versión][latest] · [Cambios](CHANGELOG.md) · [Validación](docs/release-readiness.md)

Revisa los permisos que concedes y la evidencia antes de aceptar el trabajo. EvoSpec se distribuye
bajo la [licencia MIT](LICENSE), sin garantía.

[uv]: https://docs.astral.sh/uv/getting-started/installation/
[stable]: https://github.com/Edulynch/OpenCode-EvoSpec/blob/v0.20.0/README.ES.md
[source]: docs/standalone-cli.md#install-from-source
[matrix]: docs/migration.ES.md#matrix
[latest]: https://github.com/Edulynch/OpenCode-EvoSpec/releases/latest
