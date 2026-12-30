/* ============================================================================
   AeroDisk Radar — Interactive Frontend & D3 Physics Engine
   ============================================================================ */

(() => {
  "use strict";

  const API = "";
  const RING_CIRCUMFERENCE = 2 * Math.PI * 33; // r = 33 -> 207.345

  // ---------------------------------------------------------------------------
  // STATE
  // ---------------------------------------------------------------------------
  const state = {
    currentView: "cleaner",
    isCleaning: false,
    turboBusy: false,
    autopilotBusy: false,
    whitelistData: null,
    startupData: null,
    lastBottleneck: null,
    duplicates: {
      latest: null,
      activePoll: null,
    },
    advisor: {
      latest: null,
      activePoll: null,
      filter: "all", // "all" | "green" | "yellow" | "red"
      skippedIds: new Set(),
      queueIndex: 0,
      expanded: false,
    },
    radar: {
      level: "drives", // "drives" | "node"
      currentPath: null,
      history: [],
      filterMode: "all", // "all" | "forgotten" | "giants" | "dev"
      forgottenDays: 30,
      drives: [],
      nodes: [],
      selectedItem: null,
      pendingFocusPath: null,
      simulation: null,
      activeScanPoll: null,
      explodeOrigin: null,
    },
  };

  // ---------------------------------------------------------------------------
  // DOM HELPERS
  // ---------------------------------------------------------------------------
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function showToast(message, type = "info", duration = 3600) {
    const container = $("#toast-container");
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transform = "translateY(8px)";
      el.style.transition = "all 0.25s ease";
      setTimeout(() => el.remove(), 260);
    }, duration);
  }

  function formatBytes(bytes) {
    if (!bytes || bytes <= 0) return "0 MB";
    const gb = bytes / (1024 ** 3);
    if (gb >= 1) return `${gb.toFixed(gb >= 100 ? 1 : 2)} GB`;
    const mb = bytes / (1024 ** 2);
    if (mb >= 1) return `${mb.toFixed(mb >= 100 ? 0 : 1)} MB`;
    const kb = bytes / 1024;
    return `${kb.toFixed(0)} KB`;
  }

  function formatNumber(n) {
    return new Intl.NumberFormat("pt-BR").format(n || 0);
  }

  function formatUptime(sec) {
    const d = Math.floor(sec / 86400);
    const h = Math.floor((sec % 86400) / 3600);
    const m = Math.floor((sec % 3600) / 60);
    if (d > 0) return `Uptime: ${d}d ${h}h ${m}m`;
    return `Uptime: ${h}h ${m}m`;
  }

  function animateValue(el, start, end, duration, formatter) {
    const t0 = performance.now();
    function step(now) {
      const p = Math.min(1, (now - t0) / duration);
      const eased = 1 - Math.pow(1 - p, 3);
      const val = start + (end - start) * eased;
      el.textContent = formatter(val);
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }

  async function apiFetch(path, options = {}) {
    const res = await fetch(`${API}${path}`, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || data.error || `Erro HTTP ${res.status}`);
    }
    return data;
  }

  // ---------------------------------------------------------------------------
  // NAVIGATION
  // ---------------------------------------------------------------------------
  function switchView(viewName) {
    state.currentView = viewName;
    $$(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    $$(".view").forEach((v) => {
      v.classList.toggle("active", v.id === `view-${viewName}`);
    });

    if (viewName === "radar") {
      if (state.radar.level === "drives") {
        loadRadarDrives();
      } else if (state.radar.currentPath) {
        renderRadarBubbles(state.radar.nodes);
      }
    } else if (viewName === "whitelist") {
      loadWhitelist();
    } else if (viewName === "duplicates") {
      loadLatestDuplicates();
    } else if (viewName === "startup") {
      loadStartupItems();
    } else if (viewName === "protools") {
      loadGovernorProcesses();
      loadPeakHistory();
      startGovernorPolling();
    } else if (viewName === "health") {
      loadNotebookHealth();
      loadAdvancedCleanOptions();
      loadDefenderStatus();
      loadRecentDownloads();
      loadProcessAlerts();
    }

    if (viewName !== "protools") {
      stopGovernorPolling();
    }
  }

  // ---------------------------------------------------------------------------
  // TELEMETRY & TURBO MODE
  // ---------------------------------------------------------------------------
  function setRingPercent(circleEl, pct) {
    const clamped = Math.max(0, Math.min(100, pct || 0));
    const offset = RING_CIRCUMFERENCE * (1 - clamped / 100);
    circleEl.style.strokeDashoffset = offset.toFixed(2);
  }

  function updateTurboUI(turbo) {
    if (!turbo) return;
    const toggle = $("#toggle-turbo");
    const card = $("#turbo-card");
    if (!state.turboBusy) {
      toggle.checked = Boolean(turbo.active);
    }
    card.classList.toggle("turbo-active", Boolean(turbo.active));
    $("#turbo-power-plan").textContent = turbo.power_plan_name || "Padrão";

    const wsearch = turbo.services?.WSearch || "unknown";
    const sysmain = turbo.services?.SysMain || "unknown";
    const wsEl = $("#turbo-svc-wsearch");
    const smEl = $("#turbo-svc-sysmain");

    wsEl.textContent = wsearch === "running" ? "Ativo" : "Suspenso";
    wsEl.className = `status-pill ${wsearch === "running" ? "running" : "stopped"}`;

    smEl.textContent = sysmain === "running" ? "Ativo" : "Suspenso";
    smEl.className = `status-pill ${sysmain === "running" ? "running" : "stopped"}`;
  }

  async function pollTelemetry(forceMode = null) {
    try {
      const mode = forceMode || (document.hidden ? "light" : "full");
      const data = await apiFetch(`/api/telemetry?mode=${mode}`);

      // CPU
      const cpuPct = data.cpu?.percent ?? 0;
      setRingPercent($("#ring-cpu"), cpuPct);
      $("#val-cpu").textContent = `${Math.round(cpuPct)}%`;
      $("#sub-cpu").textContent = `${data.cpu.cores_physical}C/${data.cpu.cores_logical}T • ${data.cpu.freq_ghz || "--"} GHz`;
      $("#meta-procs").textContent = `${data.process_count} processos ativos`;

      // RAM
      const ramPct = data.ram?.percent ?? 0;
      setRingPercent($("#ring-ram"), ramPct);
      $("#val-ram").textContent = `${Math.round(ramPct)}%`;
      $("#sub-ram").textContent = `${data.ram.used_gb} / ${data.ram.total_gb} GB`;
      $("#meta-ram-free").textContent = `${data.ram.available_gb} GB disponíveis`;

      // Uptime & Admin Badge (Warn if uptime >= 7 days)
      const uptimeSec = data.uptime_seconds || 0;
      const uptimePill = $("#uptime-pill");
      const uptimeOver7d = uptimeSec >= 7 * 86400;
      uptimePill.textContent = uptimeOver7d ? `⚠️ ${formatUptime(uptimeSec)}` : formatUptime(uptimeSec);
      uptimePill.classList.toggle("uptime-warning", uptimeOver7d);
      uptimePill.title = uptimeOver7d
        ? "Sistema ligado há mais de 7 dias. Recomenda-se um Reinício Completo do Windows (Iniciar > Reiniciar) para limpar o kernel/drivers e contornar a Inicialização Rápida."
        : "Tempo de atividade desde o último reinício completo do Windows";

      const badge = $("#admin-badge");
      const badgeText = $("#admin-badge-text");
      if (data.is_admin) {
        badge.classList.add("elevated");
        badgeText.textContent = "Privilégio: Administrador";
      } else {
        badge.classList.remove("elevated");
        badgeText.textContent = "Modo Padrão (Execute .exe p/ Admin)";
      }

      // Disks C: and D:
      const disks = data.disks || [];
      const diskC = disks.find((d) => d.drive === "C:");
      const diskD = disks.find((d) => d.drive === "D:") || disks.find((d) => d.drive !== "C:");

      if (diskC) {
        $("#val-disk-c").textContent = `${diskC.percent}%`;
        $("#bar-disk-c").style.width = `${diskC.percent}%`;
        $("#bar-disk-c").className = `progress-bar ${diskC.percent > 85 ? "amber" : "cyan"}`;
        $("#sub-disk-c").textContent = `Usado: ${diskC.used_gb} / ${diskC.total_gb} GB`;
        $("#free-disk-c").textContent = `Livre: ${diskC.free_gb} GB`;
      }

      if (diskD) {
        $("#card-disk-d .disk-tag").textContent = `DISCO ${diskD.drive}`;
        $("#val-disk-d").textContent = `${diskD.percent}%`;
        $("#bar-disk-d").style.width = `${diskD.percent}%`;
        $("#bar-disk-d").className = `progress-bar ${diskD.percent > 85 ? "amber" : "emerald"}`;
        $("#sub-disk-d").textContent = `Usado: ${diskD.used_gb} / ${diskD.total_gb} GB`;
        $("#free-disk-d").textContent = `Livre: ${diskD.free_gb} GB`;
        $("#card-disk-d").dataset.drivePath = diskD.path;
      }

      // Active Downloads Guard Banner
      const dlList = data.active_downloads || [];
      const dlBanner = $("#download-guard-banner");
      const dlText = $("#download-guard-text");
      if (dlList.length > 0) {
        dlBanner.classList.add("download-active");
        dlText.textContent = `Download ativo detectado (${dlList[0].name}) — Navegadores 100% blindados contra encerramento!`;
      } else {
        dlBanner.classList.remove("download-active");
        dlText.textContent = "Escudo Permanente: Ollama/Llama, Docker/WSL, Next.js/Vercel, VS Code e Downloads blindados.";
      }

      updateTurboUI(data.turbo);
      updateRamAutoPilotUI(data.ram_autopilot);
    } catch {
      // Silent retry on transient disconnect
    }
  }

  // ---------------------------------------------------------------------------
  // MODULE 1: DAR GERAL (WITH DRY-RUN, RESTORE POINT & PROCESS CONFIRMATION)
  // ---------------------------------------------------------------------------
  function syncDryRunButtonUI() {
    const isDry = Boolean($("#opt-dry-run")?.checked);
    const btn = $("#btn-dar-geral");
    const mainLbl = $("#btn-dar-geral-main-label");
    const subLbl = $("#btn-dar-geral-sub-label");
    const iconEl = $("#btn-dar-geral-icon");
    if (!btn || !mainLbl) return;
    btn.classList.toggle("dry-run-active", isDry);
    if (isDry) {
      if (iconEl) iconEl.textContent = "🧪";
      mainLbl.textContent = "SIMULAR DAR GERAL (DRY-RUN)";
      if (subLbl) subLbl.textContent = "Modo Simulação ativo • Pré-visualiza arquivos, processos e GB sem alterar nada no disco";
    } else {
      if (iconEl) iconEl.textContent = "◎";
      mainLbl.textContent = "DAR GERAL NO PC";
      if (subLbl) subLbl.textContent = "Limpeza inteligente 1-clique • Ponto de Restauração + Processos Ociosos + RAM + Lixo Seguro";
    }
  }

  function openProcessConfirmModal(candidates) {
    const modal = $("#proc-confirm-modal");
    const list = $("#modal-proc-list");
    list.innerHTML = "";
    candidates.forEach((p) => {
      const row = document.createElement("div");
      row.className = "modal-proc-row";
      row.innerHTML = `
        <label>
          <input type="checkbox" class="modal-proc-chk" value="${p.pid}" checked />
          <div>
            <div class="proc-exe">${p.name} <small style="color:#64748b">#${p.pid}</small></div>
            <div style="font-size:11px;color:#94a3b8">${p.reason || "Segundo plano sem janela visível"}</div>
          </div>
        </label>
        <span class="proc-ram">${p.ram_mb} MB</span>
      `;
      list.appendChild(row);
    });
    modal.classList.remove("hidden");
  }

  function closeProcessConfirmModal() {
    $("#proc-confirm-modal")?.classList.add("hidden");
  }

  async function runDarGeral({ confirmedProcessPids = null, skipProcessConfirmation = false } = {}) {
    if (state.isCleaning) return;
    state.isCleaning = true;

    const isDry = Boolean($("#opt-dry-run")?.checked);
    const btn = $("#btn-dar-geral");
    const progressEl = $("#clean-progress");
    const stageEl = $("#progress-stage");
    const barEl = $("#clean-progress-bar");
    btn.disabled = true;
    progressEl.classList.remove("hidden");

    const stages = isDry
      ? [
          { pct: 35, text: "🧪 Simulação (Dry-Run): listando processos ociosos sem encerrar nada..." },
          { pct: 75, text: "🧪 Simulação (Dry-Run): medindo arquivos temporários, caches e Lixeira sem apagar..." },
          { pct: 95, text: "🧪 Consolidando prévia exata do impacto..." },
        ]
      : [
          { pct: 20, text: "1/4 Criando Ponto de Restauração do Windows e verificando processos ociosos..." },
          { pct: 50, text: "2/4 Invocando EmptyWorkingSet + Standby List Win32 (IA/Dev e foco 100% preservados)..." },
          { pct: 78, text: "3/4 Removendo %TEMP%, Thumbnails, Shaders GPU, Caches Órfãos e Lixeira..." },
          { pct: 94, text: "4/4 Consolidando snapshot real de RAM e Antes/Depois..." },
        ];

    setSmartFooterState("running", isDry ? "Simulação (Dry-Run) em andamento..." : "Limpeza Dar Geral em andamento...");

    let stepIdx = 0;
    stageEl.textContent = stages[0].text;
    barEl.style.width = `${stages[0].pct}%`;

    const stageTimer = setInterval(() => {
      stepIdx = Math.min(stages.length - 1, stepIdx + 1);
      stageEl.textContent = stages[stepIdx].text;
      barEl.style.width = `${stages[stepIdx].pct}%`;
    }, 650);

    try {
      const payload = {
        clean_processes: $("#opt-procs").checked,
        clean_ram: $("#opt-ram").checked,
        purge_standby_list: Boolean($("#opt-standby")?.checked),
        clean_junk: $("#opt-junk").checked,
        clean_dev_orphan_caches: $("#opt-dev-caches").checked,
        enable_turbo: $("#opt-turbo").checked,
        dry_run: isDry,
        confirmed_process_pids: confirmedProcessPids,
        skip_process_confirmation: skipProcessConfirmation,
      };
      const report = await apiFetch("/api/clean/dar-geral", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      clearInterval(stageTimer);

      // Pause and ask user confirmation for non-whitelisted background processes
      if (report.needs_process_confirmation && report.candidate_processes?.length) {
        progressEl.classList.add("hidden");
        state.isCleaning = false;
        btn.disabled = false;
        setSmartFooterState("idle");
        openProcessConfirmModal(report.candidate_processes);
        return;
      }

      barEl.style.width = "100%";
      stageEl.textContent = isDry ? "Simulação (Dry-Run) concluída — nada foi alterado!" : "Otimização concluída com sucesso!";
      setTimeout(() => progressEl.classList.add("hidden"), 550);

      renderPostCleanReport(report);
      if (report.turbo) updateTurboUI(report.turbo);
      if (report.before_after) renderBeforeAfterMetrics(report.before_after);
      pollTelemetry();

      if (isDry) {
        setSmartFooterState("done", `Simulação concluída: ${formatBytes(report.junk_removed_bytes)} mapeados (nada alterado)`);
        showToast(
          `🧪 Simulação concluída! ${formatBytes(report.junk_removed_bytes)} de lixo e ${report.processes_closed_count} processo(s) identificados (nada alterado).`,
          "warn",
          4800
        );
      } else {
        setSmartFooterState(
          "done",
          `Limpeza concluída • RAM Livre: ${report.ram_available_before_gb} → ${report.ram_available_after_gb} GB • ${formatBytes(report.junk_removed_bytes)} limpos`
        );
        showToast(
          `Dar Geral concluído! RAM Livre: ${report.ram_available_before_gb} GB → ${report.ram_available_after_gb} GB • ${formatBytes(report.junk_removed_bytes)} limpos.`,
          "success",
          4800
        );
      }
    } catch (err) {
      clearInterval(stageTimer);
      progressEl.classList.add("hidden");
      setSmartFooterState("idle");
      showToast(`Erro durante a limpeza: ${err.message}`, "error");
    } finally {
      state.isCleaning = false;
      btn.disabled = false;
    }
  }

  function renderPostCleanReport(r) {
    const card = $("#post-clean-report");
    card.classList.remove("hidden");

    const isDry = Boolean(r.dry_run);
    $("#report-dryrun-banner")?.classList.toggle("hidden", !isDry);
    const titleEl = $("#report-title");
    const checkIcon = $("#report-check-icon");
    if (titleEl) {
      titleEl.textContent = isDry
        ? "Prévia da Simulação (Dry-Run) — Nada Foi Alterado"
        : "Relatório Pós-Limpeza — Otimização Concluída";
    }
    if (checkIcon) checkIcon.textContent = isDry ? "🧪" : "✓";

    const rpEl = $("#report-restore-point");
    if (rpEl) {
      if (r.restore_point?.message) {
        rpEl.classList.remove("hidden");
        rpEl.classList.toggle("skipped", !r.restore_point.created);
        rpEl.textContent = `${r.restore_point.created ? "🛡️" : "ℹ️"} ${r.restore_point.message}`;
      } else {
        rpEl.classList.add("hidden");
      }
    }

    $("#report-timestamp").textContent =
      `${isDry ? "Simulado" : "Executado"} às ${r.timestamp} em ${r.elapsed_seconds}s • ${r.visible_windows_protected} processos de janelas visíveis/foco protegidos`;

    animateValue($("#kpi-procs"), 0, r.processes_closed_count, 650, (v) => `${Math.round(v)}`);
    $("#kpi-procs-sub").textContent = isDry
      ? "Seriam sugeridos para encerramento"
      : `${r.ram_trimmed_processes} processos inativos com RAM otimizada`;

    const ramGb = (r.ram_freed_bytes || 0) / (1024 ** 3);
    animateValue($("#kpi-ram"), 0, ramGb, 800, (v) =>
      v >= 1 ? `+${v.toFixed(2)} GB` : v > 0 ? `+${Math.round(v * 1024)} MB` : "0 MB"
    );
    const availBefore = r.ram_available_before_gb != null ? `${r.ram_available_before_gb} GB` : "--";
    const availAfter = r.ram_available_after_gb != null ? `${r.ram_available_after_gb} GB` : "--";
    $("#kpi-ram-sub").textContent = isDry
      ? `RAM Livre atual: ${availBefore} (${r.ram_before_percent}% em uso)`
      : `RAM Livre: ${availBefore} → ${availAfter} (${r.ram_before_percent}% → ${r.ram_after_percent}%)`;

    const wsEl = $("#kpi-ram-ws");
    if (wsEl) {
      const wsParts = [];
      if (!isDry && (r.working_set_reduced_bytes || 0) > 0) {
        wsParts.push(`Working set reduzido (estimado): ${formatBytes(r.working_set_reduced_bytes)}`);
      }
      if (!isDry && r.standby_list?.executed) {
        wsParts.push("Standby List: OK");
      }
      if (wsParts.length > 0) {
        wsEl.textContent = wsParts.join(" • ");
        wsEl.classList.remove("hidden");
      } else {
        wsEl.classList.add("hidden");
      }
    }

    const junkGb = (r.junk_removed_bytes || 0) / (1024 ** 3);
    animateValue($("#kpi-junk"), 0, junkGb, 800, (v) =>
      v >= 1 ? `${v.toFixed(2)} GB` : `${(v * 1024).toFixed(1)} MB`
    );
    $("#kpi-junk-sub").textContent = isDry
      ? `${formatNumber(r.junk_files_removed)} itens seriam limpos`
      : `${formatNumber(r.junk_files_removed)} itens removidos + Lixeira limpa`;

    // Junk breakdown (explicit Recycle Bin + sorted by size + closing Total row)
    const junkList = $("#report-junk-list");
    junkList.innerHTML = "";
    const breakdownItems = [...(r.junk_breakdown || [])];
    breakdownItems.forEach((item) => {
      const li = document.createElement("li");
      const isRecycleBin = (item.category || "").toLowerCase().includes("lixeira");
      if (isRecycleBin && item.bytes_freed > 0) li.className = "detail-highlight-row";
      const label = isRecycleBin ? `🗑️ ${item.category}` : item.category;
      li.innerHTML = `<span>${label} (${formatNumber(item.files_removed)})</span><span>${formatBytes(item.bytes_freed)}</span>`;
      junkList.appendChild(li);
    });
    if (breakdownItems.length > 0) {
      const totalLi = document.createElement("li");
      totalLi.className = "detail-total-row";
      totalLi.innerHTML = `<span>Total ${isDry ? "Estimado" : "Limpo"}</span><span>${formatBytes(r.junk_removed_bytes)}</span>`;
      junkList.appendChild(totalLi);
    }

    // Closed / Candidate processes + Top 5 RAM-trimmed accordion
    const procList = $("#report-procs-list");
    procList.innerHTML = "";
    if (!r.processes_closed || r.processes_closed.length === 0) {
      const li = document.createElement("li");
      li.innerHTML = `<span>Nenhum processo ocioso encerrado</span><span>${r.ram_trimmed_processes || 0} otimizados</span>`;
      procList.appendChild(li);
    } else {
      r.processes_closed.forEach((p) => {
        const li = document.createElement("li");
        li.innerHTML = `<span>${p.name} (PID ${p.pid})</span><span>${p.ram_mb} MB</span>`;
        procList.appendChild(li);
      });
    }

    if (!isDry && r.standby_list?.message && !r.standby_list.message.includes("desativada")) {
      const sbLi = document.createElement("li");
      sbLi.className = r.standby_list.executed ? "detail-highlight-row" : "";
      sbLi.innerHTML = `<span>⚡ Standby List (Win32)</span><span>${r.standby_list.executed ? "Purgada" : "Ignorada"}</span>`;
      sbLi.title = r.standby_list.message;
      procList.appendChild(sbLi);
    }

    const trimmedAcc = $("#report-trimmed-accordion");
    const trimmedSummary = $("#report-trimmed-summary");
    const trimmedList = $("#report-trimmed-list");
    const topTrimmed = r.top_trimmed_processes || [];
    if (trimmedAcc && trimmedList && !isDry && topTrimmed.length > 0) {
      trimmedAcc.classList.remove("hidden");
      trimmedAcc.open = !r.processes_closed || r.processes_closed.length === 0;
      if (trimmedSummary) {
        trimmedSummary.textContent = `Top ${topTrimmed.length} processos com RAM otimizada (${r.ram_trimmed_processes} no total)`;
      }
      trimmedList.innerHTML = "";
      topTrimmed.forEach((p) => {
        const li = document.createElement("li");
        const inst = p.instances > 1 ? ` (${p.instances}×)` : "";
        li.innerHTML = `<span>${p.name}${inst}</span><span>-${p.reduced_mb.toFixed(1)} MB</span>`;
        trimmedList.appendChild(li);
      });
    } else if (trimmedAcc) {
      trimmedAcc.classList.add("hidden");
    }

    card.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function toggleTurboMode(enabled) {
    state.turboBusy = true;
    try {
      const res = await apiFetch("/api/turbo", {
        method: "POST",
        body: JSON.stringify({ enabled }),
      });
      state.turboBusy = false;
      updateTurboUI(res);
      if (res.warnings && res.warnings.length > 0) {
        showToast(res.warnings[0], "warn", 4500);
      } else {
        showToast(
          enabled
            ? "🚀 Modo Turbo ATIVADO (Alto Desempenho + WSearch/SysMain suspensos)"
            : "✅ Modo Turbo desativado — Configurações padrão restauradas",
          "success"
        );
      }
    } catch (err) {
      state.turboBusy = false;
      $("#toggle-turbo").checked = !enabled;
      showToast(`Erro no Modo Turbo: ${err.message}`, "error");
    }
  }

  // ---------------------------------------------------------------------------
  // WHITELIST MANAGER
  // ---------------------------------------------------------------------------
  async function loadWhitelist() {
    try {
      const data = await apiFetch("/api/whitelist");
      state.whitelistData = data;
      renderWhitelist();
    } catch (err) {
      showToast(`Erro ao carregar protegidos: ${err.message}`, "error");
    }
  }

  function renderWhitelist() {
    const data = state.whitelistData;
    if (!data) return;

    const aiGrid = $("#ai-docker-chips");
    if (aiGrid) {
      aiGrid.innerHTML = "";
      (data.ai_docker_protected || []).forEach((exe) => {
        const chip = document.createElement("span");
        chip.className = "wl-chip ai-docker";
        chip.textContent = `🤖 ${exe}`;
        aiGrid.appendChild(chip);
      });
    }

    const devGrid = $("#dev-web-chips");
    if (devGrid) {
      devGrid.innerHTML = "";
      (data.dev_web_protected || []).forEach((exe) => {
        const chip = document.createElement("span");
        chip.className = "wl-chip dev-web";
        chip.textContent = `💻 ${exe}`;
        devGrid.appendChild(chip);
      });
    }

    const userGrid = $("#user-whitelist-chips");
    userGrid.innerHTML = "";
    (data.user_protected || []).forEach((exe) => {
      const chip = document.createElement("span");
      chip.className = "wl-chip";
      chip.innerHTML = `<span>🛡️ ${exe}</span><button title="Remover proteção">✕</button>`;
      chip.querySelector("button").addEventListener("click", () => removeWhitelistExe(exe));
      userGrid.appendChild(chip);
    });

    const coreGrid = $("#core-whitelist-chips");
    coreGrid.innerHTML = "";
    (data.core_protected || []).forEach((exe) => {
      const chip = document.createElement("span");
      chip.className = "wl-chip core";
      chip.textContent = `🔒 ${exe}`;
      coreGrid.appendChild(chip);
    });

    renderRunningProcsTable();
  }

  function renderRunningProcsTable() {
    const data = state.whitelistData;
    if (!data) return;
    const query = ($("#input-filter-procs").value || "").trim().toLowerCase();
    const tbody = $("#running-procs-tbody");
    tbody.innerHTML = "";

    const list = (data.running_processes || []).filter(
      (p) => !query || p.display_name.toLowerCase().includes(query)
    );

    list.forEach((proc) => {
      const tr = document.createElement("tr");
      const statusText = proc.has_visible_window
        ? "🪟 Janela Ativa"
        : proc.shield_type === "ai_docker"
        ? "🤖 IA / Docker"
        : proc.shield_type === "dev_web"
        ? "💻 Dev / Vercel"
        : proc.shield_type === "gaming"
        ? "🎮 Jogo Blindado"
        : proc.shield_type === "core"
        ? "🔒 Núcleo Win"
        : "⚙️ Segundo Plano";

      let actionBtn;
      if (proc.is_permanent) {
        const permLabel =
          proc.shield_type === "ai_docker"
            ? "🤖 Blindado"
            : proc.shield_type === "dev_web"
            ? "💻 Blindado"
            : proc.shield_type === "gaming"
            ? "🎮 Blindado"
            : "🔒 Sistema";
        actionBtn = `<button class="btn-wl-toggle core" disabled>${permLabel}</button>`;
      } else if (proc.is_protected) {
        actionBtn = `<button class="btn-wl-toggle protected" data-action="remove" data-exe="${proc.exe_name}">🛡️ Protegido ✕</button>`;
      } else {
        actionBtn = `<button class="btn-wl-toggle" data-action="add" data-exe="${proc.exe_name}">+ Proteger</button>`;
      }

      tr.innerHTML = `
        <td class="proc-exe">${proc.display_name}${proc.instances > 1 ? ` <small style="color:#64748b">(${proc.instances})</small>` : ""}</td>
        <td class="proc-ram">${proc.ram_mb.toFixed(1)} MB</td>
        <td>${statusText}</td>
        <td>${actionBtn}</td>
      `;

      const btn = tr.querySelector("button[data-action]");
      if (btn) {
        btn.addEventListener("click", () => {
          if (btn.dataset.action === "add") {
            addWhitelistExe(btn.dataset.exe);
          } else {
            removeWhitelistExe(btn.dataset.exe);
          }
        });
      }
      tbody.appendChild(tr);
    });
  }

  async function addWhitelistExe(exeName) {
    const val = (exeName || "").trim();
    if (!val) return;
    try {
      await apiFetch("/api/whitelist", {
        method: "POST",
        body: JSON.stringify({ exe_name: val }),
      });
      $("#input-new-exe").value = "";
      showToast(`🛡️ '${val}' adicionado à Lista de Protegidos!`, "success");
      await loadWhitelist();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function removeWhitelistExe(exeName) {
    try {
      await apiFetch(`/api/whitelist/${encodeURIComponent(exeName)}`, { method: "DELETE" });
      showToast(`'${exeName}' removido da lista personalizada.`, "info");
      await loadWhitelist();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // ---------------------------------------------------------------------------
  // MODULE 2: STORAGE RADAR (D3.JS PHYSICS BUBBLES)
  // ---------------------------------------------------------------------------
  async function loadRadarDrives() {
    closeInspector();
    state.radar.level = "drives";
    state.radar.currentPath = null;
    state.radar.history = [];
    $("#btn-radar-back").disabled = true;
    $("#radar-empty").classList.add("hidden");
    renderBreadcrumbs();

    try {
      const data = await apiFetch("/api/storage/drives");
      state.radar.drives = data.drives || [];
      renderDriveBubbles(state.radar.drives);
    } catch (err) {
      showToast(`Erro ao listar discos: ${err.message}`, "error");
    }
  }

  async function openRadarPath(targetPath, { forceRescan = false, origin = null } = {}) {
    closeInspector();
    state.radar.explodeOrigin = origin;
    $("#radar-empty").classList.add("hidden");

    // Check if already cached unless forceRescan
    if (!forceRescan) {
      const quick = await apiFetch(
        `/api/storage/node?path=${encodeURIComponent(targetPath)}&filter_mode=${state.radar.filterMode}&forgotten_days=${state.radar.forgottenDays}`
      );
      if (quick.cached) {
        enterNodeView(targetPath, quick);
        return;
      }
    }

    // Launch ultra-fast async os.scandir scan with live HUD
    const hud = $("#scan-hud");
    hud.classList.remove("hidden");
    $("#scan-current-path").textContent = targetPath;
    $("#scan-files-count").textContent = "0";
    $("#scan-gb-count").textContent = "0.00 GB";
    $("#scan-elapsed").textContent = "0.0s";

    try {
      const job = await apiFetch("/api/storage/scan", {
        method: "POST",
        body: JSON.stringify({ path: targetPath, force_rescan: forceRescan }),
      });

      if (job.status === "done") {
        hud.classList.add("hidden");
        await fetchAndRenderNode(targetPath);
        return;
      }

      // Poll live scan progress
      if (state.radar.activeScanPoll) clearInterval(state.radar.activeScanPoll);
      state.radar.activeScanPoll = setInterval(async () => {
        try {
          const st = await apiFetch(`/api/storage/scan/${job.scan_id}`);
          $("#scan-current-path").textContent = st.current_folder || targetPath;
          $("#scan-files-count").textContent = formatNumber(st.files_scanned);
          $("#scan-gb-count").textContent = `${st.gb_scanned} GB`;
          $("#scan-elapsed").textContent = `${st.elapsed_seconds}s`;

          if (st.status === "done") {
            clearInterval(state.radar.activeScanPoll);
            state.radar.activeScanPoll = null;
            hud.classList.add("hidden");
            await fetchAndRenderNode(targetPath);
          } else if (st.status === "error") {
            clearInterval(state.radar.activeScanPoll);
            state.radar.activeScanPoll = null;
            hud.classList.add("hidden");
            showToast(`Erro no scanner: ${st.error}`, "error");
          }
        } catch {
          clearInterval(state.radar.activeScanPoll);
          state.radar.activeScanPoll = null;
          hud.classList.add("hidden");
        }
      }, 220);
    } catch (err) {
      hud.classList.add("hidden");
      showToast(`Não foi possível escanear ${targetPath}: ${err.message}`, "error");
    }
  }

  async function fetchAndRenderNode(targetPath) {
    const data = await apiFetch(
      `/api/storage/node?path=${encodeURIComponent(targetPath)}&filter_mode=${state.radar.filterMode}&forgotten_days=${state.radar.forgottenDays}`
    );
    if (!data.cached) {
      showToast("Pasta fora do cache — clique para escanear novamente.", "warn");
      return;
    }
    enterNodeView(targetPath, data);
  }

  function enterNodeView(targetPath, nodeData) {
    if (state.radar.currentPath && state.radar.currentPath.toLowerCase() !== targetPath.toLowerCase()) {
      state.radar.history.push(state.radar.currentPath);
    }
    state.radar.level = "node";
    state.radar.currentPath = nodeData.path || targetPath;
    state.radar.nodes = nodeData.items || [];
    $("#btn-radar-back").disabled = false;
    renderBreadcrumbs();
    renderRadarBubbles(state.radar.nodes);
  }

  function renderBreadcrumbs() {
    const container = $("#radar-breadcrumbs");
    container.innerHTML = "";

    const rootCrumb = document.createElement("span");
    rootCrumb.className = `crumb ${state.radar.level === "drives" ? "active" : ""}`;
    rootCrumb.textContent = "🖥️ Discos";
    rootCrumb.addEventListener("click", () => loadRadarDrives());
    container.appendChild(rootCrumb);

    if (state.radar.level === "node" && state.radar.currentPath) {
      const normalized = state.radar.currentPath.replace(/\\+$/, "");
      const parts = normalized.split("\\").filter(Boolean);
      let acc = "";
      parts.forEach((part, idx) => {
        const sep = document.createElement("span");
        sep.className = "crumb-sep";
        sep.textContent = "›";
        container.appendChild(sep);

        acc = idx === 0 ? `${part}\\` : `${acc}${part}\\`;
        const fullPath = idx === 0 ? acc : acc.replace(/\\+$/, "");

        const crumb = document.createElement("span");
        crumb.className = `crumb ${idx === parts.length - 1 ? "active" : ""}`;
        crumb.textContent = idx === 0 ? `💾 ${part}` : `📁 ${part}`;
        crumb.addEventListener("click", () => {
          if (idx < parts.length - 1) {
            openRadarPath(fullPath);
          }
        });
        container.appendChild(crumb);
      });
    }
  }

  function getBubblePalette(item) {
    // Thermal Radar Palette (Emerald & Amber / Gold / Copper / Graphite — zero blue/cyan)
    if (item.ai_games_protected || item.category === "Modelos IA / Jogos" || state.radar.filterMode === "ai_games") {
      return { id: "gold", core: "#FDE68A", edge: "#92400E", stroke: "#FBBF24" };
    }
    if (item.dev_shield) {
      return { id: "emerald", core: "#6EE7B7", edge: "#064E3B", stroke: "#10B981" };
    }
    if (item.is_forgotten || state.radar.filterMode === "forgotten" || item.category === "Cache Reconstruível") {
      return { id: "amber", core: "#FCD34D", edge: "#92400E", stroke: "#F59E0B" };
    }
    if (state.radar.filterMode === "giants" || item.category === "Instaladores/ISO" || item.category === "Mídia/Vídeos") {
      return { id: "copper", core: "#FDBA74", edge: "#7C2D12", stroke: "#EA580C" };
    }
    if (item.category === "Cache/Temp") {
      return { id: "orange", core: "#FDBA74", edge: "#9A3412", stroke: "#F97316" };
    }
    if (item.system_protected || item.category === "Sistema") {
      return { id: "graphite", core: "#9CA3AF", edge: "#1F2937", stroke: "#6B7280" };
    }
    return { id: "jade", core: "#34D399", edge: "#065F46", stroke: "#10B981" };
  }

  function ensureSvgDefs(svg) {
    svg.selectAll("defs").remove();
    const defs = svg.append("defs");

    const palettes = [
      { id: "jade", c0: "#6EE7B7", c1: "#059669", c2: "#022C22" },
      { id: "emerald", c0: "#A7F3D0", c1: "#10B981", c2: "#064E3B" },
      { id: "amber", c0: "#FDE68A", c1: "#D97706", c2: "#451A03" },
      { id: "gold", c0: "#FEF3C7", c1: "#F59E0B", c2: "#451A03" },
      { id: "copper", c0: "#FED7AA", c1: "#EA580C", c2: "#431407" },
      { id: "orange", c0: "#FDBA74", c1: "#EA580C", c2: "#431407" },
      { id: "graphite", c0: "#D1D5DB", c1: "#4B5563", c2: "#111827" },
    ];

    palettes.forEach((p) => {
      const grad = defs
        .append("radialGradient")
        .attr("id", `grad-${p.id}`)
        .attr("cx", "34%")
        .attr("cy", "28%")
        .attr("r", "70%");
      grad.append("stop").attr("offset", "0%").attr("stop-color", p.c0).attr("stop-opacity", 0.58);
      grad.append("stop").attr("offset", "55%").attr("stop-color", p.c1).attr("stop-opacity", 0.42);
      grad.append("stop").attr("offset", "100%").attr("stop-color", p.c2).attr("stop-opacity", 0.72);
    });

    // Subtle neon glow filter
    const glow = defs.append("filter").attr("id", "neon-glow").attr("x", "-30%").attr("y", "-30%").attr("width", "160%").attr("height", "160%");
    glow.append("feGaussianBlur").attr("stdDeviation", "4").attr("result", "coloredBlur");
    const merge = glow.append("feMerge");
    merge.append("feMergeNode").attr("in", "coloredBlur");
    merge.append("feMergeNode").attr("in", "SourceGraphic");
  }

  function stopSimulation() {
    if (state.radar.simulation) {
      state.radar.simulation.stop();
      state.radar.simulation = null;
    }
  }

  function getStageDimensions() {
    const stage = $("#radar-stage");
    const rect = stage.getBoundingClientRect();
    return {
      width: Math.max(400, rect.width || 900),
      height: Math.max(360, rect.height || 580),
    };
  }

  function renderDriveBubbles(drives) {
    stopSimulation();
    const { width, height } = getStageDimensions();
    const svg = d3.select("#radar-svg").attr("viewBox", `0 0 ${width} ${height}`);
    svg.selectAll("*").remove();
    ensureSvgDefs(svg);

    if (!drives || drives.length === 0) return;

    const maxTotal = d3.max(drives, (d) => d.total_bytes) || 1;
    const rScale = d3.scaleSqrt().domain([0, maxTotal]).range([75, Math.min(138, Math.min(width, height) * 0.25)]);

    const nodes = drives.map((d, idx) => ({
      ...d,
      r: Math.max(88, rScale(d.total_bytes)),
      x: width * (drives.length === 1 ? 0.5 : 0.34 + idx * 0.32),
      y: height * 0.48 + (idx % 2 === 0 ? -10 : 10),
      palette: d.drive === "C:" ? { id: "emerald", stroke: "#10B981" } : { id: "amber", stroke: "#F59E0B" },
    }));

    const g = svg.append("g");
    const nodeGroups = g
      .selectAll("g.bubble-node")
      .data(nodes, (d) => d.drive)
      .enter()
      .append("g")
      .attr("class", "bubble-node")
      .style("cursor", "pointer");

    // Outer glass sphere
    nodeGroups
      .append("circle")
      .attr("class", "bubble-circle")
      .attr("r", (d) => d.r)
      .attr("fill", (d) => `url(#grad-${d.palette.id})`)
      .attr("stroke", (d) => d.palette.stroke)
      .attr("stroke-width", 2.2)
      .attr("filter", "url(#neon-glow)");

    // Usage progress ring around drive bubble
    const arcGen = d3.arc();
    nodeGroups
      .append("path")
      .attr("d", (d) =>
        arcGen({
          innerRadius: d.r - 7,
          outerRadius: d.r - 2.5,
          startAngle: 0,
          endAngle: (Math.min(100, d.percent) / 100) * 2 * Math.PI,
        })
      )
      .attr("fill", (d) => (d.percent > 85 ? "#f59e0b" : d.palette.stroke))
      .attr("opacity", 0.9);

    // Specular glass highlight
    nodeGroups
      .append("ellipse")
      .attr("cx", (d) => -d.r * 0.26)
      .attr("cy", (d) => -d.r * 0.32)
      .attr("rx", (d) => d.r * 0.28)
      .attr("ry", (d) => d.r * 0.14)
      .attr("transform", (d) => `rotate(-28, ${-d.r * 0.26}, ${-d.r * 0.32})`)
      .attr("fill", "rgba(255,255,255,0.18)")
      .style("pointer-events", "none");

    // Labels
    nodeGroups
      .append("text")
      .attr("class", "bubble-label")
      .attr("y", -22)
      .style("font-size", "22px")
      .text((d) => `Disco ${d.drive}`);

    nodeGroups
      .append("text")
      .attr("class", "bubble-sub")
      .attr("y", 2)
      .style("font-size", "12px")
      .text((d) => `${d.label} (${d.fstype})`);

    nodeGroups
      .append("text")
      .attr("class", "bubble-size")
      .attr("y", 24)
      .style("font-size", "15px")
      .text((d) => `${d.used_gb} / ${d.total_gb} GB`);

    nodeGroups
      .append("text")
      .attr("class", "bubble-sub")
      .attr("y", 44)
      .style("font-size", "11.5px")
      .attr("fill", "#6ee7b7")
      .text((d) => `${d.free_gb} GB livres • Clique p/ explodir`);

    // Hover + Click to Explode Drive
    nodeGroups
      .on("mouseenter", function (event, d) {
        d3.select(this).select(".bubble-circle").transition().duration(180).attr("r", d.r * 1.045);
        showTooltip(
          event,
          `💾 Disco ${d.drive} — ${d.label}`,
          `Usado: ${d.used_gb} GB (${d.percent}%) • Livre: ${d.free_gb} GB`,
          d.cached ? "Em cache • Clique para abrir instantaneamente" : "Clique para escanear e explodir nas maiores pastas"
        );
      })
      .on("mousemove", (event) => moveTooltip(event))
      .on("mouseleave", function (_event, d) {
        d3.select(this).select(".bubble-circle").transition().duration(180).attr("r", d.r);
        hideTooltip();
      })
      .on("click", (_event, d) => {
        hideTooltip();
        openRadarPath(d.path, { origin: { x: d.x, y: d.y } });
      });

    // Physics Simulation with gentle floating bounce & drag
    const sim = d3
      .forceSimulation(nodes)
      .force("x", d3.forceX(width / 2).strength(0.045))
      .force("y", d3.forceY(height * 0.48).strength(0.06))
      .force("charge", d3.forceManyBody().strength(-160))
      .force("collide", d3.forceCollide().radius((d) => d.r + 18).strength(0.9).iterations(4))
      .velocityDecay(0.18)
      .on("tick", () => {
        nodes.forEach((d) => {
          d.x = Math.max(d.r + 20, Math.min(width - d.r - 20, d.x));
          d.y = Math.max(d.r + 20, Math.min(height - d.r - 52, d.y));
        });
        nodeGroups.attr("transform", (d) => `translate(${d.x},${d.y})`);
      });

    applyDragPhysics(nodeGroups, sim);
    state.radar.simulation = sim;

    // Auto-focus target bubble when jumping from Advisor ("Ver no Radar")
    if (state.radar.pendingFocusPath) {
      const targetL = state.radar.pendingFocusPath.toLowerCase();
      state.radar.pendingFocusPath = null;
      const matchNode = nodes.find((n) => (n.path || "").toLowerCase() === targetL);
      if (matchNode) {
        nodeGroups.classed("selected", (n) => n.id === matchNode.id);
        openInspector(matchNode);
      }
    }
  }

  function renderRadarBubbles(items) {
    stopSimulation();
    const { width, height } = getStageDimensions();
    const svg = d3.select("#radar-svg").attr("viewBox", `0 0 ${width} ${height}`);
    svg.selectAll("*").remove();
    ensureSvgDefs(svg);

    const emptyEl = $("#radar-empty");
    if (!items || items.length === 0) {
      emptyEl.classList.remove("hidden");
      const titles = {
        forgotten: `Nenhum item > 500 MB esquecido há +${state.radar.forgottenDays} dias`,
        giants: "Nenhum arquivo gigante (> 1 GB) encontrado neste caminho",
        dev: "Nenhum Projeto Protegido (.git, package.json, .vercel, next.config.*) nesta pasta",
        ai_games: "Nenhuma pasta de Modelos IA (.ollama / HuggingFace) ou Jogos encontrada aqui",
        all: "Pasta vazia ou sem arquivos acessíveis",
      };
      $("#radar-empty-title").textContent = titles[state.radar.filterMode] || titles.all;
      return;
    }
    emptyEl.classList.add("hidden");

    const maxBytes = d3.max(items, (d) => d.size_bytes) || 1;
    const minBytes = d3.min(items, (d) => d.size_bytes) || 0;
    const maxRadius = Math.min(118, Math.max(76, Math.min(width, height) * 0.19));
    const minRadius = items.length > 35 ? 24 : 30;
    const rScale = d3.scaleSqrt().domain([minBytes, maxBytes]).range([minRadius, maxRadius]);

    const origin = state.radar.explodeOrigin || { x: width / 2, y: height * 0.47 };
    state.radar.explodeOrigin = null;

    const nodes = items.map((item, idx) => {
      const angle = (idx / Math.max(1, items.length)) * Math.PI * 2;
      const spread = 14 + Math.random() * 24;
      const r = items.length === 1 ? Math.min(115, maxRadius) : rScale(item.size_bytes);
      return {
        ...item,
        id: item.path + "::" + item.name,
        r,
        palette: getBubblePalette(item),
        x: origin.x + Math.cos(angle) * spread,
        y: origin.y + Math.sin(angle) * spread,
      };
    });

    const g = svg.append("g");
    const nodeGroups = g
      .selectAll("g.bubble-node")
      .data(nodes, (d) => d.id)
      .enter()
      .append("g")
      .attr("class", "bubble-node");

    // Main translucent glass bubble (pops in smoothly from r=4 to d.r)
    nodeGroups
      .append("circle")
      .attr("class", "bubble-circle")
      .attr("r", 4)
      .attr("fill", (d) => `url(#grad-${d.palette.id})`)
      .attr("stroke", (d) => d.palette.stroke)
      .attr("stroke-width", (d) => (d.dev_shield || d.is_forgotten ? 2.4 : 1.6))
      .attr("filter", (d) => (d.r > 48 || d.is_forgotten || d.dev_shield ? "url(#neon-glow)" : null))
      .transition()
      .duration(420)
      .ease(d3.easeBackOut.overshoot(1.15))
      .attr("r", (d) => d.r);

    // Specular highlight
    nodeGroups
      .append("ellipse")
      .attr("cx", (d) => -d.r * 0.25)
      .attr("cy", (d) => -d.r * 0.3)
      .attr("rx", (d) => d.r * 0.28)
      .attr("ry", (d) => d.r * 0.13)
      .attr("transform", (d) => `rotate(-25, ${-d.r * 0.25}, ${-d.r * 0.3})`)
      .attr("fill", "rgba(255,255,255,0.16)")
      .style("pointer-events", "none");

    // Green Dev/AI Shield Badge right on protected project bubbles
    const shieldNodes = nodeGroups.filter((d) => d.dev_shield && d.r >= 26);
    const shieldG = shieldNodes
      .append("g")
      .attr("transform", (d) => `translate(${d.r * 0.62}, ${-d.r * 0.62})`)
      .style("pointer-events", "none");
    shieldG
      .append("circle")
      .attr("r", 12)
      .attr("fill", "#022c22")
      .attr("stroke", "#10b981")
      .attr("stroke-width", 1.8);
    shieldG
      .append("path")
      .attr("d", "M0 -6.5 L5.5 -4 L5.5 0.5 C5.5 4 3 6.2 0 7.5 C-3 6.2 -5.5 4 -5.5 0.5 L-5.5 -4 Z")
      .attr("fill", "#10b981");

    // Amber/Gold AI / Games Badge on protected model/game bubbles
    const aiGameNodes = nodeGroups.filter((d) => !d.dev_shield && (d.ai_games_protected || d.category === "Modelos IA / Jogos") && d.r >= 26);
    const agG = aiGameNodes
      .append("g")
      .attr("transform", (d) => `translate(${d.r * 0.62}, ${-d.r * 0.62})`)
      .style("pointer-events", "none");
    agG
      .append("circle")
      .attr("r", 12)
      .attr("fill", "#451A03")
      .attr("stroke", "#F59E0B")
      .attr("stroke-width", 1.8);
    agG
      .append("text")
      .attr("y", 4)
      .attr("text-anchor", "middle")
      .style("font-size", "11px")
      .text("🤖");

    // Bubble Name Label (truncated cleanly to fit inside radius)
    nodeGroups
      .filter((d) => d.r >= 30)
      .append("text")
      .attr("class", "bubble-label")
      .attr("y", (d) => (d.r >= 46 ? -5 : -2))
      .style("font-size", (d) => `${Math.max(10, Math.min(14.5, d.r * 0.22))}px`)
      .text((d) => {
        const maxChars = Math.max(5, Math.floor((d.r * 1.65) / 7));
        return d.name.length > maxChars ? d.name.slice(0, maxChars - 1) + "…" : d.name;
      });

    // Bubble Exact Size Label
    nodeGroups
      .filter((d) => d.r >= 26)
      .append("text")
      .attr("class", "bubble-size")
      .attr("y", (d) => (d.r >= 46 ? 14 : 11))
      .style("font-size", (d) => `${Math.max(9.5, Math.min(13.5, d.r * 0.2))}px`)
      .text((d) => formatBytes(d.size_bytes));

    // Interactions: Hover Tooltip, Single-Click Inspector, Double-Click Drill-Down
    let clickTimeout = null;
    nodeGroups
      .on("mouseenter", function (event, d) {
        d3.select(this).select(".bubble-circle").transition().duration(150).attr("r", d.r * 1.06);
        const icon = d.dev_shield ? "🛡️" : d.is_dir ? "📁" : "📄";
        const extra = d.is_forgotten
          ? `⏳ Esquecido há ${d.days_since_access} dias`
          : d.dev_shield
          ? `Escudo Dev/IA (${(d.dev_markers || []).join(", ")})`
          : `${formatNumber(d.file_count)} arquivos`;
        showTooltip(
          event,
          `${icon} ${d.name}`,
          `${formatBytes(d.size_bytes)} • ${extra}`,
          d.is_dir && d.has_children
            ? "Clique: detalhes e ações • Duplo-clique: explodir pasta"
            : "Clique: abrir painel de ações"
        );
      })
      .on("mousemove", (event) => moveTooltip(event))
      .on("mouseleave", function (_event, d) {
        d3.select(this).select(".bubble-circle").transition().duration(150).attr("r", d.r);
        hideTooltip();
      })
      .on("click", function (event, d) {
        if (event.defaultPrevented) return; // Ignore end of drag
        if (clickTimeout) clearTimeout(clickTimeout);
        clickTimeout = setTimeout(() => {
          clickTimeout = null;
          nodeGroups.classed("selected", (n) => n.id === d.id);
          openInspector(d);
        }, 170);
      })
      .on("dblclick", function (event, d) {
        event.stopPropagation();
        if (clickTimeout) {
          clearTimeout(clickTimeout);
          clickTimeout = null;
        }
        hideTooltip();
        if (d.is_dir && d.has_children && !d.is_aggregate) {
          openRadarPath(d.path, { origin: { x: d.x, y: d.y } });
        } else {
          openInspector(d);
        }
      });

    // Realistic Colliding Physics Simulation
    const sim = d3
      .forceSimulation(nodes)
      .alpha(1.0)
      .alphaDecay(0.018)
      .velocityDecay(0.24)
      .force("x", d3.forceX(width / 2).strength(0.055))
      .force("y", d3.forceY(height * 0.47).strength(0.065))
      .force("charge", d3.forceManyBody().strength((d) => -Math.max(25, d.r * 0.85)))
      .force(
        "collide",
        d3
          .forceCollide()
          .radius((d) => d.r + 4.5)
          .strength(0.92)
          .iterations(4)
      )
      .on("tick", () => {
        nodes.forEach((d) => {
          d.x = Math.max(d.r + 12, Math.min(width - d.r - 12, d.x));
          d.y = Math.max(d.r + 12, Math.min(height - d.r - 48, d.y));
        });
        nodeGroups.attr("transform", (d) => `translate(${d.x},${d.y})`);
      });

    applyDragPhysics(nodeGroups, sim);
    state.radar.simulation = sim;

    // Auto-focus target bubble when jumping from Advisor ("Ver no Radar")
    if (state.radar.pendingFocusPath) {
      const targetL = state.radar.pendingFocusPath.toLowerCase();
      state.radar.pendingFocusPath = null;
      const matchNode = nodes.find((n) => (n.path || "").toLowerCase() === targetL);
      if (matchNode) {
        nodeGroups.classed("selected", (n) => n.id === matchNode.id);
        openInspector(matchNode);
      }
    }
  }

  function applyDragPhysics(selection, simulation) {
    const drag = d3
      .drag()
      .on("start", (event, d) => {
        if (!event.active) simulation.alphaTarget(0.35).restart();
        d.fx = d.x;
        d.fy = d.y;
      })
      .on("drag", (event, d) => {
        d.fx = event.x;
        d.fy = event.y;
      })
      .on("end", (event, d) => {
        if (!event.active) simulation.alphaTarget(0);
        d.fx = null;
        d.fy = null;
      });
    selection.call(drag);
  }

  function showTooltip(event, title, meta, hint) {
    const tt = $("#bubble-tooltip");
    tt.innerHTML = `
      <div class="tt-title">${title}</div>
      <div class="tt-meta">${meta}</div>
      <div class="tt-hint">${hint}</div>
    `;
    tt.classList.remove("hidden");
    moveTooltip(event);
  }

  function moveTooltip(event) {
    const stageRect = $("#radar-stage").getBoundingClientRect();
    const tt = $("#bubble-tooltip");
    const x = Math.min(stageRect.width - 320, Math.max(12, event.clientX - stageRect.left + 16));
    const y = Math.min(stageRect.height - 96, Math.max(12, event.clientY - stageRect.top + 16));
    tt.style.left = `${x}px`;
    tt.style.top = `${y}px`;
  }

  function hideTooltip() {
    $("#bubble-tooltip").classList.add("hidden");
  }

  // ---------------------------------------------------------------------------
  // SIDE INSPECTOR DRAWER & 1-CLICK PERMANENT DELETE
  // ---------------------------------------------------------------------------
  function isCriticalOsPath(pathStr) {
    const low = (pathStr || "").toLowerCase().replace(/\\+$/, "");
    if (/^[a-z]:$/.test(low)) return true;
    const lockedPrefixes = ["c:\\windows", "c:\\program files", "c:\\program files (x86)", "c:\\programdata", "c:\\boot", "c:\\recovery"];
    if (low === "c:\\users") return true;
    return lockedPrefixes.some((p) => {
      if (low === p || low.startsWith(p + "\\")) {
        if (low.startsWith("c:\\windows\\temp\\") || low.startsWith("c:\\windows\\prefetch\\")) return false;
        return true;
      }
      return false;
    });
  }

  function syncProtectedDeleteLock() {
    const item = state.radar.selectedItem;
    const delBtn = $("#btn-insp-delete");
    if (!item) return;

    const osHardLocked = isCriticalOsPath(item.path);
    const isRedUserItem = Boolean(item.dev_shield || item.ai_games_protected);

    if (osHardLocked) {
      delBtn.disabled = true;
      delBtn.innerHTML = `<span>🔒</span> Bloqueado por Segurança do Windows`;
      $("#confirm-delete-bar").classList.add("hidden");
      delBtn.classList.remove("hidden");
    } else if (isRedUserItem) {
      delBtn.disabled = false;
      delBtn.innerHTML = `<span>⚠️</span> Excluir Mesmo Assim`;
    } else {
      delBtn.disabled = false;
      delBtn.innerHTML = `<span>🗑️</span> Excluir Permanentemente (100% Automático)`;
    }
  }

  function openInspector(item) {
    state.radar.selectedItem = item;
    const drawer = $("#inspector-drawer");
    drawer.classList.remove("closed");

    // Reset 1-click delete confirmation bar & AI verdict card
    $("#btn-insp-delete").classList.remove("hidden");
    $("#confirm-delete-bar").classList.add("hidden");
    $("#insp-ai-card").classList.add("hidden");
    $("#btn-insp-ai-analyze").disabled = false;
    $("#btn-insp-ai-analyze").innerHTML = `<span>🧠</span> Explicar e Avaliar Risco com IA`;
    $("#btn-insp-ai-analyze").classList.toggle("hidden", Boolean(item.is_aggregate));

    $("#insp-icon").textContent = item.ai_games_protected
      ? "🤖"
      : item.dev_shield
      ? "🛡️"
      : item.is_dir
      ? "📁"
      : "📄";
    $("#insp-name").textContent = item.name;
    $("#insp-category").textContent = item.category || (item.is_dir ? "Pasta" : "Arquivo");
    $("#insp-path").textContent = item.path;
    $("#insp-size-gb").textContent = `${item.size_gb} GB`;
    $("#insp-size-mb").textContent = `${formatNumber(item.size_mb)} MB`;
    $("#insp-files").textContent = formatNumber(item.file_count);
    $("#insp-type").textContent = item.is_dir ? "Diretório" : "Arquivo único";
    $("#insp-last-access").textContent = item.last_accessed_str || "Desconhecida";
    $("#insp-days-ago").textContent =
      item.days_since_access === 0 ? "Acessado hoje" : `Sem acesso há ${item.days_since_access} dias`;

    // Badges
    const badges = $("#insp-badges");
    badges.innerHTML = "";
    if (item.dev_shield) {
      badges.innerHTML += `<span class="badge-chip emerald">🔴 Projeto Dev</span>`;
    }
    if (item.ai_games_protected || item.category === "Modelos IA / Jogos") {
      badges.innerHTML += `<span class="badge-chip indigo">🔴 Modelos IA / Jogos</span>`;
    }
    if (item.is_forgotten) {
      badges.innerHTML += `<span class="badge-chip amber">🟡 Esquecido (+${item.days_since_access}d)</span>`;
    }
    if (item.size_bytes >= 1024 ** 3 && !item.is_dir) {
      badges.innerHTML += `<span class="badge-chip cyan">📦 Arquivo Gigante</span>`;
    }

    // Callouts (Red visual alerts with total user control; only Windows OS stays locked)
    const devWarn = $("#insp-dev-warning");
    if (item.dev_shield) {
      devWarn.classList.remove("hidden");
      $("#insp-dev-markers-text").textContent =
        `Marcadores encontrados: ${(item.dev_markers || []).join(", ")}. Você tem controle total — clique em "Excluir Mesmo Assim" se desejar apagar este projeto.`;
    } else {
      devWarn.classList.add("hidden");
    }

    const aiGamesWarn = $("#insp-ai-games-warning");
    if (item.ai_games_protected) {
      aiGamesWarn.classList.remove("hidden");
      $("#insp-ai-games-text").textContent =
        `${item.ai_games_label || "Modelos IA / Jogos"} — Alerta vermelho informativo. Use "Excluir Mesmo Assim" para remover com 1 clique de confirmação.`;
    } else {
      aiGamesWarn.classList.add("hidden");
    }

    $("#insp-sys-warning").classList.toggle("hidden", !isCriticalOsPath(item.path));

    const exploreBtn = $("#btn-insp-explore");
    exploreBtn.classList.toggle("hidden", !(item.is_dir && item.has_children && !item.is_aggregate));

    // Smart Move Advisor Box (SSD C: -> HD D:)
    const moveBox = $("#insp-move-box");
    const moveBtn = $("#btn-insp-move-d");
    const forceLink = $("#btn-insp-force-move");
    if (moveBox && item.move_applicable && !item.is_aggregate) {
      const safety = item.move_safety || "yellow";
      moveBox.classList.remove("hidden", "move-green", "move-yellow", "move-red");
      moveBox.classList.add(`move-${safety}`);

      const mBadge = $("#insp-move-badge");
      mBadge.className = `traffic-badge ${safety}`;
      mBadge.textContent =
        safety === "green"
          ? "🟢 Mover com Segurança"
          : safety === "yellow"
          ? "🟡 Mover com Atenção"
          : "🔴 Manter no SSD";

      $("#insp-move-reason").textContent = item.move_reason || "";
      moveBtn.className = `btn-action btn-move-${safety}`;
      moveBtn.textContent = item.move_btn_label || "📦 Mover para HD D:";
      moveBtn.disabled = safety === "red";
      moveBtn.dataset.forceUnlocked = "0";

      // Discreet force-move option ONLY for non-OS red items
      const canForce = safety === "red" && !item.move_os_hard_blocked;
      forceLink.classList.toggle("hidden", !canForce);
      forceLink.textContent = "Forçar movimentação mesmo assim";
    } else if (moveBox) {
      moveBox.classList.add("hidden");
    }

    $("#delete-zone").classList.toggle("hidden", Boolean(item.is_aggregate));
    syncProtectedDeleteLock();
  }

  function closeInspector() {
    state.radar.selectedItem = null;
    $("#inspector-drawer").classList.add("closed");
    d3.selectAll(".bubble-node").classed("selected", false);
  }

  async function executePermanentDelete() {
    const item = state.radar.selectedItem;
    if (!item || item.is_aggregate) return;

    const yesBtn = $("#btn-confirm-delete-yes");
    yesBtn.disabled = true;
    yesBtn.textContent = "Excluindo...";

    try {
      const res = await apiFetch("/api/storage/delete", {
        method: "POST",
        body: JSON.stringify({ path: item.path, use_trash: true }),
      });

      const methodTxt = res.method === "recycle_bin" ? "enviado à Lixeira (recuperável)" : "excluído";
      showToast(
        `🗑️ ${item.name} ${methodTxt}! ${formatBytes(res.freed_bytes)} liberados.`,
        res.partial ? "warn" : "success",
        4400
      );

      closeInspector();
      refreshDeletionHistory();

      // Instant bubble recalculation from updated backend cache!
      if (state.radar.currentPath) {
        await fetchAndRenderNode(state.radar.currentPath);
      }
      pollTelemetry();
    } catch (err) {
      showToast(`Não foi possível excluir: ${err.message}`, "error", 4800);
    } finally {
      yesBtn.disabled = false;
      yesBtn.textContent = "⚠️ Confirmar Exclusão Definitiva (1 Clique)";
      $("#btn-insp-delete").classList.remove("hidden");
      $("#confirm-delete-bar").classList.add("hidden");
    }
  }

  // ---------------------------------------------------------------------------
  // EVENT LISTENERS & INITIALIZATION
  // ---------------------------------------------------------------------------
  function bindEvents() {
    // Sidebar navigation
    $$(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    $("#btn-open-whitelist-quick").addEventListener("click", () => switchView("whitelist"));

    // Disk C: and D: quick jump to Radar
    $("#card-disk-c").addEventListener("click", () => {
      switchView("radar");
      openRadarPath("C:\\");
    });
    $("#card-disk-d").addEventListener("click", () => {
      const path = $("#card-disk-d").dataset.drivePath || "D:\\";
      switchView("radar");
      openRadarPath(path);
    });

    // Cleaner actions
    $("#btn-dar-geral").addEventListener("click", runDarGeral);
    $("#btn-close-report").addEventListener("click", () => $("#post-clean-report").classList.add("hidden"));
    $("#toggle-turbo").addEventListener("change", (e) => toggleTurboMode(e.target.checked));
    $("#toggle-ram-autopilot").addEventListener("change", (e) => toggleRamAutoPilot(e.target.checked));

    // Startup Manager actions
    $("#btn-refresh-startup").addEventListener("click", loadStartupItems);
    $("#input-filter-startup").addEventListener("input", renderStartupTable);

    // Controle Pro actions (On-demand ports/locks, priority governor, 7-day peak history)
    bindProToolsEvents();

    // Whitelist actions
    $("#btn-refresh-whitelist").addEventListener("click", loadWhitelist);
    $("#btn-add-exe").addEventListener("click", () => addWhitelistExe($("#input-new-exe").value));
    $("#input-new-exe").addEventListener("keydown", (e) => {
      if (e.key === "Enter") addWhitelistExe(e.target.value);
    });
    $("#input-filter-procs").addEventListener("input", renderRunningProcsTable);

    // Radar toolbar
    $("#btn-radar-back").addEventListener("click", () => {
      if (state.radar.history.length > 0) {
        const prev = state.radar.history.pop();
        openRadarPath(prev);
      } else {
        loadRadarDrives();
      }
    });

    $("#btn-radar-rescan").addEventListener("click", () => {
      if (state.radar.level === "node" && state.radar.currentPath) {
        openRadarPath(state.radar.currentPath, { forceRescan: true });
      } else {
        loadRadarDrives();
      }
    });

    $$(".filter-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        $$(".filter-pill").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.radar.filterMode = btn.dataset.filter;
        if (state.radar.level === "node" && state.radar.currentPath) {
          fetchAndRenderNode(state.radar.currentPath);
        } else {
          showToast("Clique em Disco C: ou Disco D: para aplicar o filtro inteligente.", "info");
        }
      });
    });

    $("#forgotten-days-select").addEventListener("change", (e) => {
      state.radar.forgottenDays = parseInt(e.target.value, 10) || 30;
      if (state.radar.level === "node" && state.radar.currentPath) {
        fetchAndRenderNode(state.radar.currentPath);
      }
    });

    $("#btn-reset-filter").addEventListener("click", () => {
      $$(".filter-pill").forEach((b) => b.classList.toggle("active", b.dataset.filter === "all"));
      state.radar.filterMode = "all";
      if (state.radar.level === "node" && state.radar.currentPath) {
        fetchAndRenderNode(state.radar.currentPath);
      }
    });

    // Inspector actions
    $("#btn-close-inspector").addEventListener("click", closeInspector);
    $("#btn-copy-path").addEventListener("click", () => {
      const path = $("#insp-path").textContent;
      if (navigator.clipboard) {
        navigator.clipboard.writeText(path).then(() => showToast("Caminho copiado!", "info", 1800));
      }
    });
    $("#btn-insp-explore").addEventListener("click", () => {
      if (state.radar.selectedItem && state.radar.selectedItem.is_dir) {
        openRadarPath(state.radar.selectedItem.path);
      }
    });
    $("#btn-insp-explorer").addEventListener("click", async () => {
      if (!state.radar.selectedItem) return;
      try {
        await apiFetch("/api/storage/open-explorer", {
          method: "POST",
          body: JSON.stringify({ path: state.radar.selectedItem.path }),
        });
      } catch (err) {
        showToast(err.message, "error");
      }
    });
    $("#btn-insp-delete").addEventListener("click", () => {
      if ($("#btn-insp-delete").disabled) return;
      $("#btn-insp-delete").classList.add("hidden");
      $("#confirm-delete-bar").classList.remove("hidden");
    });
    $("#btn-confirm-delete-cancel").addEventListener("click", () => {
      $("#confirm-delete-bar").classList.add("hidden");
      $("#btn-insp-delete").classList.remove("hidden");
    });
    $("#btn-confirm-delete-yes").addEventListener("click", executePermanentDelete);

    $("#btn-insp-move-d").addEventListener("click", () => {
      const it = state.radar.selectedItem;
      const btn = $("#btn-insp-move-d");
      if (!it || !it.move_applicable || btn.disabled) return;
      const force = btn.dataset.forceUnlocked === "1";
      moveItemToHdD(it.path, force, btn);
    });
    $("#btn-insp-force-move").addEventListener("click", () => {
      const it = state.radar.selectedItem;
      if (!it || it.move_os_hard_blocked) return;
      const btn = $("#btn-insp-move-d");
      btn.disabled = false;
      btn.dataset.forceUnlocked = "1";
      btn.className = "btn-action btn-move-yellow";
      btn.textContent = "⚠️ Confirmar Movimentação Forçada p/ HD D:";
      $("#btn-insp-force-move").classList.add("hidden");
    });
    $("#btn-insp-ai-analyze").addEventListener("click", analyzeSelectedBubbleWithAI);
    $("#btn-diagnose-bottleneck").addEventListener("click", diagnoseBottleneck);
    $("#btn-close-xray").addEventListener("click", () => $("#bottleneck-card").classList.add("hidden"));
    $("#btn-relieve-bottleneck").addEventListener("click", relieveBottleneck);
    $("#btn-start-dup-scan").addEventListener("click", startDuplicateScan);
    $("#btn-clean-ssdc-all").addEventListener("click", cleanSuggestedSsdCCopies);

    // Dry-Run toggle & Process confirmation modal listeners
    $("#opt-dry-run")?.addEventListener("change", syncDryRunButtonUI);
    $("#btn-close-proc-modal")?.addEventListener("click", closeProcessConfirmModal);
    $("#btn-proc-modal-skip")?.addEventListener("click", () => {
      closeProcessConfirmModal();
      runDarGeral({ confirmedProcessPids: [], skipProcessConfirmation: true });
    });
    $("#btn-proc-modal-confirm")?.addEventListener("click", () => {
      const selectedPids = $$(".modal-proc-chk:checked").map((el) => parseInt(el.value, 10)).filter((n) => !Number.isNaN(n));
      closeProcessConfirmModal();
      runDarGeral({ confirmedProcessPids: selectedPids, skipProcessConfirmation: true });
    });

    // Before/After & Weekly Schedule listeners
    $("#btn-reset-baseline")?.addEventListener("click", resetBaselineMetrics);
    $("#toggle-weekly-schedule")?.addEventListener("change", (e) => toggleWeeklySchedule(e.target.checked));

    // Notebook Health & Advanced System Cleanup listeners
    $("#btn-refresh-health")?.addEventListener("click", () => {
      loadNotebookHealth();
      loadAdvancedCleanOptions();
      loadDefenderStatus();
      loadRecentDownloads();
      loadProcessAlerts();
    });
    $("#btn-run-ssd-trim")?.addEventListener("click", runSsdTrim);
    $("#btn-adv-clean-dryrun")?.addEventListener("click", () => runAdvancedClean(true));
    $("#btn-adv-clean-run")?.addEventListener("click", () => runAdvancedClean(false));

    // Security & Gaming/AI Boost listeners
    $("#btn-gaming-prepare")?.addEventListener("click", runGamingPrepare);
    $("#btn-defender-quick")?.addEventListener("click", () => startDefenderScan("quick"));
    $("#btn-defender-downloads")?.addEventListener("click", () => startDefenderScan("downloads"));
    $("#btn-refresh-downloads")?.addEventListener("click", loadRecentDownloads);
    $("#btn-refresh-proc-alerts")?.addEventListener("click", loadProcessAlerts);

    // Unified 1-Click Total Optimization listeners
    $("#btn-refresh-startup-diag")?.addEventListener("click", loadStartupDiagnostics);
    $("#btn-total-opt-run")?.addEventListener("click", runTotalOptimization);
    $("#btn-game-mode-toggle")?.addEventListener("click", toggleGameMode);
    $("#btn-footer-hide")?.addEventListener("click", () => {
      $("#smart-footer-bar")?.classList.add("hidden");
    });
    loadGameModeStatus();
    $("#btn-close-total-summary")?.addEventListener("click", () => $("#total-opt-summary")?.classList.add("hidden"));
    $("#btn-total-undo-trash")?.addEventListener("click", undoLastDeletion);
    $("#btn-total-restart-step1")?.addEventListener("click", () => {
      $("#btn-total-restart-step1")?.classList.add("hidden");
      $("#total-restart-confirm")?.classList.remove("hidden");
    });
    $("#btn-total-restart-cancel")?.addEventListener("click", () => {
      $("#total-restart-confirm")?.classList.add("hidden");
      $("#btn-total-restart-step1")?.classList.remove("hidden");
    });
    $("#btn-total-restart-confirm")?.addEventListener("click", executeRestartWindows);

    // Advisor Feed & Guided Assistant Widget listeners
    $("#btn-undo-last-delete").addEventListener("click", undoLastDeletion);
    $("#btn-radar-undo").addEventListener("click", undoLastDeletion);
    $("#btn-scan-advisor").addEventListener("click", startAdvisorScan);
    $("#btn-guided-scan").addEventListener("click", startAdvisorScan);
    $("#btn-clean-all-green").addEventListener("click", cleanAllGreenCards);
    $$(".adv-filter").forEach((b) => {
      b.addEventListener("click", () => {
        $$(".adv-filter").forEach((x) => x.classList.remove("active"));
        b.classList.add("active");
        state.advisor.filter = b.dataset.advFilter;
        if (state.advisor.latest) renderAdvisorFeed(state.advisor.latest);
      });
    });

    $("#guided-header").addEventListener("click", toggleGuidedWidget);
    $("#btn-guided-header-trigger")?.addEventListener("click", toggleGuidedWidget);
    $("#btn-guided-migrate").addEventListener("click", () => {
      const cur = getCurrentGuidedCard();
      if (cur && cur.move_applicable && cur.move_safety !== "red") {
        moveItemToHdD(cur.path, false, $("#btn-guided-migrate"));
      }
    });
    $("#btn-guided-delete").addEventListener("click", onGuidedDeleteClick);
    $("#btn-guided-confirm-red").addEventListener("click", () => guidedDeleteAndNext(true));
    $("#btn-guided-cancel-red").addEventListener("click", () => {
      $("#guided-red-confirm").classList.add("hidden");
      $("#guided-actions").classList.remove("hidden");
    });
    $("#btn-guided-skip").addEventListener("click", guidedSkipCurrent);
    $("#btn-guided-radar").addEventListener("click", () => {
      const cur = getCurrentGuidedCard();
      if (cur) focusItemInRadar(cur.path, cur.parent_path);
    });
    $("#smart-footer-click-expand").addEventListener("click", () => toggleGuidedWidget());
    $("#btn-footer-clean-best").addEventListener("click", cleanBestOptionsFromFooter);
    $("#btn-footer-rescan").addEventListener("click", () => startAdvisorScan({ silentAuto: false }));

    // Responsive Radar resize
    const stageEl = $("#radar-stage");
    let resizeTimer = null;
    if (typeof ResizeObserver !== "undefined") {
      new ResizeObserver(() => {
        if (state.currentView !== "radar") return;
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(() => {
          if (state.radar.level === "drives" && state.radar.drives.length) {
            renderDriveBubbles(state.radar.drives);
          } else if (state.radar.level === "node" && state.radar.nodes.length) {
            renderRadarBubbles(state.radar.nodes);
          }
        }, 180);
      }).observe(stageEl);
    }
  }

  // ---------------------------------------------------------------------------
  // EXTERNAL AI LAYER (NVIDIA API + SAFE LOCAL HEURISTIC FALLBACK)
  // ---------------------------------------------------------------------------
  async function checkOllamaStatus() {
    try {
      const st = await apiFetch("/api/ai/status");
      const badge = $("#ollama-badge");
      const dot = $("#ollama-dot");
      const txt = $("#ollama-badge-text");
      const modelEl = $("#ollama-ram-live");
      const shortModel = st.selected_model ? st.selected_model.split("/").pop() : "Heurístico";

      if (st.configured && st.online) {
        badge.classList.add("online");
        dot.className = "pulse-dot emerald";
        txt.textContent = "IA: NVIDIA API";
        if (modelEl) modelEl.textContent = shortModel;
      } else if (st.configured) {
        badge.classList.remove("online");
        dot.className = "pulse-dot amber";
        txt.textContent = "IA: NVIDIA API (Fallback)";
        if (modelEl) modelEl.textContent = "Offline • Heurístico";
      } else {
        badge.classList.remove("online");
        dot.className = "pulse-dot indigo";
        txt.textContent = "IA: Heurístico Local";
        if (modelEl) modelEl.textContent = "Sem chave NVIDIA";
      }
    } catch {
      // Ignore transient failure
    }
  }

  // Feature 1: Bubble AI Auditor ("Explicar e Avaliar Risco com IA")
  async function analyzeSelectedBubbleWithAI() {
    const item = state.radar.selectedItem;
    if (!item || item.is_aggregate) return;

    const btn = $("#btn-insp-ai-analyze");
    const card = $("#insp-ai-card");
    btn.disabled = true;
    btn.innerHTML = `<span>⏳</span> Analisando metadados com IA (2m)...`;

    try {
      const res = await apiFetch("/api/ai/analyze-path", {
        method: "POST",
        body: JSON.stringify({ path: item.path }),
      });

      card.classList.remove("hidden");

      const riskEl = $("#insp-ai-risk");
      const riskText = res.nivel_risco || "Atenção";
      riskEl.textContent = riskText;
      const rl = riskText.toLowerCase();
      riskEl.className = `ai-risk-pill ${
        rl.includes("segur") ? "seguro" : rl.includes("crít") || rl.includes("crit") ? "critico" : "atencao"
      }`;

      $("#insp-ai-engine").textContent =
        res.source === "nvidia"
          ? `⚡ NVIDIA API • ${(res.model || "").split("/").pop()}`
          : "⚙️ Heurístico Local";
      $("#insp-ai-what").textContent = res.o_que_e || "--";
      $("#insp-ai-impact").textContent = res.impacto_estimado || "--";

      const extWrap = $("#insp-ai-exts");
      extWrap.innerHTML = "";
      (res.metadata?.top_extensions || []).forEach((e) => {
        const chip = document.createElement("span");
        chip.className = "ai-ext-chip";
        chip.textContent = `${e.ext} (${e.count})`;
        extWrap.appendChild(chip);
      });

      checkOllamaStatus();
    } catch (err) {
      showToast(`Erro na análise IA: ${err.message}`, "error");
    } finally {
      btn.disabled = false;
      btn.innerHTML = `<span>🧠</span> Reanalisar Risco com IA`;
    }
  }

  // Feature 3: Instant Bottleneck X-Ray ("Diagnosticar Lentidão")
  async function diagnoseBottleneck() {
    const btn = $("#btn-diagnose-bottleneck");
    const card = $("#bottleneck-card");
    const loading = $("#xray-loading");
    const body = $("#xray-body");

    btn.disabled = true;
    card.classList.remove("hidden");
    loading.classList.remove("hidden");
    body.classList.add("hidden");
    card.scrollIntoView({ behavior: "smooth", block: "nearest" });

    try {
      const data = await apiFetch("/api/ai/diagnose-bottleneck", { method: "POST" });
      state.lastBottleneck = data;

      loading.classList.add("hidden");
      body.classList.remove("hidden");

      const sev = data.severidade || "Normal";
      const sevEl = $("#xray-severity");
      sevEl.textContent = `${sev} • ${data.bottleneck_type}`;
      sevEl.className = `sev-pill ${
        sev.toLowerCase().includes("crít") || sev.toLowerCase().includes("crit")
          ? "critico"
          : sev.toLowerCase().includes("mod")
          ? "moderado"
          : "normal"
      }`;

      $("#xray-source").textContent =
        data.source === "nvidia"
          ? `⚡ NVIDIA API: ${(data.model || "").split("/").pop()}`
          : "⚙️ Diagnóstico Heurístico Local";
      $("#xray-meta").textContent = `Snapshot às ${data.timestamp} • CPU ${data.system.cpu_percent}% • RAM ${data.system.ram_percent}% (${data.system.ram_used_gb}/${data.system.ram_total_gb} GB)`;
      $("#xray-root-cause").textContent = data.causa_raiz;
      $("#xray-recommendation").textContent = data.recomendacao;

      const reliefBtn = $("#btn-relieve-bottleneck");
      reliefBtn.disabled = false;
      reliefBtn.textContent = data.quick_action?.label || "🎯 Aliviar Gargalo Agora";

      const tbody = $("#xray-procs-tbody");
      tbody.innerHTML = "";
      (data.top_processes || []).forEach((p) => {
        const shieldBadge =
          p.shield === "ai_docker"
            ? "🤖 IA / Docker"
            : p.shield === "dev_web"
            ? "💻 Dev / Vercel"
            : p.shield === "core"
            ? "🔒 Windows"
            : p.shield === "active_window"
            ? "🪟 Janela Ativa"
            : p.shield === "user_protected"
            ? "🛡️ Protegido"
            : "⚠️ Ocioso Liberável";

        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td class="proc-exe">${p.name} <small style="color:#64748b">#${p.pid}</small></td>
          <td class="proc-ram">${p.cpu_percent}%</td>
          <td class="proc-ram">${p.ram_mb.toFixed(1)} MB</td>
          <td class="proc-ram">${p.disk_io_mb_s.toFixed(2)} MB/s</td>
          <td>${shieldBadge}</td>
        `;
        tbody.appendChild(tr);
      });

      checkOllamaStatus();
    } catch (err) {
      loading.classList.add("hidden");
      showToast(`Erro no Raio-X de Lentidão: ${err.message}`, "error");
    } finally {
      btn.disabled = false;
    }
  }

  async function relieveBottleneck() {
    const diag = state.lastBottleneck;
    if (!diag) return;

    const btn = $("#btn-relieve-bottleneck");
    btn.disabled = true;
    btn.textContent = "⏳ Aliviando gargalo com segurança...";

    try {
      const res = await apiFetch("/api/ai/relieve-bottleneck", {
        method: "POST",
        body: JSON.stringify({
          target_pids: diag.quick_action?.target_pids || [],
          pause_wsearch: Boolean(diag.quick_action?.pause_wsearch),
        }),
      });

      showToast(
        `✅ Gargalo aliviado! ${res.closed_count} processo(s) ocioso(s) encerrado(s) e ${formatBytes(res.ram_freed_bytes)} de RAM liberados (${res.ram_before_percent}% → ${res.ram_after_percent}%).`,
        "success",
        4800
      );
      btn.textContent = "✓ Gargalo Aliviado (IA/Dev 100% intactos)";
      pollTelemetry();
    } catch (err) {
      btn.disabled = false;
      btn.textContent = diag.quick_action?.label || "🎯 Aliviar Gargalo Agora";
      showToast(`Erro ao aliviar gargalo: ${err.message}`, "error");
    }
  }

  // Feature 2: Giant Duplicate Scanner (> 500 MB)
  async function loadLatestDuplicates() {
    try {
      const data = await apiFetch("/api/duplicates/latest");
      if (data.has_scan) {
        renderDuplicatesReport(data);
      }
    } catch {
      // Ignore
    }
  }

  async function startDuplicateScan() {
    const btn = $("#btn-start-dup-scan");
    const prog = $("#dup-progress");
    const minMb = parseInt($("#dup-min-mb").value, 10) || 500;

    btn.disabled = true;
    prog.classList.remove("hidden");
    $("#dup-progress-phase").textContent = `Mapeando arquivos acima de ${minMb} MB em C: e D:...`;
    $("#dup-progress-path").textContent = "Iniciando os.scandir...";
    $("#dup-progress-stats").textContent = "0 arquivos";

    try {
      const job = await apiFetch("/api/duplicates/scan", {
        method: "POST",
        body: JSON.stringify({ min_mb: minMb }),
      });

      if (state.duplicates.activePoll) clearInterval(state.duplicates.activePoll);
      state.duplicates.activePoll = setInterval(async () => {
        try {
          const st = await apiFetch(`/api/duplicates/scan/${job.scan_id}`);
          $("#dup-progress-phase").textContent = st.phase || "Analisando...";
          $("#dup-progress-path").textContent = st.current_folder || "";
          $("#dup-progress-stats").textContent = `${formatNumber(st.files_checked)} arquivos • ${st.large_files_found} gigantes • ${st.hashed_count}/${st.candidates_to_hash} BLAKE2b (${st.elapsed_seconds}s)`;

          if (st.status === "done") {
            clearInterval(state.duplicates.activePoll);
            state.duplicates.activePoll = null;
            prog.classList.add("hidden");
            btn.disabled = false;
            renderDuplicatesReport(st);
            showToast(
              st.groups_count > 0
                ? `♊ ${st.groups_count} grupo(s) de duplicatas encontrados (${st.total_wasted_gb} GB desperdiçados)!`
                : `✅ Nenhuma duplicata gigante (> ${minMb} MB) encontrada entre C: e D:!`,
              st.groups_count > 0 ? "warn" : "success",
              4200
            );
          } else if (st.status === "error") {
            clearInterval(state.duplicates.activePoll);
            state.duplicates.activePoll = null;
            prog.classList.add("hidden");
            btn.disabled = false;
            showToast(`Erro na varredura de duplicatas: ${st.error}`, "error");
          }
        } catch {
          clearInterval(state.duplicates.activePoll);
          state.duplicates.activePoll = null;
          prog.classList.add("hidden");
          btn.disabled = false;
        }
      }, 240);
    } catch (err) {
      prog.classList.add("hidden");
      btn.disabled = false;
      showToast(err.message, "error");
    }
  }

  function renderDuplicatesReport(data) {
    state.duplicates.latest = data;
    $("#dup-kpi-groups").textContent = formatNumber(data.groups_count || 0);
    $("#dup-kpi-checked").textContent = `${formatNumber(data.files_checked || 0)} arquivos verificados em ${data.elapsed_seconds || 0}s`;
    $("#dup-kpi-wasted").textContent = `${(data.total_wasted_gb || 0).toFixed(2)} GB`;
    $("#dup-kpi-ssdc").textContent = `${(data.ssd_c_reclaimable_gb || 0).toFixed(2)} GB`;

    const cleanSsdBtn = $("#btn-clean-ssdc-all");
    const suggestedSsdPaths = [];
    (data.groups || []).forEach((g) => {
      (g.files || []).forEach((f) => {
        if (f.recommended_delete && f.drive === "C:") suggestedSsdPaths.push(f.path);
      });
    });
    cleanSsdBtn.classList.toggle("hidden", suggestedSsdPaths.length === 0);
    cleanSsdBtn.textContent = `🧹 Apagar ${suggestedSsdPaths.length} Cópia(s) no SSD C: (${(data.ssd_c_reclaimable_gb || 0).toFixed(2)} GB)`;

    const list = $("#dup-groups-list");
    list.innerHTML = "";

    if (!data.groups || data.groups.length === 0) {
      list.innerHTML = `
        <div class="dup-empty-state glass-panel">
          <span class="empty-icon">✨</span>
          <h3>Sem duplicatas gigantes (> ${data.min_mb || 500} MB)</h3>
          <p>Seus discos C: e D: não possuem cópias gigantes redundantes acima deste limite.</p>
        </div>
      `;
      return;
    }

    data.groups.forEach((group) => {
      const card = document.createElement("div");
      card.className = `dup-group-card glass-panel ${group.cross_drive ? "cross-drive" : ""}`;

      const copiesHtml = (group.files || [])
        .map((f) => {
          const driveTagClass = f.drive === "C:" ? "cyan" : "emerald";
          const driveLabel = f.drive === "C:" ? "SSD C:" : `DISCO ${f.drive}`;
          const recBadge = f.recommended_delete
            ? `<span class="badge-chip amber">🎯 Sugerido Apagar (Preservar C:)</span>`
            : f.recommended_keep
            ? `<span class="badge-chip emerald">✓ Manter Cópia</span>`
            : "";
          const aiBadge = f.ai_games_protected
            ? `<span class="badge-chip indigo">🤖 ${f.ai_games_label}</span>`
            : "";
          const rowClass = f.recommended_delete ? "rec-delete" : f.recommended_keep ? "rec-keep" : "";

          return `
            <div class="dup-copy-row ${rowClass}">
              <div class="dup-copy-info">
                <div class="dup-copy-path-row">
                  <span class="disk-tag ${driveTagClass}">${driveLabel}</span>
                  ${recBadge}
                  ${aiBadge}
                </div>
                <div class="dup-copy-path">${f.path}</div>
                <div class="dup-copy-meta">Modificado: ${f.modified_str} • ${f.recommendation_reason || ""}</div>
              </div>
              <div class="dup-copy-actions">
                <button class="btn-glass compact" data-dup-explore="${encodeURIComponent(f.path)}" title="Abrir no Explorer">🗂️</button>
                <button class="btn-dup-del" data-dup-del="${encodeURIComponent(f.path)}" ${f.system_protected ? "disabled" : ""}>🗑️ Apagar</button>
              </div>
            </div>
          `;
        })
        .join("");

      card.innerHTML = `
        <div class="dup-group-header">
          <div class="dup-group-title">
            <h3>${group.sample_name}</h3>
            <span class="dup-hash-pill">BLAKE2b: ${group.hash_short}</span>
            ${group.cross_drive ? `<span class="badge-chip amber">C: ↔ D:</span>` : ""}
          </div>
          <span class="dup-wasted-badge">${group.copies_count}× ${formatBytes(group.size_bytes)} • Desperdício: ${formatBytes(group.wasted_bytes)}</span>
        </div>
        <div class="dup-copies-list">${copiesHtml}</div>
      `;

      card.querySelectorAll("[data-dup-explore]").forEach((b) => {
        b.addEventListener("click", async () => {
          const p = decodeURIComponent(b.dataset.dupExplore);
          try {
            await apiFetch("/api/storage/open-explorer", {
              method: "POST",
              body: JSON.stringify({ path: p }),
            });
          } catch (err) {
            showToast(err.message, "error");
          }
        });
      });

      card.querySelectorAll("[data-dup-del]").forEach((b) => {
        b.addEventListener("click", () => {
          const p = decodeURIComponent(b.dataset.dupDel);
          deleteDuplicatePaths([p], b);
        });
      });

      list.appendChild(card);
    });
  }

  async function cleanSuggestedSsdCCopies() {
    const latest = state.duplicates.latest;
    if (!latest || !latest.groups) return;
    const targets = [];
    latest.groups.forEach((g) => {
      (g.files || []).forEach((f) => {
        if (f.recommended_delete && f.drive === "C:") targets.push(f.path);
      });
    });
    if (targets.length === 0) return;
    await deleteDuplicatePaths(targets, $("#btn-clean-ssdc-all"));
  }

  async function deleteDuplicatePaths(paths, triggerBtn) {
    if (triggerBtn) {
      triggerBtn.disabled = true;
      triggerBtn.textContent = "Apagando...";
    }
    try {
      const res = await apiFetch("/api/duplicates/delete", {
        method: "POST",
        body: JSON.stringify({ paths }),
      });
      if (res.deleted_count > 0) {
        showToast(
          `🗑️ ${res.deleted_count} duplicata(s) removida(s)! ${formatBytes(res.freed_bytes)} recuperados.`,
          "success",
          4200
        );
      }
      if (res.errors && res.errors.length > 0) {
        showToast(res.errors[0], "warn", 4500);
      }
      if (res.latest_scan) {
        renderDuplicatesReport(res.latest_scan);
      }
      pollTelemetry();
    } catch (err) {
      showToast(`Erro ao apagar duplicata: ${err.message}`, "error");
      if (triggerBtn) triggerBtn.disabled = false;
    }
  }

  // ---------------------------------------------------------------------------
  // SMART RECOMMENDATIONS FEED (TRAFFIC LIGHT) & FLOATING GUIDED QUEUE WIDGET
  // ---------------------------------------------------------------------------
  function focusItemInRadar(targetPath, parentPath) {
    const destParent = parentPath || targetPath;
    state.radar.pendingFocusPath = targetPath;
    switchView("radar");
    // Reset filter to "all" so target bubble is guaranteed visible
    state.radar.filterMode = "all";
    $$(".filter-pill").forEach((b) => b.classList.toggle("active", b.dataset.filter === "all"));
    openRadarPath(destParent);
  }

  function toggleGuidedWidget() {
    const widget = $("#guided-assistant-widget");
    state.advisor.expanded = !state.advisor.expanded;
    widget.classList.toggle("minimized", !state.advisor.expanded);
    $("#btn-guided-header-trigger")?.classList.toggle("active", state.advisor.expanded);
  }

  function expandGuidedWidget() {
    state.advisor.expanded = true;
    $("#guided-assistant-widget").classList.remove("minimized");
    $("#btn-guided-header-trigger")?.classList.add("active");
  }

  function setSmartFooterState(mode, customText = null) {
    const bar = $("#smart-footer-bar");
    const stateEl = $("#smart-footer-state");
    const dotEl = $("#smart-footer-dot");
    const txtEl = $("#smart-footer-text");
    if (!bar || !stateEl) return;

    bar.classList.remove("state-running", "state-done");
    stateEl.classList.remove("idle", "running", "done");

    if (mode === "running") {
      bar.classList.add("state-running");
      stateEl.classList.add("running");
      stateEl.textContent = "Em andamento";
      if (dotEl) dotEl.className = "pulse-dot amber";
      if (customText && txtEl) txtEl.textContent = customText;
    } else if (mode === "done") {
      bar.classList.add("state-done");
      stateEl.classList.add("done");
      stateEl.textContent = "Concluída";
      if (dotEl) dotEl.className = "pulse-dot emerald";
      if (customText && txtEl) txtEl.textContent = customText;
    } else {
      stateEl.classList.add("idle");
      stateEl.textContent = "Pronto";
      if (dotEl) dotEl.className = "pulse-dot emerald";
      if (customText && txtEl) txtEl.textContent = customText;
    }
  }

  function getActiveGuidedQueue() {
    const data = state.advisor.latest;
    if (!data || !data.cards) return [];
    // Curated Priority:
    // 0: SSD C: Green Best Delete Options
    // 1: SSD C: Green Safe Move to HD D: (e.g. .ollama, huggingface, videos, ISOs)
    // 2: Disco D: Green Delete Options
    // 3: SSD C: Yellow (+60d / build caches / yellow move)
    // 4: Disco D: Yellow
    // 5: Red non-OS
    return data.cards
      .filter((c) => !state.advisor.skippedIds.has(c.id) && !c.os_locked)
      .sort((a, b) => {
        const tierOf = (c) => {
          const isC = c.drive === "C:";
          if (c.priority === "green" && isC) return 0;
          if (isC && c.move_safety === "green") return 1;
          if (c.priority === "green") return 2;
          if (c.priority === "yellow" && isC) return 3;
          if (c.priority === "yellow") return 4;
          return isC ? 5 : 6;
        };
        const td = tierOf(a) - tierOf(b);
        return td !== 0 ? td : b.size_bytes - a.size_bytes;
      });
  }

  function getCurrentGuidedCard() {
    const queue = getActiveGuidedQueue();
    if (queue.length === 0) return null;
    if (state.advisor.queueIndex >= queue.length) state.advisor.queueIndex = 0;
    return queue[state.advisor.queueIndex];
  }

  function renderSmartFooter(data) {
    const txtEl = $("#smart-footer-text");
    const dotEl = $("#smart-footer-dot");
    const cleanBtn = $("#btn-footer-clean-best");
    if (!data) {
      txtEl.textContent = "Curadoria automática do SSD C: e HD D: pronta • Clique para analisar";
      dotEl.className = "pulse-dot cyan";
      cleanBtn.classList.add("hidden");
      return;
    }

    const ssdCount = data.counts?.ssd_c_green || 0;
    const allGreenCount = data.counts?.green || 0;
    txtEl.textContent = data.footer_summary || "SSD C: e HD D: monitorados pelo Engenheiro de Armazenamento";

    if (ssdCount > 0) {
      dotEl.className = "pulse-dot amber";
      cleanBtn.classList.remove("hidden");
      cleanBtn.disabled = false;
      cleanBtn.textContent = `🧹 Limpar SSD C: (${data.ssd_c_junk_str || `${data.ssd_c_junk_gb} GB`})`;
    } else if (allGreenCount > 0) {
      dotEl.className = "pulse-dot emerald";
      cleanBtn.classList.remove("hidden");
      cleanBtn.disabled = false;
      cleanBtn.textContent = `🧹 Limpar ${allGreenCount} Opções (${formatBytes(data.green_reclaimable_bytes)})`;
    } else {
      dotEl.className = "pulse-dot emerald";
      cleanBtn.classList.add("hidden");
    }
  }

  async function cleanBestOptionsFromFooter() {
    const isDry = Boolean($("#opt-dry-run")?.checked);
    const btn = $("#btn-footer-clean-best");
    btn.disabled = true;
    btn.textContent = isDry ? "🧪 Simulando..." : "⏳ Limpando...";
    setSmartFooterState("running", isDry ? "Simulando limpeza das melhores opções..." : "Limpeza das melhores opções em andamento...");
    try {
      const res = await apiFetch("/api/advisor/delete", {
        method: "POST",
        body: JSON.stringify({ clean_best_options: true, dry_run: isDry }),
      });
      if (res.dry_run) {
        showToast(
          `🧪 Simulação (Dry-Run): ${res.deleted_count} item(ns) seriam limpos liberando ${formatBytes(res.freed_bytes)} (nada alterado).`,
          "warn",
          5200
        );
        btn.disabled = false;
        if (res.latest_scan) renderSmartFooter(res.latest_scan);
        setSmartFooterState("done", `Simulação concluída: ${formatBytes(res.freed_bytes)} previstos (nada alterado)`);
        return;
      }
      showToast(
        `✅ Curadoria executada! ${res.deleted_count} item(ns) inútil(is) removido(s) • ${formatBytes(res.freed_bytes)} recuperados!`,
        "success",
        4800
      );
      if (res.latest_scan) {
        renderAdvisorFeed(res.latest_scan);
        renderGuidedWidget();
      }
      setSmartFooterState("done", `Limpeza concluída • ${res.deleted_count} item(ns) removidos (${formatBytes(res.freed_bytes)})`);
      if (res.history) updateUndoButtonUI(res.history);
      loadBeforeAfterMetrics();
      pollTelemetry();
    } catch (err) {
      showToast(`Erro na limpeza rápida: ${err.message}`, "error");
      btn.disabled = false;
      setSmartFooterState("idle");
    }
  }

  function renderGuidedWidget() {
    const queue = getActiveGuidedQueue();
    const total = queue.length;
    const emptyEl = $("#guided-empty");
    const cardEl = $("#guided-card");
    const counterEl = $("#guided-counter");
    const triggerCounterEl = $("#guided-trigger-counter");

    if (total === 0) {
      counterEl.textContent = "0/0";
      if (triggerCounterEl) triggerCounterEl.textContent = "0/0";
      emptyEl.classList.remove("hidden");
      cardEl.classList.add("hidden");
      $("#guided-empty-msg").textContent = state.advisor.latest
        ? "🎉 Curadoria concluída! Todas as sugestões do SSD C: e HD D: foram revisadas."
        : "Clique abaixo para analisar o que presta vs. o que não presta no SSD C: e HD D:.";
      return;
    }

    if (state.advisor.queueIndex >= total) state.advisor.queueIndex = 0;
    const idx = state.advisor.queueIndex;
    const item = queue[idx];

    counterEl.textContent = `Sugestão ${idx + 1} de ${total}`;
    if (triggerCounterEl) triggerCounterEl.textContent = `${idx + 1}/${total}`;
    emptyEl.classList.add("hidden");
    cardEl.classList.remove("hidden");
    $("#guided-red-confirm").classList.add("hidden");
    $("#guided-actions").classList.remove("hidden");

    const badge = $("#guided-risk-badge");
    if (item.recommended_action === "move" && item.move_safety === "green") {
      badge.className = "traffic-badge green";
      badge.textContent = "📦 Melhor Mover p/ D:";
    } else if (item.is_best_ssd) {
      badge.className = "traffic-badge green";
      badge.textContent = "⭐ Melhor Opção SSD";
    } else if (item.priority === "green") {
      badge.className = "traffic-badge green";
      badge.textContent = "🟢 Lixo Real • Seguro";
    } else if (item.priority === "yellow") {
      badge.className = "traffic-badge yellow";
      badge.textContent =
        item.reason_code === "rebuildable_build_cache"
          ? "🟡 Cache Reconstruível"
          : `🟡 Órfão • +${item.days_since_access}d`;
    } else {
      badge.className = "traffic-badge red";
      badge.textContent = "🔴 Presta (Controle Total)";
    }

    const driveTag = $("#guided-drive-tag");
    if (driveTag) {
      const isC = item.drive === "C:";
      driveTag.className = `disk-tag ${isC ? "cyan" : "emerald"}`;
      driveTag.textContent = isC ? "SSD C:" : `DISCO ${item.drive || "D:"}`;
    }

    $("#guided-size").textContent = item.size_str || formatBytes(item.size_bytes);
    $("#guided-item-name").textContent = item.name;
    $("#guided-item-path").textContent = item.path;
    $("#guided-item-path").title = item.path;
    $("#guided-ai-tip").textContent =
      item.recommended_action === "move" && item.move_reason ? item.move_reason : item.ai_tip;

    const delBtn = $("#btn-guided-delete");
    delBtn.disabled = false;
    if (item.priority === "red") {
      delBtn.classList.add("red-mode");
      delBtn.textContent = "⚠️ Excluir";
    } else {
      delBtn.classList.remove("red-mode");
      delBtn.textContent = "✅ Excluir e Próximo";
    }

    const gMigBtn = $("#btn-guided-migrate");
    if (gMigBtn) {
      const showMove = Boolean(item.move_applicable && (item.move_safety === "green" || item.move_safety === "yellow"));
      gMigBtn.classList.toggle("hidden", !showMove);
      gMigBtn.disabled = false;
      if (item.move_safety === "green") {
        gMigBtn.className = "btn-move-green";
        gMigBtn.textContent = "📦 Mover p/ D: e Próximo";
      } else {
        gMigBtn.className = "btn-move-yellow";
        gMigBtn.textContent = "📦 Mover p/ D:";
      }
    }
  }

  function onGuidedDeleteClick() {
    const cur = getCurrentGuidedCard();
    if (!cur) return;
    if (cur.priority === "red") {
      $("#guided-actions").classList.add("hidden");
      $("#guided-red-confirm").classList.remove("hidden");
      return;
    }
    guidedDeleteAndNext(false);
  }

  async function guidedDeleteAndNext(fromRedConfirm) {
    const cur = getCurrentGuidedCard();
    if (!cur) return;
    const btn = fromRedConfirm ? $("#btn-guided-confirm-red") : $("#btn-guided-delete");
    btn.disabled = true;
    btn.textContent = "Excluindo...";

    try {
      const res = await apiFetch("/api/advisor/delete", {
        method: "POST",
        body: JSON.stringify({ paths: [cur.path] }),
      });

      if (res.deleted_count > 0) {
        showToast(`✅ ${cur.name} excluído! ${formatBytes(res.freed_bytes)} liberados.`, "success", 3500);
      } else if (res.errors && res.errors.length) {
        showToast(res.errors[0], "warn", 4000);
        state.advisor.skippedIds.add(cur.id);
      }

      if (res.latest_scan) {
        state.advisor.latest = res.latest_scan;
        renderAdvisorFeed(res.latest_scan);
      }
      renderGuidedWidget();
      pollTelemetry();
    } catch (err) {
      showToast(`Erro ao excluir: ${err.message}`, "error");
    } finally {
      btn.disabled = false;
      $("#btn-guided-confirm-red").textContent = "⚠️ Confirmar Exclusão e Próximo";
    }
  }

  function guidedSkipCurrent() {
    const cur = getCurrentGuidedCard();
    if (!cur) return;
    state.advisor.skippedIds.add(cur.id);
    renderGuidedWidget();
  }

  async function loadLatestAdvisor({ autoScanIfEmpty = false } = {}) {
    try {
      const data = await apiFetch("/api/advisor/latest");
      if (data.has_scan) {
        state.advisor.latest = data;
        renderAdvisorFeed(data);
        renderGuidedWidget();
      } else if (autoScanIfEmpty) {
        startAdvisorScan({ silentAuto: true });
      }
    } catch {
      // Ignore
    }
  }

  async function startAdvisorScan({ silentAuto = false } = {}) {
    const btn = $("#btn-scan-advisor");
    const gBtn = $("#btn-guided-scan");
    const prog = $("#advisor-progress");
    btn.disabled = true;
    if (gBtn) gBtn.disabled = true;
    prog.classList.remove("hidden");
    $("#advisor-progress-text").textContent = "Engenheiro de Storage analisando SSD C: e Disco D:...";
    $("#smart-footer-text").textContent = "Engenheiro de Storage analisando SSD C: e Disco D: em segundo plano...";
    state.advisor.skippedIds.clear();
    state.advisor.queueIndex = 0;

    try {
      const job = await apiFetch("/api/advisor/scan", {
        method: "POST",
        body: JSON.stringify({}),
      });

      if (state.advisor.activePoll) clearInterval(state.advisor.activePoll);
      state.advisor.activePoll = setInterval(async () => {
        try {
          const st = await apiFetch(`/api/advisor/scan/${job.scan_id}`);
          $("#advisor-progress-text").textContent = `${st.phase} (${formatNumber(st.files_inspected)} arquivos • ${st.elapsed_seconds}s)`;

          if (st.status === "done") {
            clearInterval(state.advisor.activePoll);
            state.advisor.activePoll = null;
            prog.classList.add("hidden");
            btn.disabled = false;
            if (gBtn) gBtn.disabled = false;

            state.advisor.latest = st;
            renderAdvisorFeed(st);
            renderGuidedWidget();
            if (!silentAuto && st.cards && st.cards.length > 0) {
              expandGuidedWidget();
              showToast(
                `🧠 Curadoria concluída! ${st.footer_summary}`,
                "success",
                4500
              );
            }
          } else if (st.status === "error") {
            clearInterval(state.advisor.activePoll);
            state.advisor.activePoll = null;
            prog.classList.add("hidden");
            btn.disabled = false;
            if (gBtn) gBtn.disabled = false;
            if (!silentAuto) showToast(`Erro no consultor: ${st.error}`, "error");
          }
        } catch {
          clearInterval(state.advisor.activePoll);
          state.advisor.activePoll = null;
          prog.classList.add("hidden");
          btn.disabled = false;
          if (gBtn) gBtn.disabled = false;
        }
      }, 260);
    } catch (err) {
      prog.classList.add("hidden");
      btn.disabled = false;
      if (gBtn) gBtn.disabled = false;
      if (!silentAuto) showToast(err.message, "error");
    }
  }

  function renderAdvisorFeed(data) {
    state.advisor.latest = data;
    renderSmartFooter(data);
    const counts = data.counts || { total: 0, green: 0, yellow: 0, red: 0 };
    $("#adv-cnt-all").textContent = counts.total;
    $("#adv-cnt-green").textContent = counts.green;
    $("#adv-cnt-yellow").textContent = counts.yellow;
    $("#adv-cnt-red").textContent = counts.red;

    $("#advisor-ai-badge").textContent =
      data.ai_source === "nvidia" && data.ai_model
        ? `⚡ NVIDIA API: ${data.ai_model.split("/").pop()}`
        : "⚙️ Motor Semáforo Inteligente";

    $("#advisor-reclaim-pill").innerHTML = `Recuperável Seguro: <strong>${(data.green_reclaimable_gb || 0).toFixed(2)} GB</strong>`;

    const cleanAllBtn = $("#btn-clean-all-green");
    cleanAllBtn.classList.toggle("hidden", counts.green === 0);
    cleanAllBtn.disabled = false;
    cleanAllBtn.textContent = `✨ Limpar Todos os Verdes (${counts.green} • ${(data.green_reclaimable_gb || 0).toFixed(2)} GB)`;

    const list = $("#advisor-feed-list");
    list.innerHTML = "";

    const filtered = (data.cards || []).filter(
      (c) => state.advisor.filter === "all" || c.priority === state.advisor.filter
    );

    if (filtered.length === 0) {
      list.innerHTML = `
        <div class="advisor-empty">
          <span>✨</span>
          <p>Nenhuma recomendação nesta categoria — seu armazenamento está super limpo!</p>
        </div>
      `;
      return;
    }

    filtered.forEach((card) => {
      const el = document.createElement("div");
      el.className = `adv-card ${card.priority}`;

      let moveBtnHtml = "";
      let moveNoteHtml = "";
      if (card.move_applicable && card.move_safety) {
        const ms = card.move_safety;
        const mIcon = ms === "green" ? "🟢" : ms === "yellow" ? "🟡" : "🔴";
        moveNoteHtml = `<div class="adv-move-note ${ms}">${mIcon} ${card.move_reason}</div>`;

        if (ms === "green") {
          moveBtnHtml = `<button class="btn-move-green" data-adv-move="${encodeURIComponent(card.path)}" data-adv-force="0">${card.move_btn_label || "📦 Mover com Segurança para HD D:"}</button>`;
        } else if (ms === "yellow") {
          moveBtnHtml = `<button class="btn-move-yellow" data-adv-move="${encodeURIComponent(card.path)}" data-adv-force="0">${card.move_btn_label || "📦 Mover para HD D: (Mais Lento)"}</button>`;
        } else {
          const forceHtml = !card.move_os_hard_blocked
            ? `<button class="btn-force-move-link" data-adv-force-unlock="${encodeURIComponent(card.path)}">Forçar mover</button>`
            : "";
          moveBtnHtml = `
            <button class="btn-move-red" data-adv-move="${encodeURIComponent(card.path)}" data-adv-force="0" disabled>${card.move_btn_label || "🚫 Não Mover (Manter no SSD)"}</button>
            ${forceHtml}
          `;
        }
      }

      let actionsHtml = "";
      if (card.priority === "green") {
        actionsHtml = `
          ${moveBtnHtml}
          <button class="btn-adv-green" data-adv-del="${encodeURIComponent(card.path)}">🗑️ Excluir Agora</button>
        `;
      } else if (card.priority === "yellow") {
        actionsHtml = `
          ${moveBtnHtml}
          <button class="btn-glass compact" data-adv-radar="${encodeURIComponent(card.path)}" data-adv-parent="${encodeURIComponent(card.parent_path)}">👁️ Ver no Radar</button>
          <button class="btn-dup-del" data-adv-del="${encodeURIComponent(card.path)}">🗑️ Excluir</button>
        `;
      } else if (card.os_locked) {
        actionsHtml = `
          ${moveBtnHtml}
          <span class="badge-chip amber">🔒 Protegido pelo Windows</span>
        `;
      } else {
        actionsHtml = `
          ${moveBtnHtml}
          <button class="btn-glass compact" data-adv-radar="${encodeURIComponent(card.path)}" data-adv-parent="${encodeURIComponent(card.parent_path)}">👁️ Ver no Radar</button>
          <button class="btn-adv-red-anyway" data-adv-red-step1="${encodeURIComponent(card.path)}">⚠️ Excluir Mesmo Assim</button>
          <button class="btn-adv-confirm-red hidden" data-adv-del="${encodeURIComponent(card.path)}">⚠️ Confirmar Exclusão (1 Clique)</button>
        `;
      }

      const icon = card.priority === "green" ? "🟢" : card.priority === "yellow" ? "🟡" : "🔴";
      el.innerHTML = `
        <div class="adv-card-main">
          <div class="adv-card-top">
            <span class="traffic-badge ${card.priority}">${icon} ${card.badge_label}</span>
            <span class="adv-card-size">${card.size_str}</span>
            <span class="adv-card-name">${card.name}</span>
          </div>
          <p class="adv-card-tip">${card.ai_tip}</p>
          ${moveNoteHtml}
          <span class="adv-card-path">${card.path}</span>
        </div>
        <div class="adv-card-actions">${actionsHtml}</div>
      `;

      const moveBtn = el.querySelector("[data-adv-move]");
      const forceLink = el.querySelector("[data-adv-force-unlock]");
      if (forceLink && moveBtn) {
        forceLink.addEventListener("click", () => {
          moveBtn.disabled = false;
          moveBtn.dataset.advForce = "1";
          moveBtn.className = "btn-move-yellow";
          moveBtn.textContent = "⚠️ Confirmar Mover p/ HD D:";
          forceLink.remove();
        });
      }
      if (moveBtn) {
        moveBtn.addEventListener("click", () => {
          if (moveBtn.disabled) return;
          moveItemToHdD(
            decodeURIComponent(moveBtn.dataset.advMove),
            moveBtn.dataset.advForce === "1",
            moveBtn
          );
        });
      }

      const radarBtn = el.querySelector("[data-adv-radar]");
      if (radarBtn) {
        radarBtn.addEventListener("click", () => {
          focusItemInRadar(
            decodeURIComponent(radarBtn.dataset.advRadar),
            decodeURIComponent(radarBtn.dataset.advParent)
          );
        });
      }

      const redStep1 = el.querySelector("[data-adv-red-step1]");
      const delBtn = el.querySelector("[data-adv-del]");
      if (redStep1 && delBtn) {
        redStep1.addEventListener("click", () => {
          redStep1.classList.add("hidden");
          delBtn.classList.remove("hidden");
        });
      }

      if (delBtn) {
        delBtn.addEventListener("click", () => {
          deleteAdvisorItem(decodeURIComponent(delBtn.dataset.advDel), delBtn);
        });
      }

      list.appendChild(el);
    });
  }

  async function moveItemToHdD(sourcePath, force, triggerBtn) {
    const prevText = triggerBtn ? triggerBtn.textContent : "";
    if (triggerBtn) {
      triggerBtn.disabled = true;
      triggerBtn.textContent = "⏳ Movendo p/ HD D:...";
    }
    showToast("📦 Transferindo com verificação de integridade para o HD D:...", "info", 4200);
    try {
      const res = await apiFetch("/api/advisor/move-to-d", {
        method: "POST",
        body: JSON.stringify({ path: sourcePath, force: Boolean(force) }),
      });
      showToast(`✅ ${res.message}`, res.partial_lock_warning ? "warn" : "success", 6500);
      if (res.latest_scan) {
        renderAdvisorFeed(res.latest_scan);
        renderGuidedWidget();
      }
      if (res.history) updateUndoButtonUI(res.history);
      if (state.radar.currentPath) {
        fetchAndRenderNode(state.radar.currentPath);
      }
      closeInspector();
      loadBeforeAfterMetrics();
      pollTelemetry();
    } catch (err) {
      showToast(`Erro ao mover para HD D:\\: ${err.message}`, "error", 5500);
      if (triggerBtn) {
        triggerBtn.disabled = false;
        triggerBtn.textContent = prevText || "📦 Mover para HD D:";
      }
    }
  }

  async function deleteAdvisorItem(targetPath, triggerBtn) {
    if (triggerBtn) {
      triggerBtn.disabled = true;
      triggerBtn.textContent = "Excluindo...";
    }
    try {
      const res = await apiFetch("/api/advisor/delete", {
        method: "POST",
        body: JSON.stringify({ paths: [targetPath] }),
      });
      if (res.deleted_count > 0) {
        showToast(`🗑️ Enviado para a Lixeira com segurança! ${formatBytes(res.freed_bytes)} liberados (Desfazer disponível).`, "success", 3800);
      } else if (res.errors && res.errors.length) {
        showToast(res.errors[0], "warn", 4200);
      }
      if (res.latest_scan) {
        renderAdvisorFeed(res.latest_scan);
        renderGuidedWidget();
      }
      if (res.history) updateUndoButtonUI(res.history);
      pollTelemetry();
    } catch (err) {
      showToast(`Erro ao excluir: ${err.message}`, "error");
      if (triggerBtn) triggerBtn.disabled = false;
    }
  }

  async function cleanAllGreenCards() {
    const isDry = Boolean($("#opt-dry-run")?.checked);
    const btn = $("#btn-clean-all-green");
    btn.disabled = true;
    btn.textContent = isDry ? "🧪 Simulando limpeza verde..." : "⏳ Limpando todos os itens verdes...";
    try {
      const res = await apiFetch("/api/advisor/delete", {
        method: "POST",
        body: JSON.stringify({ clean_all_green: true, dry_run: isDry }),
      });
      if (res.dry_run) {
        showToast(
          `🧪 Simulação (Dry-Run): ${res.deleted_count} item(ns) verdes somando ${formatBytes(res.freed_bytes)} seriam enviados à Lixeira (nada alterado).`,
          "warn",
          5200
        );
        if (res.latest_scan) renderAdvisorFeed(res.latest_scan);
        return;
      }
      showToast(
        `✨ Limpeza Verde Concluída! ${res.deleted_count} item(ns) seguro(s) removido(s) • ${formatBytes(res.freed_bytes)} recuperados na hora!`,
        "success",
        5000
      );
      if (res.latest_scan) {
        renderAdvisorFeed(res.latest_scan);
        renderGuidedWidget();
      }
      if (res.history) updateUndoButtonUI(res.history);
      loadBeforeAfterMetrics();
      pollTelemetry();
    } catch (err) {
      showToast(`Erro na limpeza verde: ${err.message}`, "error");
      btn.disabled = false;
    }
  }

  // ---------------------------------------------------------------------------
  // MODULE: RAM AUTO-PILOT WATCHDOG (> 85%) & WINDOWS STARTUP MANAGER
  // ---------------------------------------------------------------------------
  function updateRamAutoPilotUI(ap) {
    if (!ap) return;
    const toggle = $("#toggle-ram-autopilot");
    const box = $("#autopilot-box");
    const sub = $("#autopilot-sub");
    const logEl = $("#autopilot-log");

    if (!state.autopilotBusy && toggle) {
      toggle.checked = Boolean(ap.enabled);
    }
    if (box) box.classList.toggle("active", Boolean(ap.enabled));

    if (sub) {
      if (ap.enabled) {
        const stats = ap.trigger_count > 0
          ? `${ap.trigger_count} disparo(s) • ${ap.total_freed_mb} MB liberados`
          : "Monitorando a cada 10s • sem fechar apps";
        sub.textContent = `Ativo (> ${Math.round(ap.threshold_percent || 85)}%) • ${stats}`;
      } else {
        sub.textContent = "Watchdog silencioso a cada 10s • EmptyWorkingSet sem fechar apps";
      }
    }

    if (logEl) {
      const logs = ap.logs || [];
      if (logs.length > 0 && (ap.enabled || ap.trigger_count > 0)) {
        logEl.classList.remove("hidden");
        logEl.innerHTML = logs
          .slice(0, 4)
          .map((l) => `<div>${l.message}</div>`)
          .join("");
      } else {
        logEl.classList.add("hidden");
      }
    }
  }

  async function toggleRamAutoPilot(enabled) {
    state.autopilotBusy = true;
    try {
      const res = await apiFetch("/api/ram-autopilot", {
        method: "POST",
        body: JSON.stringify({ enabled, threshold_percent: 85 }),
      });
      state.autopilotBusy = false;
      updateRamAutoPilotUI(res);
      showToast(
        enabled
          ? "🤖 Auto-Limpeza RAM (> 85%) ATIVADA — monitorando a cada 10s silenciosamente."
          : "Auto-Limpeza RAM desativada.",
        enabled ? "success" : "info"
      );
    } catch (err) {
      state.autopilotBusy = false;
      $("#toggle-ram-autopilot").checked = !enabled;
      showToast(`Erro no Watchdog de RAM: ${err.message}`, "error");
    }
  }

  async function loadStartupItems() {
    try {
      const data = await apiFetch("/api/startup");
      state.startupData = data;
      renderStartupTable();
    } catch (err) {
      showToast(`Erro ao ler inicialização do Windows: ${err.message}`, "error");
    }
  }

  function renderStartupTable() {
    const data = state.startupData;
    if (!data) return;

    $("#startup-kpi-enabled").textContent = formatNumber(data.enabled_count || 0);
    $("#startup-kpi-disabled").textContent = formatNumber(data.disabled_count || 0);
    $("#startup-kpi-high").textContent = formatNumber(data.high_impact_enabled || 0);

    const query = ($("#input-filter-startup").value || "").trim().toLowerCase();
    const tbody = $("#startup-tbody");
    tbody.innerHTML = "";

    const items = (data.items || []).filter(
      (it) =>
        !query ||
        it.name.toLowerCase().includes(query) ||
        (it.exe_name || "").toLowerCase().includes(query) ||
        (it.command || "").toLowerCase().includes(query)
    );

    if (items.length === 0) {
      tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;color:#94a3b8;padding:24px;">Nenhum item de inicialização encontrado.</td></tr>`;
      return;
    }

    items.forEach((it) => {
      const tr = document.createElement("tr");
      if (!it.enabled) tr.classList.add("startup-row-disabled");

      const scopeClass = it.scope === "HKCU" ? "emerald" : "amber";
      const impClass =
        it.impact === "Alto" ? "alto" : it.impact === "Baixo" ? "baixo" : "medio";
      const critTag = it.is_critical
        ? ` <span class="badge-chip emerald" style="font-size:9.5px;padding:1px 6px;">🔒 Sistema</span>`
        : "";

      tr.innerHTML = `
        <td>
          <div class="startup-name">${it.name}${critTag}</div>
          <div class="startup-exe">${it.exe_name || "--"}</div>
        </td>
        <td><span class="disk-tag ${scopeClass}">${it.scope}</span></td>
        <td><span class="impact-pill ${impClass}">${it.impact}</span></td>
        <td><div class="startup-cmd" title="${it.command.replace(/"/g, "&quot;")}">${it.command}</div></td>
        <td style="text-align:right">
          <label class="switch-neon small" title="${it.enabled ? "Desativar no boot" : "Ativar no boot"}">
            <input type="checkbox" ${it.enabled ? "checked" : ""} />
            <span class="slider emerald"></span>
          </label>
        </td>
      `;

      const chk = tr.querySelector("input[type='checkbox']");
      chk.addEventListener("change", () => toggleStartupEntry(it.name, it.scope, chk.checked, chk));
      tbody.appendChild(tr);
    });
  }

  async function toggleStartupEntry(name, scope, enabled, inputEl) {
    inputEl.disabled = true;
    try {
      const res = await apiFetch("/api/startup/toggle", {
        method: "POST",
        body: JSON.stringify({ name, scope, enabled }),
      });
      if (res.startup) {
        state.startupData = res.startup;
        renderStartupTable();
      }
      loadBeforeAfterMetrics();
      showToast(`🚀 ${res.message}`, "success", 3200);
    } catch (err) {
      inputEl.checked = !enabled;
      inputEl.disabled = false;
      showToast(err.message, "error", 4800);
    }
  }

  // ---------------------------------------------------------------------------
  // SAFE QUARANTINE / UNDO LAST DELETION OR JUNCTION MOVE / OPEN RECYCLE BIN
  // ---------------------------------------------------------------------------
  function updateUndoButtonUI(hist) {
    const btn = $("#btn-undo-last-delete");
    const rBtn = $("#btn-radar-undo");
    if (!btn) return;
    const latest = hist?.latest_restorable;
    if (latest) {
      const shortName = latest.name.length > 20 ? latest.name.slice(0, 19) + "…" : latest.name;
      if (latest.method === "move_junction") {
        btn.textContent = `↩️ Desfazer Movimentação "${shortName}" (Junction)`;
        btn.title = `Devolver ${latest.dest_path} para ${latest.path} (${latest.size_str})`;
        if (rBtn) rBtn.textContent = `↩️ Desfazer Move`;
      } else {
        btn.textContent = `↩️ Desfazer "${shortName}" / Lixeira`;
        btn.title = `Restaurar ${latest.path} (${latest.size_str}) da Lixeira`;
        if (rBtn) rBtn.textContent = `↩️ Desfazer (${hist.restorable_count})`;
      }
    } else {
      btn.textContent = "↩️ Abrir Lixeira / Desfazer Movimentação";
      btn.title = "Abrir Lixeira do Windows ou desfazer movimentação com Junction";
      if (rBtn) rBtn.textContent = "↩️ Lixeira";
    }
  }

  async function refreshDeletionHistory() {
    try {
      const hist = await apiFetch("/api/history");
      updateUndoButtonUI(hist);
    } catch {
      // Ignore
    }
  }

  async function undoLastDeletion() {
    const btn = $("#btn-undo-last-delete");
    const prev = btn ? btn.textContent : "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "⏳ Restaurando...";
    }
    try {
      const res = await apiFetch("/api/history/undo-last", { method: "POST" });
      showToast(res.message || "Ação concluída.", res.restored ? "success" : "info", 5000);
      if (res.history) updateUndoButtonUI(res.history);
      loadBeforeAfterMetrics();
      pollTelemetry();
    } catch (err) {
      showToast(`Erro ao restaurar: ${err.message}`, "error", 5200);
      if (btn) btn.textContent = prev;
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  // ---------------------------------------------------------------------------
  // BEFORE & AFTER PERSISTENT METRICS + WEEKLY GREEN SCHEDULE
  // ---------------------------------------------------------------------------
  function renderBeforeAfterMetrics(data) {
    if (!data || !data.baseline || !data.current) return;
    const b = data.baseline;
    const c = data.current;
    const d = data.deltas || {};

    const metaEl = $("#ba-baseline-meta");
    if (metaEl) metaEl.textContent = `Base salva em ${b.timestamp || "--"} • Atualizado às ${c.timestamp || "--"}`;

    if ($("#ba-ssd-before")) $("#ba-ssd-before").textContent = `${b.ssd_c_free_gb} GB`;
    if ($("#ba-ssd-now")) $("#ba-ssd-now").textContent = `${c.ssd_c_free_gb} GB`;
    const ssdDeltaEl = $("#ba-ssd-delta");
    const ssdNoteEl = $("#ba-ssd-note");
    if (ssdDeltaEl) {
      const val = Number(d.ssd_c_free_gb || 0);
      ssdDeltaEl.textContent = `${val >= 0 ? "+" : ""}${val.toFixed(2)} GB no SSD C:`;
      ssdDeltaEl.className = `ba-delta ${val < 0 ? "neg" : ""}`;
      if (ssdNoteEl) {
        if (val < -0.05) {
          const rpName = data.last_restore_point?.name || "AeroDisk Radar Backup";
          ssdNoteEl.textContent = data.last_restore_point?.created
            ? `ℹ️ Queda explicada pelo Ponto de Restauração (${rpName}) ou arquivos de sistema/swap gerados no período.`
            : `ℹ️ Variação negativa pode ocorrer por Ponto de Restauração (${rpName}) ou arquivos de sistema/swap criados no período.`;
          ssdNoteEl.classList.remove("hidden");
        } else {
          ssdNoteEl.classList.add("hidden");
        }
      }
    }

    if ($("#ba-ram-before")) $("#ba-ram-before").textContent = `${b.ram_available_gb} GB`;
    if ($("#ba-ram-now")) $("#ba-ram-now").textContent = `${c.ram_available_gb} GB`;
    const ramDeltaEl = $("#ba-ram-delta");
    if (ramDeltaEl) {
      const val = Number(d.ram_available_gb || 0);
      ramDeltaEl.textContent = `${val >= 0 ? "+" : ""}${val.toFixed(2)} GB livres`;
      ramDeltaEl.className = `ba-delta ${val < 0 ? "neg" : ""}`;
    }

    if ($("#ba-boot-time")) $("#ba-boot-time").textContent = c.last_boot_str || "--";
    const bootUptimeEl = $("#ba-boot-uptime");
    if (bootUptimeEl) {
      const mins = Math.round(c.uptime_minutes || 0);
      const hrs = Math.floor(mins / 60);
      const rem = mins % 60;
      const over7d = mins >= 7 * 1440;
      bootUptimeEl.textContent = over7d ? `⚠️ Ativo há ${hrs}h ${rem}m (> 7d)` : `Ativo há ${hrs}h ${rem}m`;
      bootUptimeEl.className = `ba-delta ${over7d ? "uptime-warn" : "neutral"}`;
      bootUptimeEl.title = over7d
        ? "Uptime acima de 7 dias. Faça um Reinício Completo do Windows (Iniciar > Reiniciar) para limpar kernel/drivers e contornar a Inicialização Rápida."
        : "Tempo contínuo desde o último boot completo";
    }

    if ($("#ba-startup-before")) $("#ba-startup-before").textContent = `${b.startup_enabled_count}`;
    if ($("#ba-startup-now")) $("#ba-startup-now").textContent = `${c.startup_enabled_count}`;
    const stDeltaEl = $("#ba-startup-delta");
    if (stDeltaEl) {
      const val = Number(d.startup_enabled_count || 0);
      stDeltaEl.textContent = val === 0 ? "Sem alteração" : `${val > 0 ? "+" : ""}${val} app(s) no boot`;
      stDeltaEl.className = `ba-delta ${val > 0 ? "neg" : ""}`;
    }

    const schedChk = $("#toggle-weekly-schedule");
    if (schedChk && data.weekly_schedule) {
      schedChk.checked = Boolean(data.weekly_schedule.enabled);
    }
  }

  async function loadBeforeAfterMetrics() {
    try {
      const data = await apiFetch("/api/metrics/before-after");
      renderBeforeAfterMetrics(data);
    } catch {
      // Ignore
    }
  }

  async function resetBaselineMetrics() {
    try {
      const data = await apiFetch("/api/metrics/reset-baseline", { method: "POST" });
      renderBeforeAfterMetrics(data);
      showToast("🎯 Nova linha de base salva para o comparativo Antes e Depois!", "success", 3200);
    } catch (err) {
      showToast(`Erro ao salvar base: ${err.message}`, "error");
    }
  }

  async function toggleWeeklySchedule(enabled) {
    const chk = $("#toggle-weekly-schedule");
    if (chk) chk.disabled = true;
    try {
      const res = await apiFetch("/api/schedule/weekly", {
        method: "POST",
        body: JSON.stringify({ enabled }),
      });
      showToast(
        res.enabled
          ? `📅 Limpeza Semanal Automática (Só Verdes) ATIVADA (${res.schedule})!`
          : "📅 Agendamento semanal desativado.",
        res.enabled ? "success" : "info",
        4200
      );
    } catch (err) {
      if (chk) chk.checked = !enabled;
      showToast(`Erro no Agendador de Tarefas: ${err.message}`, "error", 5000);
    } finally {
      if (chk) chk.disabled = false;
    }
  }

  // ---------------------------------------------------------------------------
  // VIEW 6: SAÚDE DO NOTEBOOK & LIMPEZA AVANÇADA DE SISTEMA
  // ---------------------------------------------------------------------------
  async function loadNotebookHealth() {
    try {
      const data = await apiFetch("/api/health-panel");

      // CPU & Energy
      const cpu = data.cpu || {};
      $("#health-cpu-temp").textContent = cpu.temp_c != null ? `${cpu.temp_c} °C` : "Indisponível";
      $("#health-cpu-temp-src").textContent = cpu.temp_source || "Sensor WMI";
      $("#health-cpu-freq").textContent = `${cpu.freq_current_ghz || "--"} / ${cpu.freq_base_ghz || "--"} GHz`;
      $("#health-cpu-load").textContent = `Carga atual: ${cpu.percent ?? "--"}%`;
      $("#health-power-plan").textContent = cpu.power_plan || "Padrão";
      $("#health-throttle-reason").textContent = cpu.throttle_reason || "";

      const thPill = $("#health-throttle-pill");
      if (thPill) {
        thPill.textContent = cpu.throttling ? "⚠️ Throttling Detectado" : "✓ Térmica Normal";
        thPill.className = `sev-pill ${cpu.throttling ? "critico" : "normal"}`;
      }

      // SSD C: Alert (< 15% free -> vivid red banner!)
      const ssd = data.ssd_c || {};
      const alertBanner = $("#health-ssd-alert");
      const ssdSum = $("#health-ssd-summary");
      if (alertBanner) {
        alertBanner.classList.toggle("hidden", !ssd.low_space_alert);
        $("#health-ssd-alert-text").textContent = ssd.alert_message || "";
      }
      if (ssdSum) {
        ssdSum.textContent = ssd.alert_message || `SSD C: ${ssd.free_gb} GB livres (${ssd.free_percent}%)`;
        ssdSum.classList.toggle("critical", Boolean(ssd.low_space_alert));
      }

      // Physical Disks SMART
      const smartList = $("#health-smart-list");
      smartList.innerHTML = "";
      const pds = data.physical_disks || [];
      if (pds.length === 0) {
        smartList.innerHTML = `<span class="report-meta">Nenhum disco físico SMART reportado.</span>`;
      } else {
        pds.forEach((d) => {
          const isOk = String(d.health || "").toLowerCase().includes("healthy") || String(d.health || "").toLowerCase() === "ok";
          const row = document.createElement("div");
          row.className = "smart-disk-row";
          row.innerHTML = `
            <div>
              <div class="smart-disk-model">${d.model || "Disco Local"}</div>
              <div class="smart-disk-meta">${d.media_type || "--"} • ${d.bus_type || "--"} • ${d.size_gb || 0} GB</div>
            </div>
            <span class="sev-pill ${isOk ? "normal" : "critico"}">SMART: ${d.health || "--"}</span>
          `;
          smartList.appendChild(row);
        });
      }

      // Native WSL / Docker Migration list
      const wslList = $("#health-wsl-list");
      wslList.innerHTML = "";
      const distros = data.wsl_distros || [];
      if (distros.length === 0) {
        wslList.innerHTML = `<span class="report-meta">Nenhuma distribuição WSL2 detectada neste Windows.</span>`;
      } else {
        distros.forEach((w) => {
          const row = document.createElement("div");
          row.className = "wsl-row";
          row.innerHTML = `
            <div>
              <div class="wsl-name">🐧 ${w.name}</div>
              <div class="wsl-dest">Destino nativo: ${w.suggested_dest}</div>
            </div>
            <button class="btn-move-green" data-wsl-move="${encodeURIComponent(w.name)}">📦 Mover WSL p/ D:\\WSL_Storage</button>
          `;
          const btn = row.querySelector("[data-wsl-move]");
          btn.addEventListener("click", () => moveWslDistro(w.name, btn));
          wslList.appendChild(row);
        });
      }
    } catch (err) {
      showToast(`Erro ao carregar Saúde do Notebook: ${err.message}`, "error");
    }
  }

  async function runSsdTrim() {
    const btn = $("#btn-run-ssd-trim");
    btn.disabled = true;
    btn.textContent = "⏳ Executando TRIM (ReTrim)...";
    try {
      const res = await apiFetch("/api/health-panel/trim", { method: "POST" });
      showToast(`⚡ ${res.message}`, "success", 5200);
    } catch (err) {
      showToast(`Erro no TRIM do SSD: ${err.message}`, "error", 5200);
    } finally {
      btn.disabled = false;
      btn.textContent = "⚡ Otimizar SSD (TRIM)";
    }
  }

  async function moveWslDistro(distro, btn) {
    btn.disabled = true;
    btn.textContent = "⏳ Movendo via wsl --manage...";
    showToast(`🐳 Encerrando WSL e movendo '${distro}' nativamente para D:\\WSL_Storage...`, "info", 5500);
    try {
      const res = await apiFetch("/api/health-panel/move-wsl", {
        method: "POST",
        body: JSON.stringify({ distro }),
      });
      showToast(`✅ ${res.message}`, "success", 6000);
      loadNotebookHealth();
      loadBeforeAfterMetrics();
    } catch (err) {
      showToast(err.message, "error", 6000);
      btn.disabled = false;
      btn.textContent = "📦 Mover WSL p/ D:\\WSL_Storage";
    }
  }

  async function loadAdvancedCleanOptions() {
    const list = $("#adv-sys-list");
    if (!list) return;
    list.innerHTML = `<div class="advisor-progress"><div class="spinner-cyber"></div><span>Medindo tamanho exato de cada cache avançado do Windows...</span></div>`;
    try {
      const data = await apiFetch("/api/advanced-clean/inspect");
      list.innerHTML = "";
      (data.items || []).forEach((it) => {
        const label = document.createElement("label");
        label.className = `adv-sys-item ${it.warning ? "has-warning" : ""}`;
        const warnHtml = it.warning ? `<div class="adv-sys-warn">⚠️ ${it.warning}</div>` : "";
        label.innerHTML = `
          <div class="adv-sys-left">
            <input type="checkbox" class="adv-sys-chk" value="${it.id}" />
            <div>
              <div class="adv-sys-title">${it.label}</div>
              <div class="adv-sys-desc">${it.description}</div>
              ${warnHtml}
            </div>
          </div>
          <span class="adv-sys-size">${it.size_str}</span>
        `;
        list.appendChild(label);
      });
    } catch (err) {
      list.innerHTML = `<span class="report-meta">Erro ao medir caches avançados: ${err.message}</span>`;
    }
  }

  async function runAdvancedClean(dryRun) {
    const selected = $$(".adv-sys-chk:checked").map((el) => el.value);
    if (selected.length === 0) {
      showToast("Marque pelo menos uma opção de limpeza avançada.", "warn");
      return;
    }

    const btnRun = $("#btn-adv-clean-run");
    const btnDry = $("#btn-adv-clean-dryrun");
    const resBox = $("#adv-sys-result");
    btnRun.disabled = true;
    btnDry.disabled = true;
    resBox.classList.remove("hidden", "dryrun");
    resBox.innerHTML = `<span>⏳ ${dryRun ? "Simulando (Dry-Run)" : "Executando limpeza avançada (com Ponto de Restauração)"}...</span>`;

    try {
      const res = await apiFetch("/api/advanced-clean/run", {
        method: "POST",
        body: JSON.stringify({ selected_ids: selected, dry_run: Boolean(dryRun) }),
      });

      resBox.classList.toggle("dryrun", Boolean(res.dry_run));
      const rpLine = res.restore_point?.message ? `<div>🛡️ ${res.restore_point.message}</div>` : "";
      const rows = (res.results || [])
        .map((r) => `<div>• <strong>${r.label}</strong>: ${r.freed_str} — <em>${r.status}</em></div>`)
        .join("");

      resBox.innerHTML = `
        <div><strong>${res.dry_run ? "🧪 Prévia da Simulação (Nada Alterado)" : "✅ Limpeza Avançada Concluída"}</strong> • Total: <strong>${res.total_freed_str}</strong></div>
        ${rpLine}
        ${rows}
      `;

      showToast(
        res.dry_run
          ? `🧪 Simulação avançada: ${res.total_freed_str} previstos (nada alterado).`
          : `✅ Limpeza Avançada concluída! ${res.total_freed_str} liberados.`,
        res.dry_run ? "warn" : "success",
        5000
      );

      if (!res.dry_run) {
        if (res.before_after) renderBeforeAfterMetrics(res.before_after);
        loadAdvancedCleanOptions();
        loadNotebookHealth();
        pollTelemetry();
      }
    } catch (err) {
      resBox.innerHTML = `<span>❌ Erro: ${err.message}</span>`;
      showToast(`Erro na limpeza avançada: ${err.message}`, "error", 5000);
    } finally {
      btnRun.disabled = false;
      btnDry.disabled = false;
    }
  }

  // ---------------------------------------------------------------------------
  // SECURITY LAYER (DEFENDER, DOWNLOADS INSPECTOR, PROCESS ALERTS) & GAMING BOOST
  // ---------------------------------------------------------------------------
  let defenderPollTimer = null;

  function renderDefenderStatus(job) {
    const box = $("#defender-status-box");
    const pill = $("#defender-status-pill");
    const msg = $("#defender-status-msg");
    if (!box || !pill || !msg) return;

    if (!job) {
      box.className = "defender-status-box idle";
      pill.className = "defender-status-pill idle";
      pill.textContent = "Pronto";
      msg.textContent = 'Clique em "Scan Rápido" ou "Escanear Pasta Downloads" para iniciar a verificação.';
      return;
    }

    const v = job.verdict || (job.status === "running" ? "running" : "idle");
    const labelMap = {
      running: `Escaneando (${job.elapsed_seconds || 0}s)`,
      clean: "Limpo",
      threat: "Ameaça encontrada",
      error: "Erro / Indisponível",
      idle: "Pronto",
    };

    box.className = `defender-status-box ${v}`;
    pill.className = `defender-status-pill ${v}`;
    pill.textContent = labelMap[v] || "Pronto";
    msg.textContent = job.message || "--";
    msg.title = job.details || "";
  }

  async function loadDefenderStatus() {
    try {
      const data = await apiFetch("/api/security/defender/status");
      if (data.latest) {
        renderDefenderStatus(data.latest);
        if (data.latest.status === "running") {
          pollDefenderScan(data.latest.scan_id);
        }
      }
    } catch {
      // Ignore transient failure
    }
  }

  function setDefenderButtonsBusy(busy) {
    const qBtn = $("#btn-defender-quick");
    const dBtn = $("#btn-defender-downloads");
    if (qBtn) qBtn.disabled = busy;
    if (dBtn) dBtn.disabled = busy;
  }

  function pollDefenderScan(scanId) {
    if (defenderPollTimer) clearInterval(defenderPollTimer);
    setDefenderButtonsBusy(true);
    defenderPollTimer = setInterval(async () => {
      try {
        const st = await apiFetch(`/api/security/defender/scan/${scanId}`);
        renderDefenderStatus(st);
        if (st.status !== "running") {
          clearInterval(defenderPollTimer);
          defenderPollTimer = null;
          setDefenderButtonsBusy(false);
          const toastType = st.verdict === "clean" ? "success" : st.verdict === "threat" ? "error" : "warn";
          showToast(st.message, toastType, 5500);
        }
      } catch {
        clearInterval(defenderPollTimer);
        defenderPollTimer = null;
        setDefenderButtonsBusy(false);
      }
    }, 650);
  }

  async function startDefenderScan(mode, targetPath = null, triggerBtn = null) {
    const prevText = triggerBtn ? triggerBtn.textContent : "";
    if (triggerBtn) {
      triggerBtn.disabled = true;
      triggerBtn.textContent = "⏳ Escaneando...";
    }
    setDefenderButtonsBusy(true);
    try {
      const job = await apiFetch("/api/security/defender/scan", {
        method: "POST",
        body: JSON.stringify({ mode, path: targetPath }),
      });
      renderDefenderStatus(job);
      showToast(`🛡️ Windows Defender iniciado: ${job.target_label}`, "info", 3200);
      pollDefenderScan(job.scan_id);
    } catch (err) {
      setDefenderButtonsBusy(false);
      renderDefenderStatus({ verdict: "error", message: err.message });
      showToast(`Erro no Windows Defender: ${err.message}`, "error", 5000);
    } finally {
      if (triggerBtn) {
        setTimeout(() => {
          triggerBtn.disabled = false;
          triggerBtn.textContent = prevText || "🛡️ Escanear";
        }, 1200);
      }
    }
  }

  async function loadRecentDownloads() {
    const tbody = $("#downloads-inspector-tbody");
    const metaEl = $("#downloads-inspector-meta");
    if (!tbody) return;
    try {
      const data = await apiFetch("/api/security/downloads?limit=15");
      if (metaEl) {
        metaEl.innerHTML = `${data.count || 0} arquivo(s) • <strong>${data.total_str || "0 MB"}</strong>`;
      }
      tbody.innerHTML = "";
      const items = data.items || [];
      if (items.length === 0) {
        tbody.innerHTML = `<tr><td colspan="4" style="text-align:center;color:#94a3b8;padding:18px;">Nenhum instalador ou compactado recente encontrado em Downloads.</td></tr>`;
        return;
      }

      items.forEach((it) => {
        const tr = document.createElement("tr");
        const tagClass = it.is_script ? "amber" : it.is_installer ? "cyan" : "emerald";
        tr.innerHTML = `
          <td>
            <div class="sec-file-name">
              <span class="disk-tag ${tagClass}" style="margin-right:6px;">${it.ext}</span>${it.name}
            </div>
            <div class="sec-file-path" title="${it.path.replace(/"/g, "&quot;")}">${it.path}</div>
          </td>
          <td class="proc-ram">${it.size_str}</td>
          <td style="font-family:var(--font-mono);font-size:11px;color:#94a3b8;white-space:nowrap;">${it.modified_str}</td>
          <td style="text-align:right">
            <div class="sec-row-actions">
              <button class="btn-sec-scan" data-dl-scan="${encodeURIComponent(it.path)}" title="Escanear este arquivo com Windows Defender">🛡️ Escanear</button>
              <button class="btn-sec-trash" data-dl-trash="${encodeURIComponent(it.path)}" title="Mover este arquivo com segurança para a Lixeira do Windows">🗑️ Lixeira</button>
            </div>
          </td>
        `;

        const scanBtn = tr.querySelector("[data-dl-scan]");
        const trashBtn = tr.querySelector("[data-dl-trash]");
        scanBtn.addEventListener("click", () => {
          startDefenderScan("file", decodeURIComponent(scanBtn.dataset.dlScan), scanBtn);
        });
        trashBtn.addEventListener("click", () => {
          trashDownloadItem(decodeURIComponent(trashBtn.dataset.dlTrash), trashBtn);
        });
        tbody.appendChild(tr);
      });
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="4" style="text-align:center;color:#fca5a5;padding:16px;">Erro ao carregar Downloads: ${err.message}</td></tr>`;
    }
  }

  async function trashDownloadItem(filePath, triggerBtn) {
    if (triggerBtn) {
      triggerBtn.disabled = true;
      triggerBtn.textContent = "⏳ Movendo...";
    }
    try {
      const res = await apiFetch("/api/security/downloads/trash", {
        method: "POST",
        body: JSON.stringify({ path: filePath }),
      });
      showToast(res.message || "Movido para a Lixeira com segurança.", "success", 4200);
      if (res.history) updateUndoButtonUI(res.history);
      loadRecentDownloads();
      pollTelemetry();
    } catch (err) {
      showToast(`Erro ao mover para Lixeira: ${err.message}`, "error", 4800);
      if (triggerBtn) {
        triggerBtn.disabled = false;
        triggerBtn.textContent = "🗑️ Lixeira";
      }
    }
  }

  async function loadProcessAlerts() {
    const tbody = $("#proc-alerts-tbody");
    const pill = $("#proc-alerts-pill");
    if (!tbody) return;
    tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;color:#94a3b8;padding:16px;">Analisando CPU, RAM e caminhos de processos fora da blindagem...</td></tr>`;
    try {
      const data = await apiFetch("/api/security/processes/alerts");
      const items = data.items || [];
      if (pill) {
        pill.textContent = items.length === 0 ? "0 alertas • Limpo" : `${items.length} alerta(s)`;
        pill.className = `sev-pill ${items.some((i) => i.severity === "high") ? "critico" : items.length > 0 ? "moderado" : "normal"}`;
      }
      tbody.innerHTML = "";
      if (items.length === 0) {
        tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;color:#6ee7b7;padding:18px;">✅ Nenhum processo suspeito ou de alto consumo fora da Blindagem IA &amp; Dev no momento.</td></tr>`;
        return;
      }

      items.forEach((p) => {
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td>
            <div class="sec-file-name">${p.name} <small style="color:#64748b">PID ${p.pid}</small></div>
            <div class="sec-file-path" title="${(p.exe_path || "").replace(/"/g, "&quot;")}">${p.exe_path || "--"}</div>
          </td>
          <td class="proc-ram">${p.cpu_percent}%</td>
          <td class="proc-ram">${p.ram_str}</td>
          <td><span class="sec-proc-reason ${p.severity}">${p.reason}</span></td>
          <td style="text-align:right">
            <div class="sec-row-actions">
              <button class="btn-dup-del" data-proc-step1="${p.pid}">Encerrar</button>
              <button class="btn-adv-confirm-red hidden" data-proc-confirm="${p.pid}">⚠️ Confirmar</button>
              <button class="btn-glass compact hidden" data-proc-cancel="${p.pid}" title="Cancelar">✕</button>
            </div>
          </td>
        `;

        const step1 = tr.querySelector("[data-proc-step1]");
        const confirmBtn = tr.querySelector("[data-proc-confirm]");
        const cancelBtn = tr.querySelector("[data-proc-cancel]");

        step1.addEventListener("click", () => {
          step1.classList.add("hidden");
          confirmBtn.classList.remove("hidden");
          cancelBtn.classList.remove("hidden");
        });
        cancelBtn.addEventListener("click", () => {
          confirmBtn.classList.add("hidden");
          cancelBtn.classList.add("hidden");
          step1.classList.remove("hidden");
        });
        confirmBtn.addEventListener("click", () => {
          terminateAlertProcess(p.pid, p.name, confirmBtn);
        });
        tbody.appendChild(tr);
      });
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;color:#fca5a5;padding:16px;">Erro ao inspecionar processos: ${err.message}</td></tr>`;
    }
  }

  async function terminateAlertProcess(pid, name, btn) {
    btn.disabled = true;
    btn.textContent = "⏳...";
    try {
      const res = await apiFetch("/api/security/processes/terminate", {
        method: "POST",
        body: JSON.stringify({ pid }),
      });
      showToast(`✅ ${res.message} (${res.freed_ram_str})`, "success", 4200);
      loadProcessAlerts();
      pollTelemetry();
    } catch (err) {
      showToast(`Erro ao encerrar '${name}': ${err.message}`, "error", 5000);
      btn.disabled = false;
      btn.textContent = "⚠️ Confirmar";
    }
  }

  async function loadDirectXCacheSize() {
    const tag = $("#dx-cache-size-tag");
    if (!tag) return;
    try {
      const data = await apiFetch("/api/gaming/dx-cache");
      tag.textContent = data.size_str || "0 MB";
    } catch {
      tag.textContent = "-- MB";
    }
  }

  async function runGamingPrepare() {
    const btn = $("#btn-gaming-prepare");
    const resEl = $("#gaming-boost-result");
    const cleanDx = Boolean($("#chk-gaming-dx-cache")?.checked);
    if (!btn) return;

    btn.disabled = true;
    btn.textContent = "⏳ Preparando...";
    setSmartFooterState("running", "Preparando RAM e Standby List para Jogo / IA Local...");

    try {
      const res = await apiFetch("/api/gaming/prepare", {
        method: "POST",
        body: JSON.stringify({ clean_dx_cache: cleanDx }),
      });
      if (resEl) {
        resEl.textContent = res.summary_line;
        resEl.classList.remove("hidden");
      }
      if (res.dx_cache_remaining && $("#dx-cache-size-tag")) {
        $("#dx-cache-size-tag").textContent = res.dx_cache_remaining.size_str || "0 MB";
      }
      if (res.before_after) renderBeforeAfterMetrics(res.before_after);
      pollTelemetry();
      setSmartFooterState("done", res.summary_line);
      showToast(res.summary_line, "success", 5200);
    } catch (err) {
      setSmartFooterState("idle");
      showToast(`Erro ao preparar para Jogo/IA: ${err.message}`, "error", 4800);
    } finally {
      btn.disabled = false;
      btn.textContent = "⚡ Impulsionar";
    }
  }

  // ---------------------------------------------------------------------------
  // UNIFIED 1-CLICK TOTAL OPTIMIZATION & STARTUP DIAGNOSTICS
  // ---------------------------------------------------------------------------
  let totalOptPollTimer = null;
  let totalOptDefenderPollTimer = null;

  async function loadStartupDiagnostics() {
    const refreshBtn = $("#btn-refresh-startup-diag");
    if (refreshBtn) refreshBtn.disabled = true;
    try {
      const d = await apiFetch("/api/total-optimization/diagnostics");

      if ($("#diag-green-val")) $("#diag-green-val").textContent = d.green?.total_str || "0 MB";
      if ($("#diag-green-sub")) {
        $("#diag-green-sub").textContent = d.green?.summary || "Temp, Lixeira e Caches";
        $("#diag-green-sub").title = d.green?.summary || "";
      }

      if ($("#diag-yellow-val")) $("#diag-yellow-val").textContent = d.yellow?.total_str || "0 MB";
      if ($("#diag-yellow-sub")) {
        $("#diag-yellow-sub").textContent = d.yellow?.summary || "Compactados em Downloads";
        $("#diag-yellow-sub").title = d.yellow?.summary || "";
      }

      if ($("#diag-vhdx-val")) $("#diag-vhdx-val").textContent = d.wsl_vhdx?.total_str || "0 MB";
      if ($("#diag-vhdx-sub")) {
        const names = d.wsl_vhdx?.names_preview || "Nenhum .vhdx";
        $("#diag-vhdx-sub").textContent = `${d.wsl_vhdx?.count || 0} disco(s): ${names}`;
        $("#diag-vhdx-sub").title = names;
      }

      const upCard = $("#diag-uptime-card");
      const upVal = $("#diag-uptime-val");
      const upSub = $("#diag-uptime-sub");
      if (upVal && d.uptime) {
        const warn = Boolean(d.uptime.needs_restart);
        upVal.textContent = warn ? `⚠️ ${d.uptime.formatted}` : d.uptime.formatted;
        if (upCard) {
          upCard.classList.toggle("uptime-warn", warn);
          upCard.title = d.uptime.warning_message || "";
        }
        if (upSub) {
          upSub.textContent = warn ? "Acima de 7d • Reinício completo recomendado" : "Tempo de atividade saudável";
        }
      }
    } catch {
      // Silent retry on transient error
    } finally {
      if (refreshBtn) refreshBtn.disabled = false;
    }
  }

  function renderTotalOptPhases(phases) {
    const ul = $("#total-opt-phases");
    if (!ul) return;
    ul.innerHTML = "";
    (phases || []).forEach((p) => {
      const icon = p.status === "done" ? "✅" : p.status === "running" ? "⏳" : "○";
      const li = document.createElement("li");
      li.className = p.status || "pending";
      li.innerHTML = `<span>${icon} ${p.label}</span><span class="phase-detail" title="${(p.detail || "").replace(/"/g, "&quot;")}">${p.detail || ""}</span>`;
      ul.appendChild(li);
    });
  }

  function pollTotalOptDefender(scanId) {
    if (totalOptDefenderPollTimer) clearInterval(totalOptDefenderPollTimer);
    if (!scanId) return;
    totalOptDefenderPollTimer = setInterval(async () => {
      try {
        const st = await apiFetch(`/api/security/defender/scan/${scanId}`);
        renderDefenderStatus(st);
        const valEl = $("#tot-kpi-defender");
        const subEl = $("#tot-kpi-defender-sub");
        if (st.status === "running") {
          if (valEl) valEl.textContent = `Escaneando (${st.elapsed_seconds}s)`;
          if (subEl) subEl.textContent = st.target_label || "Windows Defender em 2º plano";
        } else {
          clearInterval(totalOptDefenderPollTimer);
          totalOptDefenderPollTimer = null;
          if (valEl) {
            valEl.textContent =
              st.verdict === "clean"
                ? "✅ Limpo"
                : st.verdict === "threat"
                ? "⚠️ Ameaça!"
                : "ℹ️ Erro/Indisp.";
          }
          if (subEl) subEl.textContent = st.message || "";
        }
      } catch {
        clearInterval(totalOptDefenderPollTimer);
        totalOptDefenderPollTimer = null;
      }
    }, 900);
  }

  function renderTotalOptSummary(res) {
    const box = $("#total-opt-summary");
    if (!box || !res) return;
    box.classList.remove("hidden");

    const meta = $("#total-summary-meta");
    if (meta) {
      meta.textContent = `Concluído às ${res.timestamp} • Itens 🔴 Vermelhos, IA/Dev e D:\\jogos ps4 100% preservados`;
    }

    if ($("#tot-kpi-ram")) {
      $("#tot-kpi-ram").textContent = res.ram_freed_bytes > 0 ? `+${res.ram_freed_str}` : "0 MB";
    }
    if ($("#tot-kpi-ram-sub")) {
      $("#tot-kpi-ram-sub").textContent = `RAM Livre: ${res.ram_available_before_gb} GB → ${res.ram_available_after_gb} GB (${res.ram_before_percent}% → ${res.ram_after_percent}%)`;
    }
    const wsEl = $("#tot-kpi-ram-ws");
    if (wsEl) {
      const parts = [];
      if ((res.working_set_reduced_bytes || 0) > 0) {
        parts.push(`Working set reduzido (estimado): ${res.working_set_reduced_str}`);
      }
      if (res.standby_list?.executed) parts.push("Standby List: OK");
      if (parts.length > 0) {
        wsEl.textContent = parts.join(" • ");
        wsEl.classList.remove("hidden");
      } else {
        wsEl.classList.add("hidden");
      }
    }

    if ($("#tot-kpi-disk")) $("#tot-kpi-disk").textContent = res.disk_freed_str || "0 MB";
    if ($("#tot-kpi-disk-sub")) {
      const greenTxt = res.green_trashed_count > 0 ? ` • ${res.green_trashed_count} 🟢 na Lixeira (${res.green_trashed_str})` : "";
      $("#tot-kpi-disk-sub").textContent = `${formatNumber(res.files_removed)} itens limpos${greenTxt}`;
    }

    const def = res.defender || {};
    if ($("#tot-kpi-defender")) {
      $("#tot-kpi-defender").textContent =
        def.status === "running"
          ? "🛡️ Escaneando..."
          : def.verdict === "clean"
          ? "✅ Limpo"
          : def.verdict === "threat"
          ? "⚠️ Ameaça!"
          : "ℹ️ Indisponível";
    }
    if ($("#tot-kpi-defender-sub")) {
      $("#tot-kpi-defender-sub").textContent = def.message || "Windows Defender em segundo plano";
    }
    if (def.scan_id && def.status === "running") {
      pollTotalOptDefender(def.scan_id);
    }

    // Show optional Restart Windows button only if Uptime >= 7 days
    const restartWrap = $("#total-restart-wrap");
    if (restartWrap) {
      restartWrap.classList.toggle("hidden", !res.needs_restart);
      $("#btn-total-restart-step1")?.classList.remove("hidden");
      $("#total-restart-confirm")?.classList.add("hidden");
      if (res.needs_restart && $("#btn-total-restart-step1")) {
        $("#btn-total-restart-step1").textContent = `🔄 Reiniciar Windows Agora (${res.uptime_days}d ativo)`;
      }
    }

    // Keep Undo button clearly updated with latest Recycle Bin entry
    if (res.history) updateUndoButtonUI(res.history);
    const undoBtn = $("#btn-total-undo-trash");
    if (undoBtn) {
      const latest = res.history?.latest_restorable;
      undoBtn.textContent = latest
        ? `↩️ Desfazer "${latest.name.length > 22 ? latest.name.slice(0, 21) + "…" : latest.name}" (Lixeira)`
        : "↩️ Desfazer último envio / Abrir Lixeira";
    }
  }

  let gameModeActive = false;

  function renderGameModeButton(st) {
    const btn = $("#btn-game-mode-toggle");
    const lbl = $("#game-mode-label");
    if (!btn || !lbl) return;
    gameModeActive = Boolean(st?.active);
    btn.classList.toggle("active", gameModeActive);
    lbl.textContent = gameModeActive ? "Modo Jogo: ATIVO (Restaurar)" : "Modo Jogo 1-Clique";
  }

  async function loadGameModeStatus() {
    try {
      const st = await apiFetch("/api/game-mode/status");
      renderGameModeButton(st);
    } catch {
      // ignore if backend starting
    }
  }

  async function toggleGameMode() {
    const btn = $("#btn-game-mode-toggle");
    if (!btn) return;
    btn.disabled = true;
    try {
      const st = await apiFetch("/api/game-mode/toggle", {
        method: "POST",
        body: JSON.stringify({ enabled: !gameModeActive }),
      });
      renderGameModeButton(st);
      showToast(st.message || (st.active ? "Modo Jogo ativado!" : "Modo Jogo desativado!"), "success", 5000);
      pollTelemetry();
    } catch (err) {
      showToast(`Erro no Modo Jogo: ${err.message}`, "error", 5000);
    } finally {
      btn.disabled = false;
    }
  }

  async function runTotalOptimization() {
    const btn = $("#btn-total-opt-run");
    const prog = $("#total-opt-progress");
    const summaryBox = $("#total-opt-summary");
    if (!btn) return;

    btn.disabled = true;
    prog?.classList.remove("hidden");
    summaryBox?.classList.add("hidden");
    $("#smart-footer-bar")?.classList.add("hidden");
    const compactVhdx = Boolean($("#chk-total-compact-vhdx")?.checked);
    const defenderMode = $("#sel-total-defender-mode")?.value || "quick";

    setSmartFooterState("running", "Otimização Total (1 Clique) em andamento...");

    try {
      const job = await apiFetch("/api/total-optimization/run", {
        method: "POST",
        body: JSON.stringify({ compact_vhdx: compactVhdx, defender_mode: defenderMode }),
      });

      renderTotalOptPhases(job.phases);
      if ($("#total-opt-stage")) $("#total-opt-stage").textContent = job.current_phase;
      if ($("#total-opt-pct")) $("#total-opt-pct").textContent = `${job.progress}%`;
      if ($("#total-opt-bar")) $("#total-opt-bar").style.width = `${job.progress}%`;

      if (totalOptPollTimer) clearInterval(totalOptPollTimer);
      totalOptPollTimer = setInterval(async () => {
        try {
          const st = await apiFetch(`/api/total-optimization/status/${job.job_id}`);
          renderTotalOptPhases(st.phases);
          if ($("#total-opt-stage")) $("#total-opt-stage").textContent = st.current_phase;
          if ($("#total-opt-pct")) $("#total-opt-pct").textContent = `${st.progress}%`;
          if ($("#total-opt-bar")) $("#total-opt-bar").style.width = `${st.progress}%`;

          if (st.status === "done") {
            clearInterval(totalOptPollTimer);
            totalOptPollTimer = null;
            btn.disabled = false;
            if (st.result) {
              renderTotalOptSummary(st.result);
              if (st.result.before_after) renderBeforeAfterMetrics(st.result.before_after);
              setSmartFooterState(
                "done",
                `Otimização Total concluída • RAM Livre: ${st.result.ram_available_before_gb} → ${st.result.ram_available_after_gb} GB • ${st.result.disk_freed_str} limpos`
              );
              showToast(
                `⚡ Otimização Total concluída! ${st.result.disk_freed_str} limpos • RAM Livre: ${st.result.ram_available_after_gb} GB`,
                "success",
                5500
              );
            }
            pollTelemetry();
            loadStartupDiagnostics();
            loadDirectXCacheSize();
          } else if (st.status === "error") {
            clearInterval(totalOptPollTimer);
            totalOptPollTimer = null;
            btn.disabled = false;
            setSmartFooterState("idle");
            showToast(`Erro na Otimização Total: ${st.error}`, "error", 5500);
          }
        } catch {
          clearInterval(totalOptPollTimer);
          totalOptPollTimer = null;
          btn.disabled = false;
          setSmartFooterState("idle");
        }
      }, 450);
    } catch (err) {
      btn.disabled = false;
      prog?.classList.add("hidden");
      setSmartFooterState("idle");
      showToast(`Erro ao iniciar Otimização Total: ${err.message}`, "error", 5000);
    }
  }

  async function executeRestartWindows() {
    const btn = $("#btn-total-restart-confirm");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "⏳ Reiniciando...";
    }
    try {
      const res = await apiFetch("/api/system/restart-windows", {
        method: "POST",
        body: JSON.stringify({ confirm: true }),
      });
      showToast(`🔄 ${res.message}`, "warn", 6000);
    } catch (err) {
      showToast(`Erro ao reiniciar Windows: ${err.message}`, "error", 5000);
      if (btn) {
        btn.disabled = false;
        btn.textContent = "⚠️ Confirmar Reinício em 5s";
      }
    }
  }

  // ---------------------------------------------------------------------------
  // ADAPTIVE BACKGROUND POWER-SAVER (visibilitychange + D3/CSS PAUSE + PRIORITY)
  // ---------------------------------------------------------------------------
  const TELEMETRY_INTERVAL_ACTIVE_MS = 2500;      // 2.5s when visible & focused
  const TELEMETRY_INTERVAL_BACKGROUND_MS = 20000; // 20s in background / minimized
  const OLLAMA_INTERVAL_ACTIVE_MS = 30000;        // 30s when visible
  let telemetryTimer = null;
  let ollamaTimer = null;
  let lastReportedVisibility = null;

  function syncBackendWindowState(isVisible) {
    if (lastReportedVisibility === isVisible) return;
    lastReportedVisibility = isVisible;
    fetch(`${API}/api/window/state`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ visible: Boolean(isVisible) }),
      keepalive: true,
    }).catch(() => {});
  }

  function scheduleAdaptivePolling() {
    if (telemetryTimer) clearInterval(telemetryTimer);
    if (ollamaTimer) clearInterval(ollamaTimer);
    telemetryTimer = null;
    ollamaTimer = null;

    const hidden = document.hidden || document.visibilityState === "hidden";
    document.body.classList.toggle("app-background", hidden);
    syncBackendWindowState(!hidden);

    if (hidden) {
      // Pause D3 physics simulation & Controle Pro governor polling while hidden
      if (state.radar.simulation) {
        state.radar.simulation.stop();
      }
      stopGovernorPolling();
      telemetryTimer = setInterval(() => pollTelemetry("light"), TELEMETRY_INTERVAL_BACKGROUND_MS);
    } else {
      // Resume D3 simulation gently if user is on the Radar view
      if (state.currentView === "radar" && state.radar.simulation) {
        state.radar.simulation.alpha(0.15).restart();
      }
      if (state.currentView === "protools") {
        loadGovernorProcesses();
        startGovernorPolling();
      }
      pollTelemetry("full");
      telemetryTimer = setInterval(() => pollTelemetry("full"), TELEMETRY_INTERVAL_ACTIVE_MS);
      ollamaTimer = setInterval(() => {
        if (!document.hidden) checkOllamaStatus();
      }, OLLAMA_INTERVAL_ACTIVE_MS);
    }
  }

  // ---------------------------------------------------------------------------
  // CONTROLE PRO: PORT/LOCK DETECTOR, PRIORITY GOVERNOR & 7-DAY PEAK HISTORY
  // ---------------------------------------------------------------------------
  const proToolsState = {
    sort: "cpu",
    processes: [],
    lastLockQuery: null, // { type: "port"|"lock", value: ... }
    governorTimer: null,
  };

  function startGovernorPolling() {
    stopGovernorPolling();
    if (document.hidden || state.currentView !== "protools") return;
    proToolsState.governorTimer = setInterval(() => {
      if (!document.hidden && state.currentView === "protools") {
        loadGovernorProcesses(true);
      }
    }, 4000);
  }

  function stopGovernorPolling() {
    if (proToolsState.governorTimer) {
      clearInterval(proToolsState.governorTimer);
      proToolsState.governorTimer = null;
    }
  }

  function escHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderLockResults(data) {
    const tbody = $("#protools-lock-tbody");
    const meta = $("#protools-lock-meta");
    if (!tbody || !meta) return;

    const results = data?.results || [];
    const label = data.mode === "port" ? `Porta ${data.port}` : (data.is_dir ? "Pasta" : "Arquivo");
    meta.textContent = `${label}: ${results.length} encontrado(s) • ${data.elapsed_ms || 0} ms`;

    if (!results.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="protools-empty-cell">Nenhum processo usando ou travando <code>${escHtml(data.query)}</code> agora.</td></tr>`;
      return;
    }

    tbody.innerHTML = "";
    results.forEach((r) => {
      const tr = document.createElement("tr");
      const statusHtml = r.is_core_windows
        ? `<span class="tag-mini shield">Windows</span>`
        : r.is_protected
        ? `<span class="tag-mini shield">🛡️ Escudo</span>`
        : `<span class="status-pill stopped">Livre</span>`;

      const actionBtn = r.can_terminate
        ? `<button class="btn-prio danger" data-pid="${r.pid}" data-protected="${r.is_protected ? "1" : "0"}" data-name="${escHtml(r.name)}">${r.is_protected ? "Encerrar*" : "Encerrar"}</button>`
        : `<button class="btn-prio" disabled title="Processo crítico protegido">Bloqueado</button>`;

      tr.innerHTML = `
        <td title="${escHtml(r.exe || "")}"><strong>${escHtml(r.name)}</strong></td>
        <td style="font-family:var(--font-mono)">${r.pid}</td>
        <td style="font-family:var(--font-mono);font-size:11.5px;color:var(--text-secondary)">${escHtml(r.lock_source || "")}</td>
        <td style="font-family:var(--font-mono)">${Number(r.ram_mb || 0).toFixed(1)} MB</td>
        <td>${statusHtml}</td>
        <td style="text-align:right">${actionBtn}</td>
      `;

      const btn = tr.querySelector("button[data-pid]");
      if (btn) {
        let armed = false;
        btn.addEventListener("click", async () => {
          const isProt = btn.dataset.protected === "1";
          if (isProt && !armed) {
            armed = true;
            btn.textContent = "Confirmar?";
            btn.title = "Clique novamente para encerrar processo protegido pelo Escudo";
            setTimeout(() => {
              armed = false;
              if (btn.isConnected && !btn.disabled) btn.textContent = "Encerrar*";
            }, 4000);
            return;
          }
          btn.disabled = true;
          btn.textContent = "⏳...";
          try {
            const res = await apiFetch("/api/tools/terminate", {
              method: "POST",
              body: JSON.stringify({ pid: Number(btn.dataset.pid), confirm_protected: isProt }),
            });
            showToast(`✅ ${res.message}`, "success", 4200);
            if (proToolsState.lastLockQuery?.type === "port") {
              lookupPort(proToolsState.lastLockQuery.value);
            } else if (proToolsState.lastLockQuery?.type === "lock") {
              lookupFileLock(proToolsState.lastLockQuery.value);
            }
          } catch (err) {
            showToast(`Erro: ${err.message}`, "error", 5000);
            btn.disabled = false;
            btn.textContent = isProt ? "Encerrar*" : "Encerrar";
          }
        });
      }
      tbody.appendChild(tr);
    });
  }

  async function lookupPort(portVal) {
    const port = parseInt(String(portVal || "").trim(), 10);
    if (!Number.isFinite(port) || port < 1 || port > 65535) {
      showToast("Informe uma porta válida entre 1 e 65535.", "warn");
      return;
    }
    const input = $("#input-port-lookup");
    if (input) input.value = String(port);
    const meta = $("#protools-lock-meta");
    const btn = $("#btn-lookup-port");
    if (meta) meta.textContent = `Consultando porta ${port}...`;
    if (btn) btn.disabled = true;
    proToolsState.lastLockQuery = { type: "port", value: port };
    try {
      const data = await apiFetch(`/api/tools/port?port=${port}`);
      renderLockResults(data);
    } catch (err) {
      if (meta) meta.textContent = "Erro na consulta";
      showToast(`Erro ao consultar porta ${port}: ${err.message}`, "error", 4800);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function lookupFileLock(pathVal) {
    const p = String(pathVal || "").trim();
    if (!p) {
      showToast("Informe ou escolha um arquivo/pasta.", "warn");
      return;
    }
    const meta = $("#protools-lock-meta");
    const btn = $("#btn-lookup-lock");
    if (meta) meta.textContent = "Verificando locks...";
    if (btn) btn.disabled = true;
    proToolsState.lastLockQuery = { type: "lock", value: p };
    try {
      const data = await apiFetch("/api/tools/file-lock", {
        method: "POST",
        body: JSON.stringify({ path: p }),
      });
      renderLockResults(data);
    } catch (err) {
      if (meta) meta.textContent = "Erro na consulta";
      showToast(`Erro ao verificar lock: ${err.message}`, "error", 4800);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function pickLockPath(kind) {
    const btn = kind === "folder" ? $("#btn-pick-lock-folder") : $("#btn-pick-lock-file");
    if (btn) btn.disabled = true;
    try {
      const res = await apiFetch("/api/tools/pick-path", {
        method: "POST",
        body: JSON.stringify({ kind }),
      });
      if (!res.cancelled && res.path) {
        const input = $("#input-lock-path");
        if (input) input.value = res.path;
        lookupFileLock(res.path);
      }
    } catch (err) {
      showToast(`Erro ao abrir seletor: ${err.message}`, "error", 4500);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function renderGovernorTable() {
    const tbody = $("#governor-tbody");
    if (!tbody) return;
    const filter = ($("#input-gov-filter")?.value || "").trim().toLowerCase();
    const list = proToolsState.processes.filter(
      (p) => !filter || p.name.toLowerCase().includes(filter) || String(p.pid).includes(filter)
    );
    if (!list.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="protools-empty-cell">Nenhum processo encontrado para o filtro atual.</td></tr>`;
      return;
    }
    tbody.innerHTML = "";
    list.forEach((p) => {
      const tr = document.createElement("tr");
      const tags = [];
      if (p.is_foreground) tags.push(`<span class="tag-mini focus">🎯 Foco</span>`);
      if (p.protection_tag) tags.push(`<span class="tag-mini shield">🛡️ ${escHtml(p.protection_tag)}</span>`);

      const lowerDisabled = !p.can_lower ? "disabled" : "";
      const boostDisabled = !p.can_boost ? "disabled" : "";

      tr.innerHTML = `
        <td><strong>${escHtml(p.name)}</strong>${tags.join("")}</td>
        <td style="font-family:var(--font-mono)">${p.pid}</td>
        <td style="font-family:var(--font-mono);color:${p.cpu_percent >= 20 ? "#FCA5A5" : p.cpu_percent >= 8 ? "#FDE68A" : "var(--text-primary)"}">${Number(p.cpu_percent || 0).toFixed(1)}%</td>
        <td style="font-family:var(--font-mono)">${Number(p.ram_mb || 0).toFixed(1)} MB</td>
        <td><span class="prio-badge ${escHtml(p.priority_key)}">${escHtml(p.priority_label)}</span></td>
        <td style="text-align:right">
          <div class="prio-actions">
            <button class="btn-prio lower" data-act="idle" data-pid="${p.pid}" ${lowerDisabled} title="Prioridade Ociosa (fundo)">💤 Idle</button>
            <button class="btn-prio lower" data-act="below_normal" data-pid="${p.pid}" ${lowerDisabled} title="Prioridade Abaixo do Normal">⬇️ Baixa</button>
            <button class="btn-prio" data-act="normal" data-pid="${p.pid}" ${p.is_core_windows || p.protection_tag === "AeroDisk" ? "disabled" : ""} title="Prioridade Normal">Normal</button>
            <button class="btn-prio boost" data-act="high" data-pid="${p.pid}" ${boostDisabled} title="Prioridade Alta (jogo, Ollama, render)">⚡ Alta</button>
          </div>
        </td>
      `;

      tr.querySelectorAll("button[data-act]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          btn.disabled = true;
          try {
            const res = await apiFetch("/api/tools/governor/priority", {
              method: "POST",
              body: JSON.stringify({ pid: Number(btn.dataset.pid), level: btn.dataset.act }),
            });
            showToast(`✅ ${res.message}`, "success", 3600);
            loadGovernorProcesses(true);
          } catch (err) {
            showToast(`Erro: ${err.message}`, "error", 4800);
            loadGovernorProcesses(true);
          }
        });
      });

      tbody.appendChild(tr);
    });
  }

  async function loadGovernorProcesses(silent = false) {
    try {
      const data = await apiFetch(`/api/tools/governor/processes?sort=${proToolsState.sort}&limit=25`);
      proToolsState.processes = data.processes || [];
      const restoreBtn = $("#btn-gov-restore-bg");
      if (restoreBtn) {
        const cnt = Number(data.batch_reduced_count || 0);
        restoreBtn.classList.toggle("hidden", cnt === 0);
        restoreBtn.textContent = `↩️ Restaurar Lote (${cnt})`;
      }
      renderGovernorTable();
    } catch (err) {
      if (!silent) showToast(`Erro ao listar processos: ${err.message}`, "error", 4200);
    }
  }

  async function reduceBackgroundBatch() {
    const btn = $("#btn-gov-reduce-bg");
    if (btn) btn.disabled = true;
    try {
      const res = await apiFetch("/api/tools/governor/reduce-background", {
        method: "POST",
        body: JSON.stringify({ level: "below_normal" }),
      });
      showToast(`⬇️ ${res.message}`, "success", 4500);
      loadGovernorProcesses(true);
    } catch (err) {
      showToast(`Erro: ${err.message}`, "error", 4500);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function restoreBackgroundBatch() {
    const btn = $("#btn-gov-restore-bg");
    if (btn) btn.disabled = true;
    try {
      const res = await apiFetch("/api/tools/governor/restore-background", { method: "POST" });
      showToast(`↩️ ${res.message}`, "success", 4200);
      loadGovernorProcesses(true);
    } catch (err) {
      showToast(`Erro: ${err.message}`, "error", 4200);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function renderPeakHistory(data) {
    if ($("#peaks-kpi-count")) $("#peaks-kpi-count").textContent = String(data.count || 0);
    if ($("#peaks-kpi-cpu")) $("#peaks-kpi-cpu").textContent = `${Number(data.max_cpu_percent || 0).toFixed(1)}%`;
    if ($("#peaks-kpi-ram")) $("#peaks-kpi-ram").textContent = `${Number(data.max_ram_percent || 0).toFixed(1)}%`;
    if ($("#peaks-kpi-size")) $("#peaks-kpi-size").textContent = `${Number(data.file_size_kb || 0).toFixed(1)} KB`;
    if ($("#peaks-file-path") && data.file_path) $("#peaks-file-path").textContent = data.file_path;

    const tbody = $("#peaks-tbody");
    if (!tbody) return;
    const entries = data.entries || [];
    if (!entries.length) {
      tbody.innerHTML = `<tr><td colspan="5" class="protools-empty-cell">Nenhum pico sustentado (CPU &gt; 80% ou RAM &gt; 85%) registrado nos últimos 7 dias.</td></tr>`;
      return;
    }

    tbody.innerHTML = "";
    entries.forEach((e) => {
      const tr = document.createElement("tr");
      const trigClass = e.trigger === "CPU+RAM" ? "both" : e.trigger === "CPU" ? "cpu" : e.trigger === "RAM" ? "ram" : "manual";
      const pills = (e.top_processes || [])
        .map((tp) => `<span class="peak-proc-pill">${escHtml(tp.name)} (${Number(tp.cpu_percent || 0).toFixed(1)}% • ${Number(tp.ram_mb || 0).toFixed(0)} MB)</span>`)
        .join("");
      tr.innerHTML = `
        <td style="font-family:var(--font-mono);white-space:nowrap">${escHtml(e.timestamp || "--")}</td>
        <td><span class="trigger-pill ${trigClass}">${escHtml(e.trigger || "--")}</span></td>
        <td style="font-family:var(--font-mono)">${Number(e.cpu_percent || 0).toFixed(1)}%</td>
        <td style="font-family:var(--font-mono)">${Number(e.ram_percent || 0).toFixed(1)}%</td>
        <td><div class="peak-proc-pills">${pills || "—"}</div></td>
      `;
      tbody.appendChild(tr);
    });
  }

  async function loadPeakHistory() {
    try {
      const data = await apiFetch("/api/tools/peaks");
      renderPeakHistory(data);
    } catch {
      // silent
    }
  }

  function bindProToolsEvents() {
    $("#btn-lookup-port")?.addEventListener("click", () => lookupPort($("#input-port-lookup")?.value));
    $("#input-port-lookup")?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") lookupPort(e.target.value);
    });
    $$(".port-chip").forEach((chip) => {
      chip.addEventListener("click", () => lookupPort(chip.dataset.port));
    });

    $("#btn-pick-lock-file")?.addEventListener("click", () => pickLockPath("file"));
    $("#btn-pick-lock-folder")?.addEventListener("click", () => pickLockPath("folder"));
    $("#btn-lookup-lock")?.addEventListener("click", () => lookupFileLock($("#input-lock-path")?.value));
    $("#input-lock-path")?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") lookupFileLock(e.target.value);
    });

    $$(".gov-sort-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        proToolsState.sort = btn.dataset.sort === "ram" ? "ram" : "cpu";
        $$(".gov-sort-btn").forEach((b) => b.classList.toggle("active", b === btn));
        loadGovernorProcesses();
      });
    });
    $("#input-gov-filter")?.addEventListener("input", renderGovernorTable);
    $("#btn-gov-reduce-bg")?.addEventListener("click", reduceBackgroundBatch);
    $("#btn-gov-restore-bg")?.addEventListener("click", restoreBackgroundBatch);
    $("#btn-gov-refresh")?.addEventListener("click", () => loadGovernorProcesses());

    $("#btn-peaks-refresh")?.addEventListener("click", loadPeakHistory);
    $("#btn-peaks-snapshot")?.addEventListener("click", async () => {
      const btn = $("#btn-peaks-snapshot");
      if (btn) btn.disabled = true;
      try {
        const res = await apiFetch("/api/tools/peaks/snapshot", { method: "POST" });
        if (res.history) renderPeakHistory(res.history);
        showToast("📸 Snapshot registrado em D:\\OptimizerPro\\data\\peak_history.json", "success", 3800);
      } catch (err) {
        showToast(`Erro ao capturar snapshot: ${err.message}`, "error", 4500);
      } finally {
        if (btn) btn.disabled = false;
      }
    });
    $("#btn-peaks-clear")?.addEventListener("click", async () => {
      try {
        await apiFetch("/api/tools/peaks", { method: "DELETE" });
        showToast("🗑️ Histórico de picos limpo.", "info", 3200);
        loadPeakHistory();
      } catch (err) {
        showToast(`Erro ao limpar histórico: ${err.message}`, "error", 4200);
      }
    });
  }

  // Boot
  window.addEventListener("DOMContentLoaded", () => {
    bindEvents();
    syncDryRunButtonUI();
    checkOllamaStatus();
    refreshDeletionHistory();
    loadBeforeAfterMetrics();
    loadDirectXCacheSize();
    loadStartupDiagnostics();
    scheduleAdaptivePolling();

    document.addEventListener("visibilitychange", scheduleAdaptivePolling);
    window.addEventListener("blur", () => {
      if (document.hidden) scheduleAdaptivePolling();
    });
    window.addEventListener("focus", () => {
      if (!document.hidden) scheduleAdaptivePolling();
    });

    setTimeout(() => {
      if (!document.hidden) loadLatestAdvisor({ autoScanIfEmpty: true });
    }, 1200);
  });
})();
