<div align="center">

# 🧬 EvoSpec

<img src="docs/assets/evospec-cover.png" alt="EvoSpec — un libro abierto y una hélice de ADN" width="100%">

**Tu intención. Tus decisiones. Tu proyecto. IA que puede retomar el trabajo donde lo dejaste.**

🌐 **[English](README.md) · Español**

[![Latest release](https://img.shields.io/github/v/release/Edulynch/OpenCode-EvoSpec?style=flat-square)](https://github.com/Edulynch/OpenCode-EvoSpec/releases/latest) [![CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/Edulynch/OpenCode-EvoSpec/actions/workflows/ci.yml) [![Windows validado](https://img.shields.io/badge/Windows-validado-2563eb?style=flat-square)](docs/release-readiness.md#platform-checks) [![Linux (WSL 2)](https://img.shields.io/badge/Linux-WSL%202-2563eb?style=flat-square)](docs/release-readiness.md#platform-checks) [![MIT](https://img.shields.io/badge/License-MIT-f59e0b?style=flat-square)](LICENSE)

**[⚡ Instala](#fast-install) · [🎯 Primera funcionalidad](#your-first-task) · [🔄 Retoma](#resume) ·
[🧭 OpenCode](#opencode-commands) · [🛠️ CLI](#evospec-cli) · [🩺 Ayuda](#help) · [📚 Guías](#guides)**

</div>

EvoSpec guarda los requisitos, las decisiones y el progreso en tu proyecto. Al volver, puedes ver
qué cambió, qué pruebas pasaron y qué falta por aprobar.

<a id="fast-install"></a>

## ⚡ Instala o actualiza

📦 **Necesitas** [uv](https://docs.astral.sh/uv/getting-started/installation/), Git y OpenCode V2.
La CLI requiere Python 3.11 o posterior. Los comandos funcionan en Windows y Linux.

**1. Instala la CLI** en tu terminal. Para instalar otra versión, cambia `v0.18.0` por la
[etiqueta publicada][releases] que prefieras (`vX.Y.Z`).

```sh
uv tool install git+https://github.com/Edulynch/OpenCode-EvoSpec.git@v0.18.0
```

**2. Conecta tu proyecto.** Abre una terminal nueva en la raíz del proyecto y ejecuta estos comandos.

```sh
evospec version
evospec integrate opencode
evospec doctor
```

✅ Busca `Readiness: READY` y abre o reinicia OpenCode en esa carpeta.

> 🔄 **¿Ya usas EvoSpec?** Ejecuta `evospec update` para consultar si hay una versión nueva.
> Si instalaste desde Git, cierra los procesos de EvoSpec y ejecuta el comando `uv tool install`
> que te muestra la CLI. Verifica con `evospec version` y ejecuta `evospec integrate update` para
> actualizar las integraciones de todos los proyectos del índice.
> [Actualizar desde un paquete wheel o en un solo proyecto →](docs/standalone-cli.md#update-or-uninstall)

<a id="your-first-task"></a>

## 🎯 Tu primera funcionalidad

Una **Feature** es un cambio que quieres hacer con criterios que puedes comprobar. Prueba esto en OpenCode.

```text
/evospec.specify Crea un registro de hábitos. Al reabrir la app sin conexión, quiero ver la marca de hoy.
```

| Paso | En OpenCode | Qué esperar |
| --- | --- | --- |
| 🛠️ Construye | `/evospec.implement` | El agente implementa el cambio acordado y ejecuta pruebas. |
| 🔎 Revisa | `/evospec.review` | ¿Se conserva la marca de hoy al reabrir la app sin conexión? |
| ✅ Acepta | `/evospec.complete` | Ejecútalo tú, sin argumentos, cuando aceptes el resultado. |

💬 Si hace falta tomar una decisión, responde en el chat. Puedes revisar varias opciones juntas.
Solo tú cierras la Feature seleccionada, cuando las pruebas y los permisos de OpenCode lo permiten.

📂 **¿Ya tienes un proyecto?** Empieza con `/evospec.adopt` para revisar lo que ya existe y acordar
qué conservar. Puedes definir la visión del producto y elegir las tecnologías por separado.
Ambos pasos son opcionales.

<a id="resume"></a>

## 🔄 Retoma el trabajo en otra sesión

Abre el mismo proyecto. Ejecuta `/evospec.list` para ver los códigos de las Features.
Sustituye `001` por el código que te interesa y consulta el progreso.

```text
/evospec.use 001
/evospec.status
```

💡 Si la pantalla funciona y falta la prueba sin conexión, continúa con `/evospec.implement`.
EvoSpec puede reutilizar las comprobaciones anteriores que aún sean válidas para el trabajo acordado.

<a id="how-it-works"></a>

## 🧠 ¿Dónde guarda EvoSpec mi trabajo?

| Abre este archivo | Para consultar |
| --- | --- |
| 🗂️ `specs/README.md` | El índice de Features y sus carpetas. |
| 🎯 `spec.md` | El resultado esperado y los criterios de aceptación. |
| 🗺️ `plan.md` | La estrategia de entrega, si creaste un plan. |
| 📋 `tasks.md` | Las tareas completadas y las pendientes. |

Los últimos tres archivos están en la carpeta de cada Feature. Usa `/evospec.status` para consultar
las comprobaciones vigentes. [Actualizar el Markdown existente →](docs/opencode.md#refreshing-composed-markdown)

<a id="opencode-commands"></a>

## 🧭 Comandos de OpenCode

Empieza con `specify`, `implement` y `complete`. Usa los demás cuando necesites más detalle.

### 🏗️ Proyecto

| Comando | Cuándo usarlo |
| --- | --- |
| `/evospec.constitution` | Define o revisa la visión y los principios del producto. |
| `/evospec.stack` | Elige o cambia las tecnologías del proyecto. |
| `/evospec.adopt` | Parte del código y los documentos que ya tienes. |

### 🎯 Desarrollo de funcionalidades

| Comando | Cuándo usarlo |
| --- | --- |
| `/evospec.specify` | Describe el resultado y los criterios de aceptación. |
| `/evospec.clarify` | Resuelve una duda y registra la decisión. |
| `/evospec.plan` | Organiza las tareas y las pruebas pendientes. |
| `/evospec.implement` | Implementa o retoma el trabajo acordado y verifícalo. |
| `/evospec.review` | Revisa los requisitos, avances y pruebas sin hacer cambios. |
| `/evospec.test` | Prueba el comportamiento sin modificar el producto ni el flujo. |
| `/evospec.converge` | Corrige fallos comprobados dentro del alcance y vuelve a probar. |
| `/evospec.complete` | Acepta y cierra personalmente la Feature seleccionada. |

### 🔄 Continuidad

| Comando | Cuándo usarlo |
| --- | --- |
| `/evospec.list` | Consulta las Features y sus estados. |
| `/evospec.use` | Consulta o cambia la Feature seleccionada. |
| `/evospec.status` | Consulta avances, pruebas y bloqueos. |
| `/evospec.change` | Ajusta el alcance acordado y conserva el historial. |

[📖 Los 15 comandos →](docs/opencode.md#current-composed-integration)

<a id="evospec-cli"></a>

## 🛠️ Comandos CLI

Usa estos comandos en la terminal. Los comandos con barra se ejecutan dentro de OpenCode.

| Comando | Para qué sirve |
| --- | --- |
| `evospec --help` | Muestra los comandos disponibles. |
| `evospec version` | Muestra la versión instalada. |
| `evospec doctor` | Comprueba la instalación y el proyecto sin hacer cambios. |
| `evospec status` | Consulta el estado del proyecto. |
| `evospec integrate opencode` | Conecta el proyecto con OpenCode. |
| `evospec integrate --refresh` | Actualiza la integración del proyecto actual. |
| `evospec integrate list` | Lista los proyectos del índice. |
| `evospec integrate update` | Actualiza las integraciones de los proyectos del índice. |
| `evospec update` | Consulta si hay una versión nueva y muestra cómo instalarla. |

## 🔌 Compatibilidad con otros proyectos

| Proyecto | Cómo funciona con EvoSpec |
| --- | --- |
| [🖥️ OpenCode V2][oc] | Ejecuta los comandos y gestiona permisos, modelos y proveedores. |
| [🏛️ Olympus Agents][oa] | Un cliente compatible puede omitir consultas a EvoSpec al explorar código. |

💡 **¿Usas Kael y Veyra?** El cliente debe enviar metadatos si la tarea delegada puede hacerse sin
leer ni modificar el flujo de trabajo. La delegación nativa de OpenCode 2.5.1 solo envía texto.
[Detalles de la integración →][delegation]

<a id="help"></a>

## 🩺 Ayuda y solución de problemas

| ¿Qué ocurre? | Prueba esto |
| --- | --- |
| La terminal no reconoce `evospec` | Añade al PATH la carpeta que indica `uv tool dir --bin` y abre otra terminal. |
| Faltan comandos | Ejecuta `evospec doctor` en la raíz del proyecto y reinicia OpenCode. |
| Hay un conflicto | Ejecuta `evospec integrate opencode --dry-run` y revisa los archivos antes de reintentar. |
| No hay una Feature seleccionada | Usa `/evospec.list` y elige un código con `/evospec.use`. |

[🩺 Más ayuda con OpenCode →](docs/opencode.md#troubleshooting)

## 🗑️ Desinstala

Ejecuta `evospec integrate opencode --remove` en cada proyecto conectado. Tus especificaciones se conservan.
Cuando todos los proyectos estén desconectados o usen otra instalación operativa, ejecuta
`uv tool uninstall evospec`.

<a id="guides"></a>

## 📚 Guías

La documentación técnica está en inglés.

- ⚡ [Instalación con wheel](docs/standalone-cli.md#uv-distribution) · [CLI](docs/standalone-cli.md)
- 🎯 [OpenCode](docs/opencode.md) · [Metodología](docs/methodology.md) · [Decisiones técnicas][decisions]
- 🧭 [Constitución](docs/opencode.md#project-constitution) · [Tecnologías](docs/opencode.md#technology-stack)
- 🧩 [Arquitectura](docs/architecture.md) · [Protocolo del agente](docs/agent-protocol.md)
- 🛡️ [Seguridad](SECURITY.md) · [Contribuye](AGENTS.md) · [Hoja de ruta](ROADMAP.md)
- 📦 [Última versión][latest] · [Cambios](CHANGELOG.md) · [Validación](docs/release-readiness.md)

## ⚖️ Uso y responsabilidad

Revisa los permisos de OpenCode y las pruebas antes de aceptar el trabajo.
Si instalas un paquete wheel, consulta los resultados de Windows y Linux de esa versión.
Los flujos nativos y la instalación desde Git tienen [validaciones independientes][checks].

EvoSpec se distribuye bajo la [licencia MIT](LICENSE), sin garantía.

[oc]: https://github.com/anomalyco/opencode
[oa]: https://github.com/Edulynch/OpenCode-OlympusAgents
[delegation]: docs/opencode.md#continuity-in-delegated-turns
[decisions]: docs/opencode.md#transparent-technical-decisions
[checks]: docs/release-readiness.md#product-and-platform-qualification-boundaries
[latest]: https://github.com/Edulynch/OpenCode-EvoSpec/releases/latest
[releases]: https://github.com/Edulynch/OpenCode-EvoSpec/releases
