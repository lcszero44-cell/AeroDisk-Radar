<p align="center">
  <img src="assets/banner.svg" alt="AeroDisk Radar — Otimizador Windows Avançado com IA Local" width="100%" />
</p>

<p align="center">
  <a href="https://github.com/lcszero44-cell/AeroDisk-Radar/releases"><img src="https://img.shields.io/github/v/release/lcszero44-cell/AeroDisk-Radar?style=for-the-badge&label=Release&color=22c55e&logo=github" alt="Release"></a>
  <a href="https://github.com/lcszero44-cell/AeroDisk-Radar/blob/main/LICENSE"><img src="https://img.shields.io/github/license/lcszero44-cell/AeroDisk-Radar?style=for-the-badge&color=16a34a" alt="License"></a>
  <a href="https://github.com/lcszero44-cell/AeroDisk-Radar/stargazers"><img src="https://img.shields.io/github/stars/lcszero44-cell/AeroDisk-Radar?style=for-the-badge&color=3b82f6&logo=github" alt="Stars"></a>
  <a href="https://github.com/lcszero44-cell/AeroDisk-Radar/issues"><img src="https://img.shields.io/github/issues/lcszero44-cell/AeroDisk-Radar?style=for-the-badge&color=fbbf24&logo=github" alt="Issues"></a>
  <br/>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/Python-3.10%2B-22c55e?style=for-the-badge&logo=python&logoColor=white" alt="Python"></a>
  <a href="https://fastapi.tiangolo.com/"><img src="https://img.shields.io/badge/FastAPI-0.115%2B-3b82f6?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI"></a>
  <a href="https://ollama.com/"><img src="https://img.shields.io/badge/Ollama-Local%20AI-a855f7?style=for-the-badge&logo=ollama&logoColor=white" alt="Ollama"></a>
  <a href="https://learn.microsoft.com/en-us/windows/win32/"><img src="https://img.shields.io/badge/Win32%20API-Native-fbbf24?style=for-the-badge&logo=windows&logoColor=white" alt="Win32 API"></a>
  <a href="https://github.com/lcszero44-cell/AeroDisk-Radar"><img src="https://img.shields.io/badge/Platform-Windows%2010%2F11-22d3ee?style=for-the-badge&logo=windows&logoColor=white" alt="Platform"></a>
  <a href="https://github.com/lcszero44-cell/AeroDisk-Radar"><img src="https://img.shields.io/badge/Mode-100%25%20Local%20Only-22c55e?style=for-the-badge&logo=shield&logoColor=white" alt="100% Local"></a>
</p>

---

## 🎯 O que é o AeroDisk Radar?

**AeroDisk Radar** é uma ferramenta **avançada de otimização e diagnóstico de armazenamento para Windows**, rodando **100% local** no seu computador. Combina:

- **Limpeza inteligente de RAM** via `EmptyWorkingSet` nativa (Win32 API) — libera memória sem fechar programas
- **Radar de Armazenamento Ultra-Rápido** (multi-threaded `os.scandir`) — escaneia discos em segundos com cache inteligente
- **Assistente de Recomendações (Traffic-Light Advisor)** — classifica itens em **Verde (seguro)**, **Amarelo (atenção)** e **Vermelho (risco crítico)**
- **Migração Segura SSD C: → HDD D:** com *Directory Junctions* atômicas — move pastas pesadas (IA, caches, jogos) mantendo os caminhos originais funcionando
- **Diagnóstico Local com IA (Ollama)** — explica riscos, encontra duplicatas gigantes (>500 MB) e diagnostica lentidão via LLM local
- **Piloto Automático de RAM** — monitora a cada 10s e alivia memória automaticamente acima de 85%
- **Modo Jogo 1-Clique & Boost Automático de CPU** — fecha processos ociosos, purga Standby List, ativa plano Alto Desempenho (`powercfg`, reversível ao desativar) e eleva automaticamente jogos/emuladores (`gta5.exe`, `pcsx2-qt.exe`, `t6mp.exe`, etc.) para `HIGH_PRIORITY_CLASS`
- **Blindagem Gamer & IA (C:, D: e HD Externo E:)** — hard-block real contra exclusão/movimentação de modelos locais (`.ollama`, `huggingface`, `E:\IA_Portatil`), jogos PC/PS4, emuladores, mods e saves (sem fallback silencioso para exclusão permanente)
- **Limpeza Completa de Shaders AMD/DirectX** — limpa com segurança `D3DSCache`, `AMD\DxCache`, `AMD\GLCache` e `AMD\VkCache` (ideal para GPUs Radeon e emuladores)
- **Modo Turbo** — alterna plano de energia para "Alto Desempenho" e pausa serviços de indexação (WSearch, SysMain)
- **Agendamento Semanal** — limpeza automática só de itens "Verdes" via Task Scheduler do Windows

> **Privacidade Total:** Nenhum dado sai do seu PC. Zero telemetria, zero nuvem, zero contas. Tudo roda local via FastAPI + interface WebView2/navegador.

---

## 🏗️ Arquitetura do Sistema

```mermaid
flowchart TB
    subgraph UI["🖥️ Interface Desktop"]
        TRAY[("System Tray<br/>pystray + pywebview")]
        WEBVIEW[["WebView2 / Navegador<br/>SPA Dashboard :8765"]]
        D3[["D3.js v7<br/>Bolhas Interativas Storage Radar"]]
    end
    
    subgraph API["🌐 Backend FastAPI (127.0.0.1:8765)"]
        REST[["REST Endpoints<br/>/api/*"]]
        WS[["WebSocket / Socket.io<br/>Tempo Real"]]
        SCHED[["Scheduler APScheduler<br/>Tarefas Agendadas"]]
    end
    
    subgraph CORE["⚙️ Núcleo de Otimização"]
        RAM[["RAM Auto-Pilot Watchdog<br/>EmptyWorkingSet Win32<br/>Threshold 85% • Cooldown 5min"]]
        STORAGE[["Storage Radar Scanner<br/>os.scandir Multi-thread (12 workers)<br/>Cache Árvore + Filtros"]]
        ADVISOR[["Traffic-Light Advisor<br/>Verde/Amarelo/Vermelho<br/>BLAKE2b Dup Scanner"]]
        JUNCTION[["Junction Engine<br/>move_folder_atomic + Junction<br/>Restore Point Auto"]]
        CLEANER[["Advanced Cleaner<br/>6 Categorias Seguras<br/>Dry-Run + Recycle Bin"]]
        TURBO[["Turbo Mode Controller<br/>powercfg + net stop services<br/>Restaura Auto"]]
        STARTUP[["Startup Manager<br/>HKCU/HKLM Run Keys<br/>Backup Reversível"]]
        DEV_CACHE[["Dev Cache Cleaner<br/>node_modules/.next/venv/__pycache__<br/>Órfãos + Tamanho"]]
    end
    
    subgraph AI["🤖 IA Local (Ollama)"]
        OLLAMA[["Ollama Client HTTP<br/>keep_alive=2m<br/>Modelos: Qwen/Llama/Gemma/Phi"]]
        BUBBLE[["Bubble Auditor<br/>Explica Risco da Pasta"]]
        DUP[["Duplicate Scanner<br/>Head+Tail 64KB BLAKE2b<br/>>500MB"]]
        XRAY[["Bottleneck X-Ray<br/>Processos Suspeitos<br/>Alívio 1-Clique"]]
    end
    
    subgraph SYSTEM["🔧 Windows Internals"]
        KERNEL32[("kernel32.dll<br/>EmptyWorkingSet<br/>CreateJunction")]
        PSAPI[("psapi.dll<br/>Process Memory Info")]
        POWERCFG[("powercfg.exe<br/>Planos de Energia")]
        SCM[("SCM<br/>WSearch, SysMain")]
        TASKSCHED[("Task Scheduler COM<br/>WeeklyGreenClean")]
        SHELL[("Shell.Application<br/>SHEmptyRecycleBinW<br/>Undo Delete")]
        VSS[("VSSAPI<br/>CreateRestorePoint")]
    end
    
    TRAY --> WEBVIEW
    WEBVIEW --> D3
    WEBVIEW --> REST & WS
    REST --> RAM & STORAGE & ADVISOR & JUNCTION & CLEANER & TURBO & STARTUP & DEV_CACHE
    WS --> RAM & STORAGE & ADVISOR
    SCHED --> CLEANER & RAM
    ADVISOR --> BUBBLE & DUP & XRAY
    BUBBLE & DUP & XRAY --> OLLAMA
    RAM --> KERNEL32 & PSAPI
    STORAGE --> KERNEL32
    JUNCTION --> KERNEL32 & VSS
    CLEANER --> SHELL & KERNEL32
    TURBO --> POWERCFG & SCM
    STARTUP --> KERNEL32
    SCHED --> TASKSCHED
    
    classDef ui fill:#0a0f1a,stroke:#22c55e,stroke-width:2px,color:#fff
    classDef api fill:#111827,stroke:#3b82f6,stroke-width:2px,color:#fff
    classDef core fill:#0f172a,stroke:#fbbf24,stroke-width:2px,color:#fff
    classDef ai fill:#1e1b4b,stroke:#a855f7,stroke-width:2px,color:#fff
    classDef sys fill:#050a14,stroke:#ef4444,stroke-width:2px,color:#fff
    
    class TRAY,WEBVIEW,D3 ui
    class REST,WS,SCHED api
    class RAM,STORAGE,ADVISOR,JUNCTION,CLEANER,TURBO,STARTUP,DEV_CACHE core
    class OLLAMA,BUBBLE,DUP,XRAY ai
    class KERNEL32,PSAPI,POWERCFG,SCM,TASKSCHED,SHELL,VSS sys
```

---

## ⚡ Principais Funcionalidades

<details open>
<summary><strong>🧠 RAM Auto-Pilot Watchdog</strong></summary>

| Parâmetro | Valor | Descrição |
|-----------|-------|-----------|
| **Intervalo** | 10 segundos | Verificação periódica de uso de RAM |
| **Threshold** | 85% (configurável) | Dispara limpeza acima deste limite |
| **Cooldown** | 5 minutos | Anti-thrashing entre limpezas |
| **Método** | `EmptyWorkingSet` (Win32) | Libera working set sem fechar processo |
| **Escudos** | Ollama, Docker, WSL, VS Code, Navegadores, Python, Node, Git, Windows Core + Whitelist | Processos **nunca** tocados |
| **Log** | Persistente JSON | Horário, RAM antes/depois, MB liberados, PIDs trimmados |

</details>

<details open>
<summary><strong>💾 Storage Radar Ultra-Rápido</strong></summary>

- **Scanner assíncrono multi-thread** — até 12 workers paralelos com `os.scandir`
- **Cache de árvore completa** — reescaneio incremental em milissegundos
- **Filtros inteligentes:**
  - 🔴 **Gigantes** (>1 GB)
  - 🟡 **Esquecidos** (>60 dias sem acesso)
  - 🟣 **Projetos Dev** (node_modules, .next, .venv, __pycache__, target, dist, build)
  - 🟠 **Modelos IA/Jogos** (.ollama, huggingface, steamapps, EpicGames)
- **Visualização D3.js v7** — Bolhas interativas com drill-down, hover com detalhes (tamanho, último acesso, escudo ativo)
- **Ações 1-clique:** Abrir no Explorer, Excluir (Lixeira/Permanente), Migrar para D:

</details>

<details>
<summary><strong>🤖 Traffic-Light Advisor (Recomendações Inteligentes)</strong></summary>

| Cor | Critério | Ação Recomendada |
|-----|----------|------------------|
| 🟢 **Verde** | Duplicatas BLAKE2b idênticas, installers >15 dias, caches reconstruíveis (thumbnails, iconcache, shader cache) | **Excluir (Lixeira)** ou **Migrar para D:** |
| 🟡 **Amarelo** | Pastas >500 MB sem uso >60 dias, build caches inativos >30 dias | **Revisar** → Migrar ou Excluir |
| 🔴 **Vermelho** | Projetos dev ativos, `.ollama`, `huggingface`, jogos, pastas Windows, whitelist usuário | **NUNCA TOCAR** — apenas "Abrir no Explorer" |

- **Varredura simultânea C: e D:**
- **Cards coloridos** com tamanho, última modificação, badge de escudo
- **Botões de lote:** "Limpar Tudo Verde", "Melhores Opções SSD C:" (com Dry-Run obrigatório)

</details>

<details>
<summary><strong>🔍 Diagnóstico IA Local (Ollama)</strong></summary>

| Feature | Descrição |
|---------|-----------|
| **Auditor de Bolha** | Selecione pasta no Radar → "Explicar com IA" → recebe: risco, sugestão, comando seguro |
| **Scanner Duplicatas Gigantes** | Scan >500 MB → Hash BLAKE2b (head+tail 64 KB) → Grupos idênticos → Delete seletivo |
| **Raio-X de Lentidão** | Lista processos suspeitos (fora whitelists, alto CPU/RAM/disk) → Alívio 1-clique seguro |

- **Cliente Ollama nativo** com `keep_alive=2m` (modelo quente)
- **Auto-seleção de modelo** (qwen2.5, llama3.2, gemma2, phi3, mistral)
- **Fallback heurístico** se Ollama offline

</details>

<details>
<summary><strong>🧹 Limpeza Avançada (6 Categorias Seguras)</strong></summary>

| Categoria | O que Limpa | Método |
|-----------|-------------|--------|
| **%TEMP% / Windows Temp** | Arquivos temporários de usuário e sistema | `send2trash` (Lixeira) |
| **Thumbnails / IconCache** | `thumbcache_*.db`, `iconcache.db` | Reconstruídos automaticamente pelo Windows |
| **Logs / Crash Dumps** | `*.log`, `*.dmp`, `*.wer` > 7 dias | Lixeira |
| **GPU Shader Caches** | DirectX (`D3DSCache`), NVIDIA (`DXCache`/`NV_Cache`), AMD (`DxCache`, `GLCache`, `VkCache`), Intel | Remoção segura (pula arquivos em uso) — reconstruídos no próximo uso |
| **Lixeira** | Esvaziamento controlado | `SHEmptyRecycleBinW` (Shell API) |
| **Caches Dev Órfãos** | `node_modules`, `.next`, `venv`, `__pycache__`, `target`, `dist` de pastas sem `package.json`/`.git` | Detecção de órfão + Lixeira |

- **Dry-Run obrigatório** antes de qualquer execução real
- **Ponto de restauração automático** (VSSAPI) antes de limpar
- **Relatório final:** MB/GB liberados, arquivos removidos, breakdown por categoria

</details>

<details open>
<summary><strong>🎮 Modo Jogo 1-Clique & Boost Automático de CPU</strong></summary>

- **1-Clique Reversível:** Fecha processos ociosos em segundo plano (`KNOWN_BACKGROUND_IDLE_TARGETS`, preservando janelas visíveis e escudos), purga a Standby List via `NtSetSystemInformation` e ativa o plano **Alto Desempenho** (`powercfg`), restaurando o plano anterior/Equilibrado ao desativar.
- **Boost Automático de Prioridade de CPU:** Monitor leve em segundo plano detecta jogos e emuladores protegidos (`gta5.exe`, `pcsx2-qt.exe`, `t6mp.exe`, `farcry3.exe`, etc.), eleva sua prioridade para `HIGH_PRIORITY_CLASS` e rebaixa processos ociosos para `BELOW_NORMAL_PRIORITY_CLASS`.
- **Shaders AMD (DX + OpenGL + Vulkan):** Suporte completo à limpeza segura de `D3DSCache`, `AMD\DxCache`, `AMD\GLCache` e `AMD\VkCache` para reduzir engasgos em GPUs Radeon e emuladores como PCSX2.

</details>

<details>
<summary><strong>🚀 Turbo Mode (Alto Desempenho)</strong></summary>

- **Ativa:** Plano de energia "Alto Desempenho" (`powercfg /setactive`)
- **Pausa serviços:** `WSearch` (Windows Search) + `SysMain` (Superfetch/Prefetch)
- **Restauração automática:** Ao desativar Turbo ou ao sair do app (menu Tray → "Sair Completamente")
- **Requer Admin** — UAC prompt na ativação
- **Persiste estado** em `aerodisk_config.json` (plano anterior, serviços parados)

</details>

<details>
<summary><strong>📅 Agendamento Semanal Automatizado</strong></summary>

- Cria Task Scheduler: `AeroDiskRadar_WeeklyGreenClean`
- Executa **headless** (`--weekly-green-clean`):
  1. Scan Advisor completo (C: + D:)
  2. Deleta **apenas itens Verdes** → Lixeira
  3. RAM Trim (`EmptyWorkingSet`)
  4. Registra métricas Antes/Depois (SSD livre, RAM disponível, apps startup)
- Silencioso, sem interface, logs em `history_log.json`

</details>

<details>
<summary><strong>📊 Métricas Antes/Depois (Baseline Persistente)</strong></summary>

| Métrica | Capturada |
|---------|-----------|
| **SSD C: Livre** | GB disponíveis |
| **RAM Disponível** | GB livres |
| **Boot Time** | Segundos (via WMI) |
| **Apps Inicialização** | Contagem habilitadas (HKCU/HKLM Run) |
| **Delta Automático** | Comparação a cada limpeza/agendamento |

</details>

<details>
<summary><strong>🛡️ Escudos Permanentes (NUNCA Tocados)</strong></summary>

| Categoria | Processos Protegidos |
|-----------|---------------------|
| **IA / Containers** | `ollama.exe`, `vmmem`, `docker desktop.exe`, `com.docker.backend.exe` |
| **Desenvolvimento** | `code.exe`, `node.exe`, `python.exe`, `git.exe`, `pnpm.exe`, `npm.exe` |
| **Windows Core** | `explorer.exe`, `lsass.exe`, `csrss.exe`, `dwm.exe`, `winlogon.exe`, `services.exe` |
| **Navegadores** | `chrome.exe`, `msedge.exe`, `firefox.exe`, `brave.exe`, `opera.exe` |
| **Jogos / Emuladores / Saves** | `gta5.exe`, `pcsx2-qt.exe`, `t6mp.exe`, `farcry3.exe` + Blindagem de pastas em `D:\` e HD externo `E:\` (`E:\IA_Portatil`, `jogos ps4`, `Jogos`, `steam`, `Rockstar Games`, `Goldberg`, `PCSX2`) |

> Configure sua **Whitelist** em Configurações → adiciona proteção extra para seus apps críticos.

</details>

<details>
<summary><strong>🖥️ Interface Desktop (PyWebView2 + System Tray)</strong></summary>

- **Janela nativa** 1360×860 via WebView2 (Edge Chromium)
- **Fechar 'X' = Esconde na System Tray** (mantém RAM Auto-Pilot ativo em background)
- **Menu Tray:** Abrir Dashboard, Aliviar RAM Agora, Piloto Automático (Toggle), Sair Completamente (restaura Turbo + para watchdog)
- **SPA Dashboard:** Tailwind CSS + D3.js bolhas, glassmorphism, neon accents, dark mode nativo

</details>

<details>
<summary><strong>📦 Executável Standalone & Instalador Comercial</strong></summary>

```bash
# Build rápido (PyInstaller --onefile --noconsole)
.\build.bat
# → AeroDiskRadar.exe (~27 MB)

# Build + Instalador Inno Setup
.\build_installer.bat
# → Setup.exe instalador completo

# Pipeline comercial (versionamento, ícone, assinatura)
.\gerar_instalador_comercial.bat
```

</details>

---

## 🏗️ Estrutura do Projeto

```
OptimizerPro/
├── AeroDiskRadar.exe           # Executável compilado (PyInstaller --onefile)
├── launcher.py                 # Entry point: system tray + FastAPI/Uvicorn + WebView2
├── generate_icon.py            # Gera ícone .ico radar (fallback programático)
├── installer.iss               # Script Inno Setup (instalador comercial)
├── build.bat / build_installer.bat / gerar_instalador_comercial.bat
├── setup_e_compilar.bat        # Compilação completa automatizada
├── requirements.txt            # Dependências Python
├── aerodisk_config.json        # Config runtime (whitelist, turbo, RAM autopilot)
├── nexus_config.json           # Legacy config (migração automática)
├── history_log.json            # Log de deleções/migrações (undo 1-clique)
├── .gitignore
├── assets/
│   ├── aerodisk.ico            # Ícone da bandeja/janela
│   └── banner.svg              # Banner 3D Hero (este arquivo)
├── backend/
│   ├── __init__.py
│   ├── main.py                 # FastAPI app + endpoints REST + Win32 bindings
│   ├── advisor.py              # Traffic-Light Advisor (Green/Yellow/Red)
│   ├── ai_diagnostics.py       # Ollama client + Duplicate Scanner + Bottleneck X-Ray
│   ├── kernel_storage.py       # Junctions atômicas, restore points, WSL move, SSD trim
│   └── system_extras.py        # RAM Auto-Pilot Watchdog, Startup Manager, Dev Caches Cleaner
├── frontend/
│   ├── index.html              # SPA Dashboard (Tailwind + D3.js bolhas)
│   ├── app.js                  # Lógica principal: state, routing, API calls, D3 render
│   ├── style.css               # Design system dark, glassmorphism, neon accents
│   └── d3.v7.min.js            # D3.js v7 local (offline)
└── dist/                       # Build do frontend (gerado pelo launcher se necessário)
```

---

## 📦 Pré-requisitos do Sistema

| Item | Versão Mínima | Como Verificar | Download |
|------|---------------|----------------|----------|
| **Windows** | 10 (1909+) / 11 | `winver` | — |
| **Python** | 3.10+ (para dev) | `python --version` | [python.org](https://python.org/downloads) |
| **WebView2 Runtime** | Evergreen | Instalado com Edge/Office | [Microsoft](https://developer.microsoft.com/microsoft-edge/webview2/) |
| **Ollama** (opcional, IA local) | Latest + modelo | `ollama list` | [ollama.com](https://ollama.com/download) |
| **Admin Rights** | Para Turbo Mode, WSearch/SysMain, Junctions | — | — |

> **Modelos Ollama recomendados:** `llama3.2`, `qwen2.5`, `qwen3`, `gemma2`, `phi3`, `mistral`. O app auto-seleciona o melhor disponível.

**Instalar modelo recomendado:**
```powershell
ollama pull qwen2.5:7b
# ou
ollama pull llama3.2:3b
```

---

## 🚀 Instalação e Execução

<details>
<summary><strong>📦 Opção A — Executável Standalone (Usuário Final)</strong></summary>

1. Baixe o `AeroDiskRadar.exe` (ou rode o instalador `Setup.exe` do Release)
2. Dê duplo clique — abre na System Tray + janela WebView2
3. (Opcional) Crie atalho na Inicialização do Windows com `--minimized` para rodar silencioso no boot
</details>

<details open>
<summary><strong>🛠️ Opção B — Desenvolvimento (Código Fonte)</strong></summary>

```powershell
# 1. Clone o repositório
git clone https://github.com/lcszero44-cell/AeroDisk-Radar.git
cd AeroDisk-Radar

# 2. Crie e ative ambiente virtual
python -m venv .venv
.venv\Scripts\activate

# 3. Instale dependências
python -m pip install --upgrade pip
pip install -r requirements.txt

# 4. (Opcional) Instale Ollama e um modelo local
# ollama pull qwen2.5:7b

# 5. Execute
python launcher.py
# Ou para iniciar minimizado na bandeja (ideal para startup):
python launcher.py --minimized
```

A interface abre em `http://127.0.0.1:8765` (WebView2 nativo ou navegador fallback).
</details>

---

## 🖥️ Como Usar (Guia Rápido)

<details>
<summary><strong>1. Dashboard Inicial — Telemetria em Tempo Real</strong></summary>

- CPU, RAM, Discos (C:, D:, etc.) com % uso e espaço livre
- Status do Turbo Mode, RAM Auto-Pilot, Ollama
- Downloads ativos detectados (protege navegadores)
</details>

<details>
<summary><strong>2. Dar Geral (Limpeza Completa) — Botão Principal</strong></summary>

- **Dry-Run** (simulação): mostra o que seria limpo sem apagar nada
- **Executar**: cria Ponto de Restauração → limpa RAM (EmptyWorkingSet) → limpa Junk seguro → (opcional) caches dev órfãos → (opcional) Turbo Mode
- Relatório final: MB/GB liberados, processos trimmados, arquivos removidos, breakdown por categoria
</details>

<details>
<summary><strong>3. Storage Radar (Análise de Disco)</strong></summary>

- Selecione drive (C: ou D:) → **Escanear**
- Filtros: **Todos**, **Gigantes (>1 GB)**, **Esquecidos (>60 dias)**, **Projetos Dev**, **IA/Jogos**
- Bolhas D3.js interativas: clique → drill-down; hover → detalhes (tamanho, último acesso, escudo)
- Botão **Abrir no Explorer** ou **Excluir (Lixeira / Permanente)** com confirmação
</details>

<details>
<summary><strong>4. Assistente (Traffic-Light Advisor)</strong></summary>

- **Escanear C: e D:** → cards coloridos:
  - 🟢 **Verde** = seguro excluir / melhor opção mover para D: (duplicatas, installers velhos, caches)
  - 🟡 **Amarelo** = atenção: >60 dias sem uso OU build cache inativo >30d
  - 🔴 **Vermelho** = risco crítico: projetos dev, modelos IA, jogos, pastas Windows
- **Ações 1-clique**: `Excluir (Lixeira)`, `Migrar para D:` (cria junction atômica + restore point), `Abrir no Explorer`
- **Limpar Tudo Verde** / **Melhores Opções SSD C:** — execução em lote com Dry-Run obrigatório
</details>

<details>
<summary><strong>5. IA Local (Ollama)</strong></summary>

- **Status**: online/offline, modelo selecionado, keep_alive=2m
- **Auditar Bolha**: selecione uma pasta no Radar → "Explicar com IA" → recebe risco, sugestão, comando seguro
- **Duplicatas Gigantes**: scan >500 MB → hash BLAKE2b head+tail 64 KB → grupos idênticos → delete seletivo
- **Raio-X de Lentidão**: diagnostica processos suspeitos (fora whitelists) → alívio 1-clique seguro
</details>

<details>
<summary><strong>6. Piloto Automático RAM (>85%)</strong></summary>

- Toggle no menu Tray ou Dashboard
- Monitora a cada 10s, cooldown 5 min anti-thrashing
- Log persistente: horário, RAM antes/depois, MB liberados, processos trimmados
</details>

<details>
<summary><strong>7. Modo Turbo (Alto Desempenho)</strong></summary>

- Requer Admin
- Ativa: Plano "Alto Desempenho" + pausa WSearch (indexação) e SysMain (Superfetch)
- Restaura automaticamente ao desligar ou ao sair do app (menu Tray → Sair Completamente)
</details>

<details>
<summary><strong>8. Agendamento Semanal</strong></summary>

- Ative "Agendamento Semanal" → cria Task `AeroDiskRadar_WeeklyGreenClean`
- Roda silencioso: só itens Verdes → Lixeira + RAM trim + métricas
</details>

<details>
<summary><strong>9. Histórico & Desfazer</strong></summary>

- `history_log.json` → últimas 100 ações (excluir, migrar)
- **Desfazer Último**: restaura da Lixeira (COM Shell) ou reverte Junction (move de volta para C:)
- **Abrir Lixeira**: botão direto no histórico
</details>

<details>
<summary><strong>10. Gerenciador de Inicialização</strong></summary>

- Lista HKCU e HKLM `Run` entries
- Toggle on/off com backup reversível (chave `AeroDiskRadar_Startup_Backup`)
- Contagem de apps habilitados nas métricas Antes/Depois
</details>

---

## ⚙️ Configurações Avançadas (`aerodisk_config.json`)

```json
{
  "user_whitelist": ["meuprograma.exe", "outro.exe"],
  "turbo_mode": {
    "active": false,
    "previous_power_guid": "381b4222-f694-41f0-9685-ff5bb260df2e",
    "previous_power_name": "Equilibrado",
    "services_stopped": ["WSearch", "SysMain"]
  },
  "ram_autopilot": {
    "enabled": true,
    "threshold_percent": 85.0
  },
  "last_clean": {
    "timestamp": "24/11/2026 14:30:00",
    "processes_closed_count": 12,
    "ram_freed_gb": 1.2,
    "junk_removed_gb": 0.8
  },
  "metrics_comparison": {
    "baseline": { "ssd_c_free_gb": 45.2, "ram_available_gb": 8.1, "startup_enabled_count": 18 },
    "latest": { "ssd_c_free_gb": 47.5, "ram_available_gb": 9.3, "startup_enabled_count": 15 }
  }
}
```

---

## 🔒 Segurança e Boas Práticas

- **Bind local only**: `127.0.0.1:8765` — não expõe na rede
- **Escudos permanentes**: Ollama, Docker, WSL, VS Code, navegadores, Python, Node, Git, Windows Core **nunca** são tocados
- **Whitelist do usuário**: adicione seus apps críticos em Configurações → Whitelist
- **Dry-Run obrigatório**: toda ação destrutiva simula primeiro
- **Ponto de restauração automático**: antes de qualquer limpeza real
- **Lixeira por padrão**: `send2trash` → recuperável via Histórico → Desfazer
- **Junctions atômicas**: migração para D: usa `move_folder_with_junction_atomic` (transação: move → cria junction → verifica → commit)
- **Sem telemetria**: zero dados saem do PC

---

## 🛠️ Scripts de Build (Desenvolvedores)

```powershell
# Build rápido do executável (PyInstaller --onefile)
.\build.bat

# Build + Instalador Inno Setup (Setup.exe)
.\build_installer.bat

# Pipeline comercial completo (ícone, versionamento, instalador assinado)
.\gerar_instalador_comercial.bat

# Setup + compilação guiada
.\setup_e_compilar.bat
```

**Dependências de build:**
- `pyinstaller>=6.10`
- Inno Setup 6+ (para `.iss`)

---

## 🐛 Solução de Problemas

| Problema | Solução |
|----------|---------|
| "WebView2 não encontrado" | Instale [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) ou use fallback navegador (abre `--app` no Edge/Chrome) |
| Turbo Mode falha | Execute como Administrador; alguns OEMs travam `powercfg` — use plano "Desempenho Máximo" manual |
| Ollama offline | Verifique `ollama serve` rodando; modelo instalado (`ollama list`); firewall local |
| Junction falha (migrar para D:) | Precisa Admin; D: deve ser NTFS; espaço livre > tamanho da pasta; antivírus pode bloquear |
| RAM Auto-Pilot não dispara | Threshold padrão 85%; cooldown 5 min; verifique se `enabled: true` no config |
| Porta 8765 ocupada | `netstat -ano | findstr :8765` → mate o PID; ou app detecta instância existente e restaura janela |
| Executável não abre | `.\AeroDiskRadar.exe --minimized` para diagnóstico; verifique antivírus (false positive PyInstaller) |

---

## 📄 Licença

MIT License — Use, modifique e distribua livremente. Veja [LICENSE](LICENSE).

---

## 🤝 Contribuição

1. Fork o projeto
2. Crie branch: `git checkout -b feature/minha-feature`
3. Commit: `git commit -m 'feat: minha feature incrível'`
4. Push: `git push origin feature/minha-feature`
5. Abra Pull Request

---

## 📞 Suporte & Comunidade

- **Issues**: [GitHub Issues](https://github.com/lcszero44-cell/AeroDisk-Radar/issues) — Bugs, sugestões, dúvidas
- **Discussões**: [GitHub Discussions](https://github.com/lcszero44-cell/AeroDisk-Radar/discussions) — Dicas, casos de uso, configs

---

## 🏷️ Tecnologias Utilizadas

| Camada | Tecnologias |
|--------|-------------|
| **Backend** | Python 3.10+, FastAPI, Uvicorn, psutil, pywin32, ctypes (Win32 API), send2trash |
| **IA Local** | Ollama HTTP API (`/api/generate`, `/api/tags`), `keep_alive=2m`, modelos Llama/Qwen/Gemma/Phi/Mistral |
| **Armazenamento** | `os.scandir` multi-threaded, BLAKE2b (hashlib), NTFS Reparse Points (Junctions), Volume Shadow Copy (Restore Points) |
| **Frontend** | HTML5, Tailwind CSS (via CDN), D3.js v7 (bolhas interativas), Vanilla JS (ES Modules) |
| **Desktop** | pywebview (WebView2/Edge Chromium), pystray (System Tray), Pillow (ícone fallback) |
| **Build** | PyInstaller `--onefile --noconsole`, Inno Setup 6 (instalador comercial) |
| **Sistema** | PowerCFG, SC (Services), Task Scheduler (COM), Shell.Application (Recycle Bin Undo) |

---

<p align="center">
  <strong>Feito com ❤️ para usuários Windows que querem controle total sobre RAM, disco e privacidade — sem nuvem, sem mensalidade, sem telemetria.</strong>
</p>

<p align="center">
  <strong>AeroDisk Radar</strong> — Seu SSD agradece. Sua RAM respira. Seus dados ficam seus.
</p>