# 🧩 EvoSpec en Codex

🌐 **[English](codex.md) · Español** · [Volver a EvoSpec](../README.ES.md#codex)

Puedes retomar en Codex una funcionalidad que empezaste en OpenCode. Ambos leen el mismo registro y
los mismos documentos Markdown. Cada sesión tiene su propia identidad. Si hay una tarea en curso,
informa su resultado antes de cambiar de herramienta.

> 🧪 **Versión de prueba.** La versión publicada `v0.18.1` aún no incluye el adaptador. Empieza en un
> proyecto temporal. Las versiones anteriores del Core pueden rechazar las decisiones confirmadas
> en Codex. Actualiza ambas integraciones desde el mismo entorno antes de registrar decisiones.
> Si quitas el adaptador, esas decisiones se conservan.

## ⚡ Conecta un proyecto

Abre una terminal en la raíz de un proyecto Git de confianza. Necesitas [uv](https://docs.astral.sh/uv/) y Codex.
Crea el entorno Python en una carpeta nueva, al lado del proyecto. Consérvalo mientras uses la integración.

**🪟 PowerShell**

```powershell
uv venv --python 3.11 ..\evospec-codex-venv
..\evospec-codex-venv\Scripts\Activate.ps1
uv pip install git+https://github.com/Edulynch/OpenCode-EvoSpec.git@master
```

**🐧 Bash**

```sh
uv venv --python 3.11 ../evospec-codex-venv
. ../evospec-codex-venv/bin/activate
uv pip install git+https://github.com/Edulynch/OpenCode-EvoSpec.git@master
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

Elige este modo para consultar el proyecto, planificar, actualizar tareas y enviar informes de revisión
desde la terminal de Codex. Ejecuta estos comandos en el entorno que preparaste arriba.

```sh
evospec integrate codex --direct --dry-run
evospec integrate codex --direct
evospec doctor
```

Busca `Codex readiness: READY (Direct, experimental)`. Abre Codex en la raíz del proyecto con ese entorno
en el `PATH`. Su terminal debe encontrar el mismo `evospec`. Pídele que ejecute `evospec direct read list`
para comprobar la conexión. En un proyecto vacío verás la revisión 0. Si el hilo no tiene una funcionalidad
seleccionada, usa la lista para identificarla antes de continuar.

🔎 **¿OpenCode muestra una lista de skills vacía?** El proyecto puede tardar en cargar.
[Consulta el mismo servidor](opencode.md#skill-discovery) y busca la skill en `.opencode/skills/`.

🔒 **¿Puedes leer pero no guardar?** Cambiar de carpeta en la terminal conserva los
[permisos del hilo](https://developers.openai.com/codex/permissions/). Si aparece `WRITE_PERMISSION_DENIED`

1. Abre la misma carpeta del proyecto en Codex como espacio de trabajo con escritura o concede acceso
   solo a esa carpeta. Mantén el proyecto en su ubicación original. Copiar el registro rompe el vínculo.
2. Ejecuta `evospec direct read status` y comprueba la funcionalidad y la revisión. Si el proyecto es
   nuevo o el hilo no tiene una selección, ejecuta `evospec direct read list`.
3. Continúa desde esa revisión. Si aparece `RECOVERY_REQUIRED`, revisa el cambio pendiente y sigue
   las indicaciones de recuperación antes de hacer otro cambio.

🖐️ **¿Qué queda pendiente?** Aprobar una propuesta, aceptar o rechazar un informe, introducir el resultado
de una prueba y cerrar una funcionalidad requieren un canal de confianza. Direct permite ver la propuesta
y guardar el progreso. Una respuesta del chat o un permiso de terminal no acreditan la confirmación.
Si aparece `CONFIRMATION_REQUIRED`, la decisión queda sin guardar y sin encolar. Revísala en OpenCode
o cambia a MCP para confirmarla allí.

📖 **Decisiones anteriores** · Puedes consultar una aclaración de una funcionalidad guardada en una
prueba local de Direct. El [historial](agent-protocol.md#direct-clarification-history) conserva cómo se
confirmó. El botón experimental es independiente de la CLI. Los lectores antiguos pueden rechazar el registro.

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
