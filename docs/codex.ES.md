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

**🔌 En la misma terminal**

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

## 🎯 Haz la primera consulta

```text
$evospec Muéstrame la funcionalidad actual, las tareas pendientes y las decisiones por confirmar.
```

En un proyecto nuevo, prueba `$evospec Define la exportación de informes y un criterio de revisión del README.`
Pide la implementación por separado. Cuando vuelvas, pregunta qué cambió y qué falta por verificar.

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
- 🛡️ EvoSpec gestiona `.agents/skills/evospec/SKILL.md` y un bloque marcado en `.codex/config.toml`.
  Mantén esas rutas en tu equipo. Revisa los conflictos a mano. Los demás ajustes se conservan.
- 🗑️ Antes de borrar el entorno, ejecuta `evospec integrate codex --remove` en el proyecto.
  Si OpenCode también usa ese entorno, consérvalo hasta actualizar o desconectar esa integración.
- 🩺 Si faltan herramientas, revisa la confianza del proyecto, abre Codex desde la raíz exacta y ejecuta
  `evospec doctor`. Si faltan los formularios o el identificador del hilo, revisa la configuración de Codex.

<a id="coverage"></a>

## 🧪 Qué se ha validado

En Windows, Codex App Server 0.179.0 descubrió la skill y usó las tres herramientas con un perfil temporal.
La [prueba reproducible](../tests/codex_native_smoke.py) simula las respuestas del formulario sin llamar al modelo.
Quedan por validar la interacción con un modelo real, la interfaz de confirmación y otros clientes de Codex.
Consulta la [validación](release-readiness.md#codex-preview) y el [contrato MCP](agent-protocol.md#codex-mcp).
