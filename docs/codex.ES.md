# 🧩 EvoSpec en Codex

🌐 **[English](codex.md) · Español** · [Volver a EvoSpec](../README.ES.md#codex)

Puedes retomar en Codex una funcionalidad que empezaste en OpenCode. Ambos leen el mismo registro y
los mismos documentos Markdown. Cada sesión tiene su propia identidad. Si hay una tarea en curso,
informa su resultado antes de cambiar de herramienta.

> 🧪 **Adaptador experimental desde v0.19.0.** Las versiones anteriores del Core pueden rechazar
> decisiones confirmadas en Codex. Actualiza ambas integraciones antes de registrar decisiones.
> Si quitas el adaptador, esas decisiones se conservan.

## ⚡ Conecta un proyecto

Abre una terminal en la raíz de un proyecto Git de confianza. Necesitas [uv](https://docs.astral.sh/uv/) y Codex.
Crea el entorno Python en una carpeta nueva, al lado del proyecto. Consérvalo mientras uses la integración.

Si ya instalaste la CLI del README, pasa directamente a elegir un modo.

**🪟 PowerShell**

```powershell
uv venv --python 3.11 ..\evospec-codex-venv
..\evospec-codex-venv\Scripts\Activate.ps1
uv pip install git+https://github.com/Edulynch/OpenCode-EvoSpec.git@v0.20.0
```

**🐧 Bash**

```sh
uv venv --python 3.11 ../evospec-codex-venv
. ../evospec-codex-venv/bin/activate
uv pip install git+https://github.com/Edulynch/OpenCode-EvoSpec.git@v0.20.0
```

## 🔌 Elige un modo

Si prefieres trabajar sin MCP, ve a [Direct](#direct). Para confirmar mediante formularios, sigue estos pasos.

### 🧩 MCP · predeterminado

```sh
evospec integrate codex --dry-run
evospec integrate codex
evospec doctor
```

Si ya usas OpenCode, revisa `evospec integrate --refresh --dry-run` y luego ejecuta
`evospec integrate --refresh` desde este entorno. Vuelve a abrir ambas herramientas.
Para conectar OpenCode por primera vez, ejecuta `evospec integrate opencode`.

Busca `Codex readiness: READY` y abre un hilo nuevo de Codex en la raíz del proyecto.
Codex carga la configuración MCP del proyecto cuando lo marcas como de confianza.
[Skills de Codex](https://developers.openai.com/codex/skills/) · [MCP](https://developers.openai.com/codex/mcp/)

<a id="direct"></a>

### 🧪 Direct · experimental

Desde el código posterior a v0.20.0, usa la CLI universal con el mismo registro de proyecto.
Para v0.20.0 o scripts existentes, consulta las [equivalencias con Direct](standalone-cli.md#direct-migration).

Elige este modo para consultar el proyecto, planificar, actualizar tareas y enviar informes de revisión
desde la terminal de Codex. Ejecuta estos comandos en el entorno que preparaste arriba.

```sh
evospec integrate codex --direct --dry-run
evospec integrate codex --direct
evospec doctor
```

Busca `Codex readiness: READY (Direct, experimental)`. Abre Codex en la raíz del proyecto con ese entorno
en el `PATH`. Su terminal debe encontrar el mismo `evospec`. Pídele que ejecute `evospec --client codex list --json`
para comprobar la conexión. En un proyecto vacío verás la revisión 0. Si el hilo no tiene una funcionalidad
seleccionada, usa la lista para identificarla antes de continuar.

🔎 **¿OpenCode muestra una lista de skills vacía?** El proyecto puede tardar en cargar.
[Consulta el mismo servidor](opencode.md#skill-discovery) y busca la skill en `.opencode/skills/`.

🔒 **¿Puedes leer pero no guardar?** Cambiar de carpeta en la terminal conserva los
[permisos del hilo](https://developers.openai.com/codex/permissions/). Si aparece `WRITE_PERMISSION_DENIED`

1. Abre la misma carpeta del proyecto en Codex como espacio de trabajo con escritura o concede acceso
   solo a esa carpeta. Mantén el proyecto en su ubicación original. Copiar el registro rompe el vínculo.
2. Ejecuta `evospec --client codex status --json` y comprueba la funcionalidad y la revisión. Si el proyecto es
   nuevo o el hilo no tiene una selección, ejecuta `evospec --client codex list --json`.
3. Continúa desde esa revisión. Si aparece `RECOVERY_REQUIRED`, revisa el cambio pendiente y sigue
   las indicaciones de recuperación antes de hacer otro cambio.

🖐️ **¿Qué queda pendiente?** Direct permite ver la propuesta. Una respuesta del chat, un permiso de
terminal o `direct decide` no la aprueban. Usa un canal de confianza para decisiones del proyecto,
sustituciones, resultados manuales de pruebas, veredictos, aceptación y cierre.

### 🛑 Detener la entrega

Usa el formulario protegido de Codex MCP o ejecuta personalmente el comando de OpenCode para
registrar `CANCELED` o `NO_GO`. Direct permite consultar el motivo y el historial. Si retomas
el trabajo, crea una funcionalidad nueva. Consulta las [reglas](agent-protocol.md#discontinuation).

### ✅ ¿Terminó el trabajo?

Ejecuta `evospec --client codex status --json` y consulta la funcionalidad.

- 🔧 `technical_readiness` indica los bloqueos técnicos y el siguiente paso.
- 👤 `human_readiness` muestra las revisiones y la aceptación humana.
- 🔒 `close_readiness` indica qué impide el cierre.

Por ejemplo, `COMPLETE` con aceptación `PENDING` significa que terminó el trabajo técnico.
Deja la funcionalidad abierta hasta la decisión y conserva la evidencia vigente.
Consulta [cómo se calcula el estado](agent-protocol.md#technical-readiness-and-human-decisions).

### 🧪 Captura el resultado de una prueba de Python

Después de informar del trabajo, pide a Codex «Ejecuta la prueba de exportación del criterio
y reutiliza la evidencia vigente si existe». Direct admite módulos de Python `unittest`
autocontenidos que solo usan la biblioteca estándar. Usa proyectos de confianza porque las
pruebas se ejecutan con los permisos del entorno.

Usa `evospec --client codex test --revision N --data - --json` con los cuatro ID de `verify_preflight`.
Direct elige el módulo del criterio y registra el resultado automáticamente. Consulta
`observed_test.evidence_status` o `reused`. Si falta el resultado, la prueba queda pendiente.
Consulta el [alcance y los límites](agent-protocol.md#observed-python-tests-in-direct).

<a id="routine-answers"></a>

### ⚙️ Política de aclaraciones del proyecto

Actualiza ambas integraciones antes de guardar notas, pruebas observadas o decisiones nuevas.
Las versiones anteriores pueden rechazar ese historial aunque restaures la política original.

| Modo | Qué hace Direct |
| --- | --- |
| `STANDARD` | Guarda una respuesta por vez. Es el modo predeterminado. |
| `GROUPED` | Agrupa hasta ocho respuestas independientes y reutiliza acuerdos vigentes. |
| `EXPLICIT` | Deja la aclaración pendiente hasta recibir confirmación protegida. |

Para cambiar el modo, consulta el identificador y la revisión de la funcionalidad activa.
En OpenCode, ejecuta personalmente `/evospec.policy GROUPED FEATURE_ID REVISION` con esos valores.
En Codex MCP, confirma el formulario de `approval_policy`. Direct puede consultar la política
con `evospec --client codex status --json`. El cambio afecta a todo el proyecto.
[Ver reglas y ejemplos de uso](agent-protocol.md#project-approval-policy-v1).

### 💬 Aclaraciones en el chat

Responde «Solo CSV» y pide que se guarde como nota de trabajo. Direct la registra sin abrir
otra ventana. Codex y OpenCode la muestran como **informada por el agente y sin verificar**.
Usa versiones compatibles de ambos antes de guardar la primera nota.

```powershell
$state = (evospec --client codex status --json | ConvertFrom-Json).continuity
$page = (evospec --client codex review $state.feature.id --view working_notes `
    --revision $state.revision --json | ConvertFrom-Json).continuity
@{
    feature_id = $page.feature_id
    note_basis = $page.note_basis
    question = 'Formato de exportación?'
    answer = 'Solo CSV'
} | ConvertTo-Json -Compress | evospec --client codex note --revision $page.revision --data - --json
```

Para corregirla, vuelve a leer la página y añade `supersedes` con el ID de la última nota.
Los acuerdos protegidos prevalecen. Para modificar un requisito usa `change`.
Consulta el [historial y los conflictos](agent-protocol.md#conversational-working-notes).

<a id="private-review"></a>

### 🖱️ Aclaración con un clic · Experimento en Windows

Puedes confirmar **una aclaración nueva de una funcionalidad** sin MCP ni Windows Hello. Usa EvoSpec
desde una instalación de Python de confianza fuera del proyecto, un ratón local y la terminal del hilo
de Codex en la raíz integrada. La terminal necesita acceso al escritorio interactivo. Mantén tus ajustes
de seguridad habituales.

1. Revisa la funcionalidad seleccionada y la propuesta. Inicia la prueba cuando puedas cambiar de pantalla.
2. En PowerShell 7, adapta la pregunta y la decisión. El escritorio privado aparece hasta 35 segundos.

```powershell
$state = (evospec --client codex status --json | ConvertFrom-Json).continuity
$data = @{
    feature_id = $state.feature.id
    question = "¿Qué formato de exportación usaremos?"
    decision = "Solo CSV en este proyecto."
} | ConvertTo-Json -Compress
$data | evospec direct confirm clarify --revision $state.revision --data -
evospec --client codex status --json
```

3. Comprueba el proyecto, la funcionalidad, la revisión, la pregunta, la decisión y los archivos.
   Haz clic en **Confirmar decisión** o pulsa **Esc** para cancelar. EvoSpec vuelve a tu escritorio
   y comprueba de nuevo la propuesta antes de guardarla.
4. Verifica la nueva revisión y el [historial](agent-protocol.md#direct-clarification-history).
   `CONFIRMATION_REQUIRED` indica que nada quedó guardado ni en cola. Si la terminal impide el cambio,
   deja la decisión pendiente. Evita desactivar el aislamiento o reintentar automáticamente.

🔎 El clic local registra la interacción. No verifica la identidad de quien hizo clic ni protege ante
un equipo comprometido. Usa versiones compatibles del Core. Los lectores antiguos pueden rechazar el registro.

### 🔁 Cambia de modo

Informa el resultado de cualquier tarea en curso. Ejecuta `evospec integrate codex --remove`, sigue los pasos
del modo que prefieras y abre un hilo nuevo. Se conservan tu trabajo y la integración con OpenCode.
Al actualizar, se mantiene el modo elegido. Direct deja intactos `.codex/config.toml` y los hooks.

## 🎯 Haz la primera consulta

```text
$evospec Muéstrame la funcionalidad actual, las tareas pendientes y las decisiones por confirmar.
```

En un proyecto nuevo, prueba `$evospec Define la exportación de informes y un criterio de revisión del README.`
Pide la implementación por separado. Cuando vuelvas, pregunta qué cambió y qué falta por verificar.

### 🧩 Herramientas MCP

| Herramienta | Qué hace |
| --- | --- |
| 🔎 `read` | Consulta el estado, las revisiones, las pruebas y las propuestas. |
| ✍️ `write` | Envía un cambio con la revisión actual. Si está desactualizada, debes volver a consultar. |
| 🖐️ `decide` | Te pide confirmar la propuesta exacta. Si la rechazas, queda pendiente. |

Aprobar un informe y aceptar la funcionalidad completa requieren confirmaciones independientes.
El servidor puede comprobar un archivo o recibir un informe de revisión. Para pruebas de Python o
Node puedes introducir el código de salida y el resumen SHA-256 en un formulario. EvoSpec registra
esos datos como evidencia aportada sin verificación independiente. El adaptador no ejecuta comandos
de terminal ni registra observaciones de la terminal de OpenCode.

## 🧹 Actualiza o desconecta

- 🔄 Si mueves el proyecto o actualizas el entorno, revisa `evospec integrate --refresh --dry-run`
  y aplica con `evospec integrate --refresh`. La configuración incluye rutas propias de cada equipo.
- 🛡️ Ambos modos gestionan `.agents/skills/evospec/SKILL.md`. Solo MCP añade un bloque en `.codex/config.toml`.
  Mantén esas rutas en tu equipo. Revisa los conflictos a mano. Los demás ajustes se conservan.
- 🗑️ Antes de borrar el entorno, ejecuta `evospec integrate codex --remove` en el proyecto.
  Si OpenCode también usa ese entorno, consérvalo hasta actualizar o desconectar esa integración.
- 🩺 Si faltan herramientas, revisa la confianza del proyecto, abre Codex desde la raíz exacta y ejecuta
  `evospec doctor`. Si aparece `INVALID_SESSION`, usa una terminal de Codex que proporcione el identificador
  del hilo. Evita configurarlo a mano. Si aparece `INVALID_PROJECT`, revisa el modo, la ruta de la CLI y la raíz.

<a id="coverage"></a>

## 🧪 Qué se ha validado

En Windows, los motores de la CLI y de Desktop detectaron ambas variantes de la skill en sesiones separadas.
La [prueba reproducible](../tests/codex_native_smoke.py) comprueba la continuidad, simula las respuestas del
formulario y entrega a Direct el identificador del hilo sin llamar al modelo. La interfaz gráfica, las
confirmaciones de personas y el comportamiento de un modelo real quedan fuera de esa prueba.
Consulta la [validación](release-readiness.md#codex-preview) y el [contrato MCP](agent-protocol.md#codex-mcp).
