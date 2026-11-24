# AeroDisk Radar

[![Versão](https://img.shields.io/badge/versão-3.0.0-blue.svg)]()
[![Licença](https://img.shields.io/badge/licença-MIT-green.svg)](LICENSE)
[![Plataforma](https://img.shields.io/badge/plataforma-Windows%2010%2F11-lightgrey.svg)]()
[![Python](https://img.shields.io/badge/Python-3.10%2B-brightgreen.svg)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688.svg)](https://fastapi.tiangolo.com)
[![Ollama](https://img.shields.io/badge/Ollama-Local%20AI-orange.svg)](https://ollama.com)

---

## 🎯 O que é o AeroDisk Radar?

**AeroDisk Radar** é uma ferramenta **avançada de otimização e diagnóstico de armazenamento para Windows**, rodando **100% local** no seu computador. Combina:

- **Limpeza inteligente de RAM** via `EmptyWorkingSet` nativa (Win32 API) — libera memória sem fechar programas
- **Radar de Armazenamento Ultra-Rápido** (multi-threaded `os.scandir`) — escaneia discos em segundos com cache inteligente
- **Assistente de Recomendações (Traffic-Light Advisor)** — classifica itens em **Verde (seguro)**, **Amarelo (atenção)** e **Vermelho (risco crítico)**
- **Migração Segura SSD C: → HDD D:** com *Directory Junctions* atômicas — move pastas pesadas (IA, caches, jogos) mantendo os caminhos originais funcionando
- **Diagnóstico Local com IA (Ollama)** — explica riscos, encontra duplicatas gigantes (>500 MB) e diagnostica lentidão via LLM local
- **Piloto Automático de RAM** — monitora a cada 10s e alivia memória automaticamente acima de 85%
- **Modo Turbo** — alterna plano de energia para "Alto Desempenho" e pausa serviços de indexação (WSearch, SysMain)
- **Agendamento Semanal** — limpeza automática só de itens "Verdes" via Task Scheduler do Windows

> **Privacidade Total:** Nenhum dado sai do seu PC. Zero telemetria, zero nuvem, zero contas. Tudo roda local via FastAPI + interface WebView2/navegador.

---

## ⚡ Principais Funcionalidades

| Módulo | Descrição |
|--------|-----------|
| **🧠 RAM Auto-Pilot** | Watchdog silencioso (10s) → `EmptyWorkingSet` nativo em processos inativos (protege IA/Ollama, Docker, VS Code, navegadores, jogo em foreground). Log persistente de quanto liberou. |
| **💾 Storage Radar** | Scanner assíncrono multi-thread (até 12 workers) com cache de árvore completa. Filtros: **Gigantes (>1 GB)**, **Esquecidos (>60 dias)**, **Projetos Dev** (node_modules, .next, venv), **Modelos IA/Jogos**. Bolhas interativas (D3.js) com drill-down. |
| **🤖 Traffic-Light Advisor** | Varredura C: e D: → cards coloridos: **Verde** = duplicatas BLAKE2b, installers antigos (>15d), caches reconstruíveis; **Amarelo** = pastas >500 MB sem uso >60d + build caches inativos >30d; **Vermelho** = projetos dev, `.ollama`, `huggingface`, jogos, pastas do Windows — com botão **1-clique "Migrar para D:"** (junction atômica + restore point). |
| **🔍 Diagnóstico IA Local** | Cliente Ollama (`keep_alive=2m`) com fallback heurístico. 3 features: **Auditor de Bolha** (explica risco), **Scanner de Duplicatas Gigantes** (head+tail 64 KB BLAKE2b), **Raio-X de Lentidão** (processos suspeitos + alívio 1-clique). |
| **🧹 Limpeza Avançada** | 6 categorias seguras: %TEMP%, Windows Temp, Thumbnails/IconCache, Logs/Crash Dumps antigos, GPU Shader Caches (NVIDIA/AMD/Intel), Lixeira (SHEmptyRecycleBinW). **Dry-Run** obrigatório antes de executar. Ponto de restauração automático. |
| **🚀 Turbo Mode** | `powercfg /setactive` Alto Desempenho + `net stop WSearch SysMain`. Restaura plano anterior e serviços ao desativar. Requer Admin. |
| **📅 Agendamento Semanal** | Cria Task Scheduler `AeroDiskRadar_WeeklyGreenClean` → roda headless (`--weekly-green-clean`): scan Advisor → deleta só Verdes (Recycle Bin) + RAM trim + métricas Antes/Depois. |
| **📊 Métricas Antes/Depois** | Baseline persistente: SSD C: livre, RAM disponível, boot time, apps de inicialização. Delta automático a cada limpeza. |
| **🛡️ Escudos Permanentes** | **NUNCA** toca: Ollama/Docker/WSL (`ollama.exe`, `vmmem`, `docker desktop.exe`), Dev (`code.exe`, `node.exe`, `python.exe`, `git.exe`), Windows Core (`explorer.exe`, `lsass.exe`, `dwm.exe`), navegadores, sua whitelist customizada. |
| **🖥️ Interface Desktop** | PyWebView2 (Edge Chromium) — janela nativa 1360×860, **fechar 'X' esconde na System Tray** (mantém RAM Auto-Pilot ativo). Menu Tray: Abrir, Aliviar RAM Agora, Piloto Automático (toggle), Sair Completo (restaura Turbo). |
| **📦 Executável Standalone** | `pyinstaller --onefile --noconsole` → `AeroDiskRadar.exe` (~27 MB) + instalador Inno Setup (`.iss`) para distribuição comercial. |

---

## 🏗️ Arquitetura do Projeto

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
│   └── aerodisk.ico            # Ícone da bandeja/janela
├── backend/
│   ├── __init__.py
│   ├── main.py                 # FastAPI app + endpoints REST + Win32 bindings
│   ├── config.py               # (implícito em main.py: paths, whitelists, shields)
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

### Opção A — Executável Standalone (Usuário Final)
1. Baixe o `AeroDiskRadar.exe` (ou rode o instalador `.msi`/`Setup.exe`)
2. Dê duplo clique — abre na System Tray + janela WebView2
3. (Opcional) Crie atalho na Inicialização do Windows com `--minimized` para rodar silencioso no boot

### Opção B — Desenvolvimento (Código Fonte)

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

---

## 🖥️ Como Usar (Guia Rápido)

### 1. **Dashboard Inicial** — Telemetria em tempo real
- CPU, RAM, Discos (C:, D:, etc.) com % uso e espaço livre
- Status do Turbo Mode, RAM Auto-Pilot, Ollama
- Downloads ativos detectados (protege navegadores)

### 2. **Dar Geral (Limpeza Completa)** — Botão principal
- **Dry-Run** (simulação): mostra o que seria limpo sem apagar nada
- **Executar**: cria Ponto de Restauração → limpa RAM (EmptyWorkingSet) → limpa Junk seguro → (opcional) caches dev órfãos → (opcional) Turbo Mode
- Relatório final: MB/GB liberados, processos trimmados, arquivos removidos, breakdown por categoria

### 3. **Storage Radar (Análise de Disco)**
- Selecione drive (C: ou D:) → **Escanear**
- Filtros: **Todos**, **Gigantes (>1 GB)**, **Esquecidos (>60 dias)**, **Projetos Dev**, **IA/Jogos**
- Bolhas D3.js interativas: clique → drill-down; hover → detalhes (tamanho, último acesso, escudo)
- Botão **Abrir no Explorer** ou **Excluir (Lixeira / Permanente)** com confirmação

### 4. **Assistente (Traffic-Light Advisor)**
- **Escanear C: e D:** → cards coloridos:
  - 🟢 **Verde** = seguro excluir / melhor opção mover para D: (duplicatas, installers velhos, caches)
  - 🟡 **Amarelo** = atenção: >60 dias sem uso OU build cache inativo >30d
  - 🔴 **Vermelho** = risco crítico: projetos dev, modelos IA, jogos, pastas Windows
- **Ações 1-clique**: `Excluir (Lixeira)`, `Migrar para D:` (cria junction atômica + restore point), `Abrir no Explorer`
- **Limpar Tudo Verde** / **Melhores Opções SSD C:** — execução em lote com Dry-Run obrigatório

### 5. **IA Local (Ollama)**
- **Status**: online/offline, modelo selecionado, keep_alive=2m
- **Auditar Bolha**: selecione uma pasta no Radar → "Explicar com IA" → recebe risco, sugestão, comando seguro
- **Duplicatas Gigantes**: scan >500 MB → hash BLAKE2b head+tail 64 KB → grupos idênticos → delete seletivo
- **Raio-X de Lentidão**: diagnostica processos suspeitos (fora whitelists) → alívio 1-clique seguro

### 6. **Piloto Automático RAM (>85%)**
- Toggle no menu Tray ou Dashboard
- Monitora a cada 10s, cooldown 5 min anti-thrashing
- Log persistente: horário, RAM antes/depois, MB liberados, processos trimmados

### 7. **Modo Turbo (Alto Desempenho)**
- Requer Admin
- Ativa: Plano "Alto Desempenho" + pausa WSearch (indexação) e SysMain (Superfetch)
- Restaura automaticamente ao desligar ou ao sair do app (menu Tray → Sair Completamente)

### 8. **Agendamento Semanal**
- Ative "Agendamento Semanal" → cria Task `AeroDiskRadar_WeeklyGreenClean`
- Roda silencioso: só itens Verdes → Lixeira + RAM trim + métricas

### 9. **Histórico & Desfazer**
- `history_log.json` → últimas 100 ações (excluir, migrar)
- **Desfazer Último**: restaura da Lixeira (COM Shell) ou reverte Junction (move de volta para C:)
- **Abrir Lixeira**: botão direto no histórico

### 10. **Gerenciador de Inicialização**
- Lista HKCU e HKLM `Run` entries
- Toggle on/off com backup reversível (chave `AeroDiskRadar_Startup_Backup`)
- Contagem de apps habilitados nas métricas Antes/Depois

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
    "timestamp": "23/11/2026 14:30:00",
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

**Feito com ❤️ para usuários Windows que querem controle total sobre RAM, disco e privacidade — sem nuvem, sem mensalidade, sem telemetria.**

> **AeroDisk Radar** — Seu SSD agradece. Sua RAM respira. Seus dados ficam seus.