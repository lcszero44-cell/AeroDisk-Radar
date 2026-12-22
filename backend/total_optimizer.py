r"""
AeroDisk Radar — Unified 1-Click Total Optimization & Startup Light Diagnostics
(backend/total_optimizer.py)
- Light startup diagnostics (zero deletions): Green safe items, Yellow attention items,
  WSL/Docker .vhdx allocated space, and Windows Uptime (> 7 days warning).
- 1-Click Total Optimization job runner with live 5-phase checklist & progress:
  1. Windows Restore Point (AeroDisk Radar Backup)
  2. Safe Cleanup + Green Traffic-Light items (always Recycle Bin for user files, NEVER Red items)
  3. Win32 RAM Optimization (EmptyWorkingSet + real Standby List purge, single real snapshot)
  4. Fast Windows Defender background scan (non-blocking)
  5. Consolidated 1-screen Final Summary (+ optional VHDX compact & Restart Windows)
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import psutil

from backend.kernel_storage import _find_wsl_docker_vhdxs, create_restore_point_safe, run_advanced_system_cleanup
from backend.security_gaming import (
    _get_downloads_dirs,
    clean_directx_shader_cache_safe,
    defender_manager,
    measure_directx_shader_cache,
    move_download_to_trash,
)

GREEN_INSTALLER_EXTS = {".exe", ".msi"}
YELLOW_ARCHIVE_EXTS = {".zip", ".rar", ".7z"}
OLD_INSTALLER_DAYS = 30


def _fmt_size(size_bytes: int) -> str:
    if size_bytes <= 0:
        return "0 MB"
    gb = size_bytes / (1024 ** 3)
    if gb >= 1.0:
        return f"{gb:.2f} GB"
    mb = size_bytes / (1024 ** 2)
    if mb >= 1.0:
        return f"{mb:.1f} MB"
    kb = size_bytes / 1024
    return f"{kb:.0f} KB"


def _friendly_vhdx_name(vhdx_path: str) -> str:
    low = vhdx_path.lower()
    if "docker" in low:
        if "docker-desktop-data" in low:
            return "docker-desktop-data"
        return "docker-desktop"
    parts = Path(vhdx_path).parts
    for p in parts:
        pl = p.lower()
        if "ubuntu" in pl:
            return "Ubuntu (WSL)"
        if "debian" in pl:
            return "Debian (WSL)"
        if "kali" in pl:
            return "Kali (WSL)"
        if "canonical" in pl:
            return "Ubuntu (WSL)"
    return Path(vhdx_path).parent.name or Path(vhdx_path).name


def _scan_downloads_green_and_yellow() -> Dict[str, Any]:
    """
    Lightweight non-destructive scan of Downloads:
    - Green: old installers (.exe, .msi) unmodified for >= 30 days
    - Yellow: compressed archives (.zip, .rar, .7z) worth reviewing
    Never touches any other file type or active downloads.
    """
    now = time.time()
    green_installers: List[Dict[str, Any]] = []
    yellow_archives: List[Dict[str, Any]] = []

    for d in _get_downloads_dirs():
        try:
            with os.scandir(d) as it:
                for entry in it:
                    try:
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        ext = os.path.splitext(entry.name)[1].lower()
                        if ext not in GREEN_INSTALLER_EXTS and ext not in YELLOW_ARCHIVE_EXTS:
                            continue
                        st = entry.stat(follow_symlinks=False)
                        age_days = max(0, int((now - st.st_mtime) / 86400))
                        item = {
                            "name": entry.name,
                            "path": entry.path,
                            "ext": ext,
                            "size_bytes": int(st.st_size),
                            "size_str": _fmt_size(int(st.st_size)),
                            "age_days": age_days,
                        }
                        if ext in GREEN_INSTALLER_EXTS and age_days >= OLD_INSTALLER_DAYS:
                            green_installers.append(item)
                        elif ext in YELLOW_ARCHIVE_EXTS:
                            yellow_archives.append(item)
                    except OSError:
                        continue
        except OSError:
            continue

    green_installers.sort(key=lambda x: x["size_bytes"], reverse=True)
    yellow_archives.sort(key=lambda x: x["size_bytes"], reverse=True)
    return {
        "green_installers": green_installers,
        "yellow_archives": yellow_archives,
    }


def collect_startup_diagnostics(
    *,
    boot_time: float,
    preview_junk_fn: Callable[[], Dict[str, Any]],
    preview_dev_caches_fn: Callable[[], Dict[str, Any]],
    advisor_latest_fn: Callable[[], Optional[Dict[str, Any]]],
) -> Dict[str, Any]:
    """
    Fast non-destructive diagnostics executed automatically when the app opens.
    Returns unified summary tags: Green safe items, Yellow attention items,
    WSL/Docker .vhdx allocated space, and Windows Uptime.
    """
    junk_prev = preview_junk_fn()
    dev_prev = preview_dev_caches_fn()
    dx_prev = measure_directx_shader_cache()
    dl_scan = _scan_downloads_green_and_yellow()

    green_installers = dl_scan["green_installers"]
    yellow_archives = dl_scan["yellow_archives"]

    # Optional enrichment from latest advisor scan if already available
    advisor_data = advisor_latest_fn()
    adv_green_extra_bytes = 0
    adv_green_extra_count = 0
    adv_yellow_nm_bytes = 0
    adv_yellow_nm_count = 0
    seen_paths = {x["path"].lower() for x in green_installers} | {x["path"].lower() for x in yellow_archives}

    if advisor_data and advisor_data.get("cards"):
        for c in advisor_data["cards"]:
            cp = (c.get("path") or "").lower()
            if cp in seen_paths or c.get("os_locked"):
                continue
            if c.get("priority") == "green" and c.get("recommended_action", "delete") == "delete":
                adv_green_extra_bytes += int(c.get("size_bytes", 0))
                adv_green_extra_count += 1
            elif c.get("priority") == "yellow":
                adv_yellow_nm_bytes += int(c.get("size_bytes", 0))
                adv_yellow_nm_count += 1

    green_junk_bytes = int(junk_prev.get("total_bytes_freed", 0))
    green_dev_bytes = int(dev_prev.get("total_bytes_freed", 0))
    green_dl_bytes = sum(x["size_bytes"] for x in green_installers)
    # Note: junk_prev already counts GPU shaders, so we don't double count dx_prev in total
    green_total_bytes = green_junk_bytes + green_dev_bytes + green_dl_bytes + adv_green_extra_bytes
    green_categories_count = (
        sum(1 for b in junk_prev.get("breakdown", []) if b.get("bytes_freed", 0) > 0)
        + sum(1 for b in dev_prev.get("breakdown", []) if b.get("bytes_freed", 0) > 0)
        + len(green_installers)
        + adv_green_extra_count
    )

    yellow_dl_bytes = sum(x["size_bytes"] for x in yellow_archives)
    yellow_total_bytes = yellow_dl_bytes + adv_yellow_nm_bytes
    yellow_count = len(yellow_archives) + adv_yellow_nm_count

    # WSL / Docker .vhdx allocated space
    vhdxs_raw = _find_wsl_docker_vhdxs()
    vhdx_items = [
        {
            "name": _friendly_vhdx_name(v["path"]),
            "path": v["path"],
            "size_bytes": int(v["size_bytes"]),
            "size_gb": round(int(v["size_bytes"]) / (1024 ** 3), 2),
            "size_str": _fmt_size(int(v["size_bytes"])),
        }
        for v in vhdxs_raw
    ]
    vhdx_items.sort(key=lambda x: x["size_bytes"], reverse=True)
    vhdx_total_bytes = sum(v["size_bytes"] for v in vhdx_items)

    # Uptime
    uptime_sec = max(0, int(time.time() - boot_time))
    days = uptime_sec // 86400
    hours = (uptime_sec % 86400) // 3600
    mins = (uptime_sec % 3600) // 60
    uptime_str = f"{days}d {hours}h {mins}m" if days > 0 else f"{hours}h {mins}m"
    needs_restart = uptime_sec >= 7 * 86400

    return {
        "timestamp": datetime.now().strftime("%H:%M:%S"),
        "green": {
            "total_bytes": green_total_bytes,
            "total_gb": round(green_total_bytes / (1024 ** 3), 2),
            "total_str": _fmt_size(green_total_bytes),
            "items_count": green_categories_count,
            "old_installers_count": len(green_installers),
            "old_installers_str": _fmt_size(green_dl_bytes),
            "dx_cache_str": dx_prev.get("size_str", "0 MB"),
            "summary": (
                f"Temp, Lixeira, Caches"
                + (f" + {len(green_installers)} instalador(es) +30d" if green_installers else "")
            ),
        },
        "yellow": {
            "total_bytes": yellow_total_bytes,
            "total_gb": round(yellow_total_bytes / (1024 ** 3), 2),
            "total_str": _fmt_size(yellow_total_bytes),
            "items_count": yellow_count,
            "archives_count": len(yellow_archives),
            "advisor_yellow_count": adv_yellow_nm_count,
            "summary": (
                f"{len(yellow_archives)} compactado(s) em Downloads"
                + (f" + {adv_yellow_nm_count} pasta(s)/node_modules antigos" if adv_yellow_nm_count else "")
            ),
        },
        "wsl_vhdx": {
            "count": len(vhdx_items),
            "total_bytes": vhdx_total_bytes,
            "total_gb": round(vhdx_total_bytes / (1024 ** 3), 2),
            "total_str": _fmt_size(vhdx_total_bytes),
            "items": vhdx_items[:6],
            "names_preview": ", ".join(dict.fromkeys(v["name"] for v in vhdx_items[:3])) or "Nenhum .vhdx",
        },
        "uptime": {
            "seconds": uptime_sec,
            "days": days,
            "formatted": uptime_str,
            "needs_restart": needs_restart,
            "warning_message": (
                "Uptime acima de 7 dias — recomenda-se Reinício Completo do Windows para limpar kernel e drivers."
                if needs_restart
                else "Tempo de atividade saudável."
            ),
        },
    }


class TotalOptJob:
    def __init__(self, job_id: str, compact_vhdx: bool, defender_mode: str) -> None:
        self.job_id = job_id
        self.compact_vhdx = compact_vhdx
        self.defender_mode = defender_mode
        self.status: str = "running"  # "running" | "done" | "error"
        self.progress: int = 5
        self.current_phase: str = "Iniciando Otimização Total..."
        self.started_at: float = time.time()
        self.finished_at: Optional[float] = None
        self.error: Optional[str] = None
        self.phases: List[Dict[str, Any]] = [
            {"id": "restore_point", "label": "1. Ponto de Restauração (AeroDisk Radar Backup)", "status": "pending", "detail": "Aguardando..."},
            {"id": "safe_clean", "label": "2. Limpeza Segura + Semáforo Verde (Lixeira reversível)", "status": "pending", "detail": "Aguardando..."},
            {"id": "ram_win32", "label": "3. Otimização de RAM Win32 (EmptyWorkingSet + Standby List)", "status": "pending", "detail": "Aguardando..."},
            {"id": "defender", "label": "4. Segurança Rápida (Windows Defender em 2º plano)", "status": "pending", "detail": "Aguardando..."},
            {"id": "summary", "label": "5. Resumo Final & Consolidação", "status": "pending", "detail": "Aguardando..."},
        ]
        self.result: Optional[Dict[str, Any]] = None
        self._lock = threading.RLock()

    def set_phase(self, phase_id: str, status: str, detail: str, progress: Optional[int] = None) -> None:
        with self._lock:
            for p in self.phases:
                if p["id"] == phase_id:
                    p["status"] = status
                    p["detail"] = detail
                    break
            if status == "running":
                self.current_phase = detail
            if progress is not None:
                self.progress = progress

    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            elapsed = round((self.finished_at or time.time()) - self.started_at, 2)
            return {
                "job_id": self.job_id,
                "status": self.status,
                "progress": self.progress,
                "current_phase": self.current_phase,
                "elapsed_seconds": elapsed,
                "phases": [dict(p) for p in self.phases],
                "result": self.result,
                "error": self.error,
            }


class TotalOptimizationManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: Dict[str, TotalOptJob] = {}
        self._latest_job_id: Optional[str] = None

    def get_job(self, job_id: str) -> Optional[TotalOptJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def get_latest_job(self) -> Optional[TotalOptJob]:
        with self._lock:
            if not self._latest_job_id:
                return None
            return self._jobs.get(self._latest_job_id)

    def start_run(
        self,
        *,
        compact_vhdx: bool,
        defender_mode: str,
        boot_time: float,
        clean_junk_fn: Callable[[], Dict[str, Any]],
        clean_dev_caches_fn: Callable[[], Dict[str, Any]],
        empty_ws_fn: Callable[[], Dict[str, Any]],
        purge_standby_fn: Callable[[], Dict[str, Any]],
        get_green_advisor_paths_fn: Callable[[], List[str]],
        safe_trash_path_fn: Callable[[str], Dict[str, Any]],
        record_trash_fn: Callable[[str, int, str], None],
        get_before_after_fn: Callable[[Any], Dict[str, Any]],
        get_history_fn: Callable[[], Dict[str, Any]],
        save_last_clean_fn: Callable[[Dict[str, Any]], None],
    ) -> TotalOptJob:
        job_id = uuid.uuid4().hex[:12]
        job = TotalOptJob(job_id=job_id, compact_vhdx=compact_vhdx, defender_mode=defender_mode)
        with self._lock:
            self._jobs[job_id] = job
            self._latest_job_id = job_id

        t = threading.Thread(
            target=self._execute,
            kwargs={
                "job": job,
                "boot_time": boot_time,
                "clean_junk_fn": clean_junk_fn,
                "clean_dev_caches_fn": clean_dev_caches_fn,
                "empty_ws_fn": empty_ws_fn,
                "purge_standby_fn": purge_standby_fn,
                "get_green_advisor_paths_fn": get_green_advisor_paths_fn,
                "safe_trash_path_fn": safe_trash_path_fn,
                "record_trash_fn": record_trash_fn,
                "get_before_after_fn": get_before_after_fn,
                "get_history_fn": get_history_fn,
                "save_last_clean_fn": save_last_clean_fn,
            },
            daemon=True,
            name=f"TotalOpt-{job_id}",
        )
        t.start()
        return job

    def _execute(
        self,
        *,
        job: TotalOptJob,
        boot_time: float,
        clean_junk_fn: Callable[[], Dict[str, Any]],
        clean_dev_caches_fn: Callable[[], Dict[str, Any]],
        empty_ws_fn: Callable[[], Dict[str, Any]],
        purge_standby_fn: Callable[[], Dict[str, Any]],
        get_green_advisor_paths_fn: Callable[[], List[str]],
        safe_trash_path_fn: Callable[[str], Dict[str, Any]],
        record_trash_fn: Callable[[str, int, str], None],
        get_before_after_fn: Callable[[Any], Dict[str, Any]],
        get_history_fn: Callable[[], Dict[str, Any]],
        save_last_clean_fn: Callable[[Dict[str, Any]], None],
    ) -> None:
        try:
            # -----------------------------------------------------------------
            # PHASE 1: RESTORE POINT
            # -----------------------------------------------------------------
            job.set_phase("restore_point", "running", "Criando Ponto de Restauração (AeroDisk Radar Backup)...", 12)
            restore_point = create_restore_point_safe("AeroDisk Radar Backup")
            rp_detail = restore_point.get("message") or ("Criado com sucesso" if restore_point.get("created") else "Ignorado")
            job.set_phase("restore_point", "done", rp_detail, 24)

            # -----------------------------------------------------------------
            # PHASE 2: SAFE CLEAN + GREEN TRAFFIC-LIGHT ITEMS (NEVER RED)
            # -----------------------------------------------------------------
            job.set_phase("safe_clean", "running", "Limpando Temp, Lixeira, Caches Dev, DirectX e itens 🟢 Verdes...", 35)
            junk_report = clean_junk_fn()
            breakdown: List[Dict[str, Any]] = list(junk_report.get("breakdown", []))
            total_disk_freed = int(junk_report.get("total_bytes_freed", 0))
            total_files_removed = int(junk_report.get("total_files_removed", 0))

            dev_report = clean_dev_caches_fn()
            total_disk_freed += int(dev_report.get("total_bytes_freed", 0))
            breakdown.extend(dev_report.get("breakdown", []))

            dx_report = clean_directx_shader_cache_safe()
            dx_bytes = int(dx_report.get("freed_bytes", 0))
            if dx_bytes > 0:
                total_disk_freed += dx_bytes
                total_files_removed += int(dx_report.get("files_removed", 0))
                breakdown.append(
                    {
                        "category": "DirectX Shader Cache Temporário",
                        "bytes_freed": dx_bytes,
                        "mb_freed": round(dx_bytes / (1024 ** 2), 2),
                        "files_removed": int(dx_report.get("files_removed", 0)),
                    }
                )

            # Move Green-only user items to Windows Recycle Bin (100% reversible via Undo!)
            # 2a) Old installers (.exe, .msi >= 30d) in Downloads -> ALWAYS Recycle Bin
            dl_green = _scan_downloads_green_and_yellow()["green_installers"]
            green_trashed_bytes = 0
            green_trashed_count = 0
            trashed_paths: Set[str] = set()

            for inst in dl_green:
                try:
                    t_res = move_download_to_trash(inst["path"])
                    sz = int(t_res.get("size_bytes", 0))
                    green_trashed_bytes += sz
                    green_trashed_count += 1
                    trashed_paths.add(inst["path"].lower())
                    record_trash_fn(t_res["path"], sz, "total_opt_green_downloads")
                except Exception:
                    continue

            # 2b) Advisor Green-only items (strictly priority == "green", NEVER yellow/red)
            for gpath in get_green_advisor_paths_fn():
                if gpath.lower() in trashed_paths:
                    continue
                try:
                    res = safe_trash_path_fn(gpath)
                    if res.get("deleted"):
                        green_trashed_bytes += int(res.get("freed_bytes", 0))
                        green_trashed_count += 1
                        trashed_paths.add(gpath.lower())
                except Exception:
                    continue

            if green_trashed_count > 0:
                total_disk_freed += green_trashed_bytes
                total_files_removed += green_trashed_count
                breakdown.append(
                    {
                        "category": "Itens 🟢 Verdes enviados à Lixeira (Desfazer disponível)",
                        "bytes_freed": green_trashed_bytes,
                        "mb_freed": round(green_trashed_bytes / (1024 ** 2), 2),
                        "files_removed": green_trashed_count,
                    }
                )

            # 2c) Optional WSL/Docker VHDX Compact (ONLY when explicitly checked by user)
            vhdx_compact_result: Optional[Dict[str, Any]] = None
            if job.compact_vhdx:
                job.set_phase("safe_clean", "running", "Compactando Discos Virtuais WSL/Docker (.vhdx)...", 52)
                try:
                    adv_res = run_advanced_system_cleanup(["wsl_compact"], dry_run=False)
                    vhdx_bytes = int(adv_res.get("total_freed_bytes", 0))
                    vhdx_compact_result = {
                        "executed": True,
                        "freed_bytes": vhdx_bytes,
                        "freed_str": _fmt_size(vhdx_bytes),
                        "details": adv_res.get("results", []),
                    }
                    if vhdx_bytes > 0:
                        total_disk_freed += vhdx_bytes
                        breakdown.append(
                            {
                                "category": "Compactação WSL/Docker (.vhdx)",
                                "bytes_freed": vhdx_bytes,
                                "mb_freed": round(vhdx_bytes / (1024 ** 2), 2),
                                "files_removed": len(adv_res.get("results", [])),
                            }
                        )
                except Exception as exc:
                    vhdx_compact_result = {"executed": False, "freed_bytes": 0, "freed_str": "0 MB", "error": str(exc)}

            breakdown.sort(key=lambda x: x.get("bytes_freed", 0), reverse=True)
            job.set_phase(
                "safe_clean",
                "done",
                f"{_fmt_size(total_disk_freed)} limpos ({total_files_removed} itens • {green_trashed_count} 🟢 na Lixeira)",
                60,
            )

            # -----------------------------------------------------------------
            # PHASE 3: WIN32 RAM OPTIMIZATION (SINGLE REAL SNAPSHOT BEFORE/AFTER)
            # -----------------------------------------------------------------
            job.set_phase("ram_win32", "running", "Executando EmptyWorkingSet + Standby List (Win32 Kernel)...", 72)
            ram_before = psutil.virtual_memory()
            avail_before_gb = round(ram_before.available / (1024 ** 3), 2)

            ws_report = empty_ws_fn()
            sb_report = purge_standby_fn()

            time.sleep(0.15)
            ram_after = psutil.virtual_memory()
            avail_after_gb = round(ram_after.available / (1024 ** 3), 2)
            real_ram_freed_bytes = max(0, ram_after.available - ram_before.available)
            ws_est_bytes = int(ws_report.get("working_set_reduced_bytes", 0))

            job.set_phase(
                "ram_win32",
                "done",
                f"RAM Livre: {avail_before_gb:.2f} → {avail_after_gb:.2f} GB (+{_fmt_size(real_ram_freed_bytes)} reais • {ws_report.get('trimmed_processes', 0)} processos)",
                84,
            )

            # -----------------------------------------------------------------
            # PHASE 4: FAST WINDOWS DEFENDER SCAN (NON-BLOCKING BACKGROUND)
            # -----------------------------------------------------------------
            job.set_phase("defender", "running", "Disparando Windows Defender em segundo plano...", 90)
            defender_job_dict: Dict[str, Any]
            try:
                mode = job.defender_mode if job.defender_mode in ("quick", "downloads") else "downloads"
                djob = defender_manager.start_scan(mode=mode)
                defender_job_dict = djob.to_dict()
                job.set_phase("defender", "done", f"Windows Defender iniciado ({djob.target_label}) em 2º plano", 94)
            except Exception as exc:
                defender_job_dict = {"status": "error", "verdict": "error", "message": f"Defender indisponível: {exc}"}
                job.set_phase("defender", "done", f"Defender indisponível: {exc}", 94)

            # -----------------------------------------------------------------
            # PHASE 5: CONSOLIDATED FINAL SUMMARY
            # -----------------------------------------------------------------
            job.set_phase("summary", "running", "Consolidando Resumo Final e métricas Antes/Depois...", 97)
            save_last_clean_fn(
                {
                    "timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
                    "processes_closed_count": 0,
                    "ram_freed_gb": round(real_ram_freed_bytes / (1024 ** 3), 2),
                    "junk_removed_gb": round(total_disk_freed / (1024 ** 3), 2),
                    "restore_point_created": bool(restore_point.get("created", False)),
                    "restore_point_name": "AeroDisk Radar Backup",
                }
            )
            before_after = get_before_after_fn(ram_after)
            history = get_history_fn()

            uptime_sec = max(0, int(time.time() - boot_time))
            uptime_days = uptime_sec // 86400
            needs_restart = uptime_sec >= 7 * 86400

            final_result = {
                "timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
                "restore_point": restore_point,
                "ram_available_before_gb": avail_before_gb,
                "ram_available_after_gb": avail_after_gb,
                "ram_before_percent": round(ram_before.percent, 1),
                "ram_after_percent": round(ram_after.percent, 1),
                "ram_freed_bytes": real_ram_freed_bytes,
                "ram_freed_str": _fmt_size(real_ram_freed_bytes),
                "working_set_reduced_bytes": ws_est_bytes,
                "working_set_reduced_str": _fmt_size(ws_est_bytes),
                "ram_trimmed_processes": int(ws_report.get("trimmed_processes", 0)),
                "top_trimmed_processes": ws_report.get("top_trimmed_processes", []),
                "standby_list": sb_report,
                "disk_freed_bytes": total_disk_freed,
                "disk_freed_str": _fmt_size(total_disk_freed),
                "files_removed": total_files_removed,
                "green_trashed_count": green_trashed_count,
                "green_trashed_str": _fmt_size(green_trashed_bytes),
                "breakdown": breakdown,
                "vhdx_compact": vhdx_compact_result,
                "defender": defender_job_dict,
                "before_after": before_after,
                "history": history,
                "uptime_days": uptime_days,
                "needs_restart": needs_restart,
            }

            with job._lock:
                job.result = final_result
                job.status = "done"
                job.finished_at = time.time()
            job.set_phase("summary", "done", "Otimização Total concluída com segurança!", 100)

        except Exception as exc:
            with job._lock:
                job.status = "error"
                job.error = str(exc)
                job.finished_at = time.time()


total_opt_manager = TotalOptimizationManager()
