<div align="center">

# 🧬 EvoSpec

**Your intent. Your decisions. Your project. AI that can pick up where you left off.**

New session ≠ start from zero.

[![Latest release](https://img.shields.io/github/v/release/Edulynch/OpenCode-EvoSpec?style=flat-square)](https://github.com/Edulynch/OpenCode-EvoSpec/releases/latest) [![CI](https://github.com/Edulynch/OpenCode-EvoSpec/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/Edulynch/OpenCode-EvoSpec/actions/workflows/ci.yml) [![Windows and Linux](https://img.shields.io/badge/uv-Windows%20%26%20Linux-2563eb?style=flat-square)](docs/release-readiness.md) [![MIT](https://img.shields.io/badge/License-MIT-f59e0b?style=flat-square)](LICENSE)

**[⚡ Install](#fast-install) · [🎯 Try it](#your-first-task) · [🧠 How it works](#how-it-works) · [🧭 Commands](#opencode-commands) · [🛠️ CLI](#evospec-cli) · [📚 Guides](#-documentation)**

</div>

**🎯 From an idea to a finished Feature, without losing the thread.**

EvoSpec is a human-first specification and continuity framework for OpenCode. Keep your product decisions, requirements and progress in your project, so a new session can pick up where the last one left off.

| | What you get |
| --- | --- |
| 🧭 **Your direction** | Own the product vision and technical choices. |
| 🎯 **Clear outcomes** | Agree on what to build and how to know it works. |
| 🔄 **Continuity** | Continue existing work instead of explaining everything again. |
| 🧪 **Evidence** | See what was actually checked before accepting work. |
| 🪶 **Less ceremony** | Add planning and structure only when they help. |

<a id="fast-install"></a>

## ⚡ Fast Install

**Current stable: [v0.9.0](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.9.0)** · Windows / Linux

**You'll need:** [uv](https://docs.astral.sh/uv/getting-started/installation/), [Git](https://git-scm.com/downloads) and OpenCode V2.

**1. 📦 Install**

```sh
uv tool install git+https://github.com/Edulynch/OpenCode-EvoSpec.git@v0.9.0
```

**2. ✅ Check**

Open a fresh terminal:

```sh
evospec version
evospec doctor
```

Expect version `0.9.0`.

**3. 🔌 Connect your project**

From your project's root:

```sh
evospec integrate opencode
```

Open or reload OpenCode. You're ready to start.

> 💡 The tag installation builds from the released source. Prefer the prebuilt, qualified package or need an installation without Git? Follow the [verified wheel installation guide](docs/standalone-cli.md#uv-distribution). For setup issues, see [uv and CLI troubleshooting](docs/standalone-cli.md) and [OpenCode troubleshooting](docs/opencode.md#troubleshooting).

<a id="your-first-task"></a>

## 🎯 Your First Task

**🏗️ Set the direction when it helps.** For a new project, define the product vision and optionally the technology choices. Already have a project? Adopt its existing work instead of starting over.

| | Try it in OpenCode |
| --- | --- |
| 🧭 **Constitution** | `/evospec.constitution Build a private, offline habit tracker.` |
| 🧰 **Technology Stack** | `/evospec.stack Use Python, SQLite and unittest.` |
| 📂 **Existing project?** | `/evospec.adopt` — bring its history forward without replacing originals. |

Constitution and Stack are independent and optional. You can also start directly with a Feature.

**🎯 Specify what you want.**

```text
/evospec.specify Create a habit tracker with local storage and a daily check-in screen.
```

**🚀 Build it.**

```text
/evospec.implement
```

**✅ Accept the result.** Review the outcome and evidence. When the Feature is ready, run this command yourself, without arguments, for the selected Feature:

```text
/evospec.complete
```

**🔄 Coming back later?** Select the existing Feature if needed with `/evospec.use`, then use `/evospec.implement` to continue. Use `/evospec.status` to see what remains.

<a id="how-it-works"></a>

## 🧠 How It Works

```mermaid
flowchart TD
    A(["💡 Your idea<br/>What do you want to build?"])

    subgraph Direction["🏗️ Project direction · Optional"]
        direction LR
        B["🧭 Constitution<br/>Product vision, principles<br/>and constraints"]
        C["🧰 Stack<br/>Agreed technologies<br/>and technical choices"]
        D["📂 Adopt<br/>Bring existing project<br/>history forward"]
    end

    S["🎯 01 · Specify<br/>Define the Feature, scope<br/>and acceptance criteria"]
    P["💬 Clarify / Plan<br/>Resolve material choices<br/>Organize Increments and Tasks"]
    I["🚀 02 · Implement<br/>Build or continue agreed work<br/>and verify the outcome"]
    T["🧪 Test<br/>Exercise existing behavior<br/>without changing it"]
    R["🔍 Review<br/>Inspect requirements<br/>and evidence"]
    Q{"👤 03 · Ready<br/>for acceptance?"}
    V["🔧 Converge<br/>Correct evidenced gaps<br/>and verify again"]
    F["✅ Complete<br/>Explicit human acceptance<br/>Preserve history and evidence"]
    E{"04 · Evolving<br/>requirements?"}
    H["🔄 Change<br/>Evolve the same Feature<br/>Keep prior acceptance"]
    N(["🏁 Ready for the next Feature"])

    A --> S
    A -.-> B
    A -.-> C
    A -.->|Existing project| D
    B -.-> S
    C -.-> S
    D -.-> S
    S --> I
    S -.->|When useful| P
    P -.-> I
    I --> Q
    I -.-> T
    I -.-> R
    T -.-> Q
    R -.-> Q
    Q -->|Gaps remain| V
    V --> Q
    Q -->|Human accepts| F
    F --> E
    E -->|Yes| H
    H --> S
    E -->|No| N

    subgraph Continuity["🔄 Continuity · Anytime"]
        direction LR
        L["📋 List<br/>Discover Features"]
        U["📌 Use<br/>Select a Feature"]
        X["📊 Status<br/>Track progress"]
    end
    U -.->|Continue selected work| I

    classDef direction fill:#ede9fe,stroke:#8b5cf6,color:#312e81;
    classDef main fill:#dbeafe,stroke:#3b82f6,color:#1e3a8a;
    classDef optional fill:#f1f5f9,stroke:#64748b,color:#334155,stroke-dasharray:5 4;
    classDef observation fill:#ccfbf1,stroke:#0d9488,color:#134e4a,stroke-dasharray:5 4;
    classDef decision fill:#fef3c7,stroke:#d97706,color:#78350f;
    classDef accepted fill:#dcfce7,stroke:#16a34a,color:#14532d;
    classDef evolution fill:#ede9fe,stroke:#8b5cf6,color:#312e81;

    class B,C,D direction;
    class S,I main;
    class P,L,U,X optional;
    class T,R observation;
    class Q,V decision;
    class F,N accepted;
    class E,H evolution;
```

**Solid arrows:** the main delivery path and decisions. **Dashed arrows:** optional context, planning, observation and continuity.

You don't need to run every command or manage every Task by hand. The agent can prepare the work, propose useful technical choices and verify the agreed outcome within your scope and host permissions. You review material decisions and explicitly complete the Feature.

| | You stay in control |
| --- | --- |
| 🧭 **Constitution** | The product's vision, principles and constraints. |
| 🧰 **Technology Stack** | Agreed technologies in an independent, editable document. |
| 💬 **Technical decisions** | Useful recommendations, visible trade-offs and explicit choices — not silent installations. |
| 🎯 **Living Features** | Evolve requirements without erasing prior acceptance. |
| 📌 **Progress and evidence** | See what remains and what was actually verified. |

[Explore the methodology →](docs/methodology.md) · [Transparent technical decisions →](docs/opencode.md#transparent-technical-decisions)

<a id="opencode-commands"></a>

## 🧭 OpenCode Commands

**15 commands. One workflow.** Speak naturally or use a command when you want a direct control point.

### 🏗️ Project Management

| Command | When to use it |
| --- | --- |
| `/evospec.constitution` | Define, consult or evolve your product vision and principles. |
| `/evospec.stack` | Define, consult or change the agreed technologies. |
| `/evospec.adopt` | Bring an existing project and its history into EvoSpec. |

### 🎯 Feature Development

| Command | When to use it |
| --- | --- |
| `/evospec.specify` | Define an outcome and what makes it acceptable. |
| `/evospec.implement` | Build or continue agreed work and verify it. |
| `/evospec.complete` | Explicitly accept and complete the selected Feature. |
| `/evospec.clarify` | Resolve a material ambiguity when needed. |
| `/evospec.plan` | Organize the work when planning adds value. |
| `/evospec.review` | Inspect requirements, progress and evidence without making changes. |
| `/evospec.test` | Exercise existing behavior without changing the product or workflow records. |
| `/evospec.converge` | Correct evidenced gaps within scope and recheck them. |

### 🔄 Continuity

| Command | When to use it |
| --- | --- |
| `/evospec.list` | See existing Features. |
| `/evospec.status` | Check progress, evidence and blockers. |
| `/evospec.use` | Select an existing Feature. |
| `/evospec.change` | Evolve the agreed scope while preserving history. |

[Complete command reference →](docs/opencode.md#current-composed-integration)

<a id="evospec-cli"></a>

## 🛠️ EvoSpec CLI

| Command | What it does |
| --- | --- |
| `evospec --help` | Discover available commands. |
| `evospec version` | Check the installed version. |
| `evospec doctor` | Diagnose runtime and integration without writing. |
| `evospec status` | Read current project status. |
| `evospec integrate opencode` | Connect the current project. |
| `evospec integrate --refresh` | Refresh an existing integration. |
| `evospec integrate list` | List explicitly enrolled projects. |
| `evospec update` | View runtime update guidance. |

[Full CLI reference →](docs/standalone-cli.md)

## 🗑️ Uninstall

Disconnect each project first, then uninstall the runtime once projects are disconnected or bound to another working runtime.

```sh
evospec integrate opencode --remove
uv tool uninstall evospec
```

Your specifications and unrelated files are preserved. [Removal guide →](docs/standalone-cli.md#update-or-uninstall)

## 📚 Documentation

| | Start here |
| --- | --- |
| ⚡ **Runtime setup and removal** | [Runtime setup and CLI](docs/standalone-cli.md) |
| 🎯 **Use EvoSpec** | [OpenCode workflow and commands](docs/opencode.md) · [Methodology](docs/methodology.md) |
| 🧭 **Product and technical choices** | [Constitution](docs/opencode.md#project-constitution) · [Technology Stack](docs/opencode.md#technology-stack) |
| 🧩 **Architecture** | [Core and persistence](docs/architecture.md) · [Agent protocol](docs/agent-protocol.md) |
| 🛡️ **Security** | [Report a security issue](SECURITY.md) |
| 🧑‍💻 **Contribute** | [Repository instructions](AGENTS.md) · [Roadmap](ROADMAP.md) |
| 📦 **Releases** | [Latest stable release](https://github.com/Edulynch/OpenCode-EvoSpec/releases/latest) · [Changelog](CHANGELOG.md) · [Release evidence](docs/release-readiness.md) |

## ⚖️ Use and Responsibility

EvoSpec is a local specification and continuity framework, not a sandbox or an agent orchestrator. OpenCode governs execution permissions. Review material decisions and evidence before accepting work.

The published wheel has hosted Windows/Linux distribution qualification. That does not qualify every native OpenCode workflow or the tag-install route. [Qualification boundaries →](docs/release-readiness.md#product-and-platform-qualification-boundaries)

EvoSpec is provided under the [MIT License](LICENSE), without warranty.
