r"""
AeroDisk Radar — Lightweight Process Tools & 7-Day Peak History (backend/process_tools.py)
Zero background CPU overhead when idle:
1. On-Demand Port & Locked File/Folder Detector (psutil / netstat -ano / Windows Restart Manager rstrtmgr.dll)
2. On-Demand Priority / Focus Governor (updated only when tab is focused; respects Shield whitelist)
3. Lightweight 7-Day Peak History Recorder (D:\OptimizerPro\data\peak_history.json — writes ONLY on sustained peaks)
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import json
import os
import re
import socket
import subprocess
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import psutil

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

# =============================================================================
# SHARED CONSTANTS
# =============================================================================

PRIORITY_MAP: Dict[str, Tuple[int, str]] = {
    "idle": (psutil.IDLE_PRIORITY_CLASS, "Ociosa"),
    "below_normal": (psutil.BELOW_NORMAL_PRIORITY_CLASS, "Abaixo do Normal"),
    "normal": (psutil.NORMAL_PRIORITY_CLASS, "Normal"),
    "above_normal": (psutil.ABOVE_NORMAL_PRIORITY_CLASS, "Acima do Normal"),
    "high": (psutil.HIGH_PRIORITY_CLASS, "Alta"),
}

PRIORITY_REVERSE_MAP: Dict[int, Tuple[str, str]] = {
    cls_val: (key, label) for key, (cls_val, label) in PRIORITY_MAP.items()
}

# Known background apps eligible for one-click priority reduction (never core/shielded/foreground)
BACKGROUND_THROTTLE_CANDIDATES: Set[str] = {
    "chrome.exe",
    "firefox.exe",
    "msedge.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
    "steam.exe",
    "steamwebhelper.exe",
    "epicgameslauncher.exe",
    "epicwebhelper.exe",
    "eadesktop.exe",
    "ubisoftconnect.exe",
    "battlenet.exe",
    "onedrive.exe",
    "dropbox.exe",
    "discord.exe",
    "spotify.exe",
    "teams.exe",
    "ms-teams.exe",
    "slack.exe",
    "adobeipcbroker.exe",
    "creative cloud.exe",
    "googleupdate.exe",
    "microsoftedgeupdate.exe",
    "copilot.exe",
    "copilotapp.exe",
}

_RM_APP_TYPE_LABELS: Dict[int, str] = {
    0: "Desconhecido",
    1: "Janela Principal",
    2: "Outro App",
    3: "Serviço Windows",
    4: "Explorer",
    5: "Console",
    1000: "Crítico do Sistema",
}

_MODIFIED_PRIORITIES: Dict[int, int] = {}
_BATCH_SAVED_PRIORITIES: Dict[int, int] = {}
_GOV_PROC_CACHE: Dict[int, psutil.Process] = {}
_GOV_CACHE_LOCK = threading.Lock()


# =============================================================================
# 1. ON-DEMAND PORT & FILE/FOLDER LOCK DETECTOR (0% IDLE CPU)
# =============================================================================


def _enrich_pid_info(
    pid: int,
    protected_exes: Set[str],
    core_win_exes: Set[str],
) -> Dict[str, Any]:
    name = "System" if pid in (0, 4) else f"PID {pid}"
    ram_mb = 0.0
    exe_path = ""
    if pid > 4:
        try:
            proc = psutil.Process(pid)
            name = proc.name()
            ram_mb = round(proc.memory_info().rss / (1024 * 1024), 1)
            try:
                exe_path = proc.exe()
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                exe_path = ""
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

    lname = name.lower()
    is_self = pid == os.getpid()
    is_core = pid <= 4 or lname in core_win_exes
    is_protected = is_core or is_self or lname in protected_exes

    return {
        "pid": pid,
        "name": name,
        "ram_mb": ram_mb,
        "exe": exe_path,
        "is_self": is_self,
        "is_core_windows": is_core,
        "is_protected": is_protected,
        "can_terminate": (not is_core and not is_self),
    }


def _netstat_fallback_port(port: int) -> List[Dict[str, Any]]:
    """Fallback using netstat -ano (zero extra dependencies, works if psutil hits AccessDenied)."""
    found: List[Dict[str, Any]] = []
    try:
        proc = subprocess.run(
            ["netstat", "-ano"],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=CREATE_NO_WINDOW,
            errors="replace",
        )
        lines = proc.stdout.splitlines() if proc.stdout else []
    except Exception:
        return found

    port_suffix = f":{port}"
    for raw in lines:
        line = raw.strip()
        if not line or not (line.startswith("TCP") or line.startswith("UDP")):
            continue
        parts = re.split(r"\s+", line)
        if len(parts) < 4:
            continue
        proto = parts[0].upper()
        local_addr = parts[1]
        if not local_addr.endswith(port_suffix):
            continue
        if proto == "TCP" and len(parts) >= 5:
            remote_addr = parts[2]
            state = parts[3]
            pid_str = parts[4]
        else:
            remote_addr = parts[2] if len(parts) >= 3 else "*"
            state = "OPEN"
            pid_str = parts[-1]
        try:
            pid = int(pid_str)
        except ValueError:
            continue
        found.append(
            {
                "pid": pid,
                "protocol": proto,
                "local_address": local_addr,
                "remote_address": remote_addr,
                "state": state,
                "source": "netstat -ano",
            }
        )
    return found


def find_processes_by_port(
    port: int,
    protected_exes: Set[str],
    core_win_exes: Set[str],
) -> Dict[str, Any]:
    """On-demand lookup of processes listening or bound on a local TCP/UDP port."""
    if not isinstance(port, int) or port < 1 or port > 65535:
        raise ValueError("Informe uma porta válida entre 1 e 65535.")

    t0 = time.perf_counter()
    raw_matches: List[Dict[str, Any]] = []
    seen_keys: Set[Tuple[int, str, str, str]] = set()
    used_fallback = False

    try:
        conns = psutil.net_connections(kind="inet")
        for c in conns:
            if not c.laddr or c.laddr.port != port:
                continue
            proto = "TCP" if c.type == socket.SOCK_STREAM else "UDP"
            local_addr = f"{c.laddr.ip}:{c.laddr.port}"
            remote_addr = f"{c.raddr.ip}:{c.raddr.port}" if c.raddr else "*"
            state = c.status if c.status and c.status != psutil.CONN_NONE else ("OPEN" if proto == "UDP" else "")
            pid = int(c.pid) if c.pid is not None else 0
            key = (pid, proto, local_addr, state)
            if key not in seen_keys:
                seen_keys.add(key)
                raw_matches.append(
                    {
                        "pid": pid,
                        "protocol": proto,
                        "local_address": local_addr,
                        "remote_address": remote_addr,
                        "state": state,
                        "source": "psutil",
                    }
                )
    except (psutil.AccessDenied, OSError):
        used_fallback = True

    if not raw_matches or used_fallback:
        for entry in _netstat_fallback_port(port):
            key = (entry["pid"], entry["protocol"], entry["local_address"], entry["state"])
            if key not in seen_keys:
                seen_keys.add(key)
                raw_matches.append(entry)

    results: List[Dict[str, Any]] = []
    for item in raw_matches:
        pid = int(item["pid"])
        info = _enrich_pid_info(pid, protected_exes, core_win_exes)
        results.append(
            {
                **info,
                "protocol": item["protocol"],
                "local_address": item["local_address"],
                "remote_address": item["remote_address"],
                "state": item["state"],
                "lock_source": f"{item['protocol']} {item['local_address']} ({item['state'] or 'ATIVO'})",
            }
        )

    results.sort(key=lambda r: (0 if r["state"] == "LISTEN" else 1, -r["ram_mb"], r["pid"]))
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "ok": True,
        "mode": "port",
        "query": str(port),
        "port": port,
        "count": len(results),
        "elapsed_ms": elapsed_ms,
        "results": results,
    }


# -----------------------------------------------------------------------------
# Native Windows Restart Manager (rstrtmgr.dll) structs (exact Win32 SDK layout)
# -----------------------------------------------------------------------------

_CCH_RM_MAX_APP_NAME = 255
_CCH_RM_MAX_SVC_NAME = 63
_ERROR_MORE_DATA = 234


class _RM_UNIQUE_PROCESS(ctypes.Structure):
    _fields_ = [
        ("dwProcessId", wintypes.DWORD),
        ("ProcessStartTime", wintypes.FILETIME),
    ]


class _RM_PROCESS_INFO(ctypes.Structure):
    _fields_ = [
        ("Process", _RM_UNIQUE_PROCESS),
        ("strAppName", wintypes.WCHAR * (_CCH_RM_MAX_APP_NAME + 1)),
        ("strServiceShortName", wintypes.WCHAR * (_CCH_RM_MAX_SVC_NAME + 1)),
        ("ApplicationType", wintypes.DWORD),
        ("AppStatus", wintypes.ULONG),
        ("TSSessionId", wintypes.DWORD),
        ("bRestartable", wintypes.BOOL),
    ]


def _restart_manager_lockers(file_paths: List[str]) -> List[Dict[str, Any]]:
    """Queries Windows Restart Manager for processes holding locks on the given file paths."""
    if not file_paths:
        return []
    try:
        rstrtmgr = ctypes.WinDLL("rstrtmgr")
    except OSError:
        return []

    rstrtmgr.RmStartSession.argtypes = [
        ctypes.POINTER(wintypes.DWORD),
        wintypes.DWORD,
        wintypes.LPWSTR,
    ]
    rstrtmgr.RmStartSession.restype = wintypes.DWORD

    rstrtmgr.RmRegisterResources.argtypes = [
        wintypes.DWORD,
        wintypes.UINT,
        ctypes.POINTER(wintypes.LPCWSTR),
        wintypes.UINT,
        ctypes.c_void_p,
        wintypes.UINT,
        ctypes.c_void_p,
    ]
    rstrtmgr.RmRegisterResources.restype = wintypes.DWORD

    rstrtmgr.RmGetList.argtypes = [
        wintypes.DWORD,
        ctypes.POINTER(wintypes.UINT),
        ctypes.POINTER(wintypes.UINT),
        ctypes.POINTER(_RM_PROCESS_INFO),
        ctypes.POINTER(wintypes.DWORD),
    ]
    rstrtmgr.RmGetList.restype = wintypes.DWORD

    rstrtmgr.RmEndSession.argtypes = [wintypes.DWORD]
    rstrtmgr.RmEndSession.restype = wintypes.DWORD

    session_handle = wintypes.DWORD(0)
    session_key = ctypes.create_unicode_buffer(uuid.uuid4().hex)
    err = rstrtmgr.RmStartSession(ctypes.byref(session_handle), 0, session_key)
    if err != 0:
        return []

    found: List[Dict[str, Any]] = []
    try:
        arr_type = wintypes.LPCWSTR * len(file_paths)
        c_files = arr_type(*file_paths)
        err = rstrtmgr.RmRegisterResources(
            session_handle,
            len(file_paths),
            c_files,
            0,
            None,
            0,
            None,
        )
        if err != 0:
            return []

        needed = wintypes.UINT(0)
        count = wintypes.UINT(0)
        reboot_reasons = wintypes.DWORD(0)
        err = rstrtmgr.RmGetList(
            session_handle,
            ctypes.byref(needed),
            ctypes.byref(count),
            None,
            ctypes.byref(reboot_reasons),
        )
        if err == _ERROR_MORE_DATA and needed.value > 0:
            buf_size = int(needed.value) + 8
            buf = (_RM_PROCESS_INFO * buf_size)()
            count = wintypes.UINT(buf_size)
            err = rstrtmgr.RmGetList(
                session_handle,
                ctypes.byref(needed),
                ctypes.byref(count),
                buf,
                ctypes.byref(reboot_reasons),
            )
            if err == 0:
                for i in range(int(count.value)):
                    item = buf[i]
                    pid = int(item.Process.dwProcessId)
                    if pid <= 0:
                        continue
                    app_type = _RM_APP_TYPE_LABELS.get(int(item.ApplicationType), "Aplicativo")
                    found.append(
                        {
                            "pid": pid,
                            "rm_app_name": str(item.strAppName or "").strip(),
                            "app_type": app_type,
                            "lock_source": f"Restart Manager ({app_type})",
                        }
                    )
    finally:
        rstrtmgr.RmEndSession(session_handle)

    return found


def _collect_sample_files_in_dir(root_dir: str, max_files: int = 64, budget_secs: float = 1.5) -> List[str]:
    files: List[str] = []
    deadline = time.perf_counter() + budget_secs
    stack: List[Tuple[str, int]] = [(root_dir, 0)]
    while stack and len(files) < max_files and time.perf_counter() < deadline:
        cur, depth = stack.pop()
        if depth > 2:
            continue
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    if len(files) >= max_files or time.perf_counter() >= deadline:
                        break
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_file(follow_symlinks=False):
                            files.append(entry.path)
                        elif entry.is_dir(follow_symlinks=False) and depth < 2:
                            stack.append((entry.path, depth + 1))
                    except OSError:
                        continue
        except OSError:
            continue
    return files


def _scan_psutil_handles_for_dir(target_norm_lower: str, budget_secs: float = 2.0) -> List[Dict[str, Any]]:
    """Bounded psutil scan matching CWD or open files inside a locked folder."""
    matches: List[Dict[str, Any]] = []
    seen_pids: Set[int] = set()
    deadline = time.perf_counter() + budget_secs
    prefix = target_norm_lower.rstrip("\\") + "\\"
    self_pid = os.getpid()

    for proc in psutil.process_iter(["pid", "name"]):
        if time.perf_counter() >= deadline:
            break
        pid = int(proc.info.get("pid") or 0)
        if pid <= 4 or pid == self_pid or pid in seen_pids:
            continue
        matched_reason = ""
        try:
            cwd = proc.cwd()
            if cwd:
                cwd_low = os.path.normpath(cwd).lower()
                if cwd_low == target_norm_lower or cwd_low.startswith(prefix):
                    matched_reason = f"CWD em {os.path.basename(cwd_low) or target_norm_lower}"
        except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
            pass

        if not matched_reason:
            try:
                for f in proc.open_files():
                    fpath = os.path.normpath(f.path).lower()
                    if fpath == target_norm_lower or fpath.startswith(prefix):
                        matched_reason = f"Arquivo aberto ({os.path.basename(f.path)})"
                        break
            except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                pass

        if matched_reason:
            seen_pids.add(pid)
            matches.append(
                {
                    "pid": pid,
                    "app_type": "Handle / Pasta",
                    "lock_source": matched_reason,
                }
            )
    return matches


def find_processes_locking_path(
    target_path: str,
    protected_exes: Set[str],
    core_win_exes: Set[str],
) -> Dict[str, Any]:
    """On-demand detection of processes locking a file or folder (Restart Manager + bounded handle scan)."""
    raw = (target_path or "").strip().strip('"')
    if not raw:
        raise ValueError("Informe o caminho de um arquivo ou pasta.")
    abs_path = os.path.abspath(raw)
    if not os.path.exists(abs_path):
        raise FileNotFoundError(f"Caminho não encontrado: {abs_path}")

    t0 = time.perf_counter()
    is_dir = os.path.isdir(abs_path)
    norm_low = os.path.normpath(abs_path).lower()

    lock_hits: Dict[int, Dict[str, Any]] = {}

    if is_dir:
        sample_files = _collect_sample_files_in_dir(abs_path, max_files=64, budget_secs=1.5)
        for hit in _restart_manager_lockers(sample_files):
            lock_hits[hit["pid"]] = hit
        for hit in _scan_psutil_handles_for_dir(norm_low, budget_secs=2.0):
            if hit["pid"] not in lock_hits:
                lock_hits[hit["pid"]] = hit
    else:
        for hit in _restart_manager_lockers([abs_path]):
            lock_hits[hit["pid"]] = hit
        # Also verify exact file match if Restart Manager returned nothing
        if not lock_hits:
            deadline = time.perf_counter() + 1.5
            self_pid = os.getpid()
            for proc in psutil.process_iter(["pid", "name"]):
                if time.perf_counter() >= deadline:
                    break
                pid = int(proc.info.get("pid") or 0)
                if pid <= 4 or pid == self_pid:
                    continue
                try:
                    for f in proc.open_files():
                        if os.path.normpath(f.path).lower() == norm_low:
                            lock_hits[pid] = {
                                "pid": pid,
                                "app_type": "Handle Aberto",
                                "lock_source": f"Handle em {os.path.basename(abs_path)}",
                            }
                            break
                except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                    continue

    results: List[Dict[str, Any]] = []
    for pid, meta in lock_hits.items():
        info = _enrich_pid_info(pid, protected_exes, core_win_exes)
        if meta.get("rm_app_name") and info["name"].startswith("PID "):
            info["name"] = meta["rm_app_name"]
        results.append(
            {
                **info,
                "app_type": meta.get("app_type", "Aplicativo"),
                "lock_source": meta.get("lock_source", "Restart Manager"),
            }
        )

    results.sort(key=lambda r: (-r["ram_mb"], r["pid"]))
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "ok": True,
        "mode": "file_lock",
        "query": abs_path,
        "is_dir": is_dir,
        "count": len(results),
        "elapsed_ms": elapsed_ms,
        "results": results,
    }


def pick_local_path_dialog(kind: str = "file") -> Dict[str, Any]:
    """Opens native Windows file/folder dialog on demand via hidden PowerShell (0 bytes added to PyInstaller)."""
    if kind == "folder":
        ps_script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$owner = New-Object System.Windows.Forms.Form; $owner.TopMost = $true; "
            "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
            "$d.Description = 'Selecione a pasta travada'; "
            "$r = $d.ShowDialog($owner); "
            "if ($r -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $d.SelectedPath }; "
            "$owner.Dispose()"
        )
    else:
        ps_script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$owner = New-Object System.Windows.Forms.Form; $owner.TopMost = $true; "
            "$d = New-Object System.Windows.Forms.OpenFileDialog; "
            "$d.Title = 'Selecione o arquivo travado'; "
            "$d.Filter = 'Todos os arquivos (*.*)|*.*'; "
            "$r = $d.ShowDialog($owner); "
            "if ($r -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $d.FileName }; "
            "$owner.Dispose()"
        )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=120,
            creationflags=CREATE_NO_WINDOW,
            errors="replace",
        )
        selected = (res.stdout or "").strip()
        if selected:
            return {"cancelled": False, "path": selected}
        return {"cancelled": True, "path": ""}
    except Exception as exc:
        raise RuntimeError(f"Não foi possível abrir o seletor do Windows: {exc}") from exc


def terminate_target_process(
    pid: int,
    protected_exes: Set[str],
    core_win_exes: Set[str],
    confirm_protected: bool = False,
) -> Dict[str, Any]:
    """Terminates a target PID safely, blocking core Windows processes and requiring explicit confirmation for shielded apps."""
    if pid <= 4 or pid == os.getpid():
        raise PermissionError("Não é permitido encerrar processos críticos do sistema ou o próprio AeroDisk Radar.")

    try:
        proc = psutil.Process(pid)
        pname = proc.name()
    except psutil.NoSuchProcess as exc:
        raise FileNotFoundError(f"O processo PID {pid} já não está mais em execução.") from exc
    except psutil.AccessDenied as exc:
        raise PermissionError(f"Acesso negado ao inspecionar o processo PID {pid}.") from exc

    lname = pname.lower()
    if lname in core_win_exes:
        raise PermissionError(f"'{pname}' é um processo crítico do Windows e está bloqueado.")

    if lname in protected_exes and not confirm_protected:
        raise PermissionError(
            f"'{pname}' está protegido pelo Escudo (IA/Dev/Jogos). Confirme explicitamente para encerrar."
        )

    ram_mb = 0.0
    try:
        ram_mb = round(proc.memory_info().rss / (1024 * 1024), 1)
    except Exception:
        pass

    try:
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except psutil.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2.0)
    except psutil.AccessDenied as exc:
        raise PermissionError(f"Acesso negado para encerrar '{pname}' (PID {pid}). Execute como Administrador.") from exc
    except psutil.NoSuchProcess:
        pass

    return {
        "ok": True,
        "pid": pid,
        "name": pname,
        "freed_ram_mb": ram_mb,
        "message": f"Processo '{pname}' (PID {pid}) encerrado com sucesso (~{ram_mb:.1f} MB liberados).",
    }


# =============================================================================
# 2. SIMPLE PRIORITY / FOCUS GOVERNOR (NO BACKGROUND POLLING)
# =============================================================================


def _get_priority_info(proc: psutil.Process) -> Tuple[str, str]:
    try:
        val = int(proc.nice())
        return PRIORITY_REVERSE_MAP.get(val, ("normal", "Normal"))
    except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
        return ("unknown", "--")


def list_top_processes_for_governor(
    sort_by: str,
    limit: int,
    protected_exes: Set[str],
    core_win_exes: Set[str],
    ai_exes: Set[str],
    dev_exes: Set[str],
    gaming_exes: Set[str],
    foreground_pids: Set[int],
) -> Dict[str, Any]:
    """Lists top CPU/RAM processes with live priority class. Only called when the tab is focused."""
    limit = max(5, min(60, int(limit or 25)))
    sort_key = "ram" if sort_by == "ram" else "cpu"
    logical_cpus = float(psutil.cpu_count(logical=True) or 1)
    self_pid = os.getpid()

    with _GOV_CACHE_LOCK:
        was_cold = len(_GOV_PROC_CACHE) == 0
        current_pids = set(psutil.pids())

        # Prune dead PIDs
        for dead in list(_GOV_PROC_CACHE.keys()):
            if dead not in current_pids:
                _GOV_PROC_CACHE.pop(dead, None)

        # Register new processes
        for pid in current_pids:
            if pid <= 4 or pid in _GOV_PROC_CACHE:
                continue
            try:
                p = psutil.Process(pid)
                p.cpu_percent(interval=None)
                _GOV_PROC_CACHE[pid] = p
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        if was_cold:
            time.sleep(0.16)

        rows: List[Dict[str, Any]] = []
        for pid, p in list(_GOV_PROC_CACHE.items()):
            try:
                with p.oneshot():
                    pname = p.name()
                    raw_cpu = p.cpu_percent(interval=None)
                    cpu_norm = min(100.0, max(0.0, round(raw_cpu / logical_cpus, 1)))
                    mem_info = p.memory_info()
                    ram_mb = round(mem_info.rss / (1024 * 1024), 1)
                    prio_key, prio_label = _get_priority_info(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                _GOV_PROC_CACHE.pop(pid, None)
                continue

            lname = pname.lower()
            is_self = pid == self_pid
            is_core = lname in core_win_exes
            is_ai = lname in ai_exes
            is_dev = lname in dev_exes
            is_game = lname in gaming_exes
            is_protected = is_core or is_self or lname in protected_exes
            is_fg = pid in foreground_pids
            is_bg_candidate = (
                lname in BACKGROUND_THROTTLE_CANDIDATES
                and not is_protected
                and not is_fg
            )

            if is_core:
                prot_tag = "Windows"
            elif is_ai:
                prot_tag = "IA"
            elif is_game:
                prot_tag = "Jogo"
            elif is_dev:
                prot_tag = "Dev"
            elif is_self:
                prot_tag = "AeroDisk"
            elif is_protected:
                prot_tag = "Escudo"
            else:
                prot_tag = ""

            rows.append(
                {
                    "pid": pid,
                    "name": pname,
                    "cpu_percent": cpu_norm,
                    "ram_mb": ram_mb,
                    "priority_key": prio_key,
                    "priority_label": prio_label,
                    "is_core_windows": is_core,
                    "is_protected": is_protected,
                    "protection_tag": prot_tag,
                    "is_foreground": is_fg,
                    "is_background_candidate": is_bg_candidate,
                    "can_lower": (not is_protected and not is_core and not is_self),
                    "can_boost": (not is_core and not is_self and pid > 4),
                    "modified": pid in _MODIFIED_PRIORITIES or pid in _BATCH_SAVED_PRIORITIES,
                }
            )

    if sort_key == "ram":
        rows.sort(key=lambda r: (-r["ram_mb"], -r["cpu_percent"], r["name"].lower()))
    else:
        rows.sort(key=lambda r: (-r["cpu_percent"], -r["ram_mb"], r["name"].lower()))

    vm = psutil.virtual_memory()
    return {
        "ok": True,
        "sort": sort_key,
        "cpu_total_percent": round(psutil.cpu_percent(interval=None), 1),
        "ram_percent": round(vm.percent, 1),
        "ram_available_gb": round(vm.available / (1024 ** 3), 2),
        "batch_reduced_count": len(_BATCH_SAVED_PRIORITIES),
        "count": len(rows[:limit]),
        "total_scanned": len(rows),
        "processes": rows[:limit],
    }


def set_process_priority_safe(
    pid: int,
    level: str,
    protected_exes: Set[str],
    core_win_exes: Set[str],
) -> Dict[str, Any]:
    """Safely adjusts process priority class (never allows Realtime; shields protected exes from lowering)."""
    if level not in PRIORITY_MAP:
        raise ValueError(f"Prioridade inválida: '{level}'. Use: idle, below_normal, normal, above_normal ou high.")
    if pid <= 4 or pid == os.getpid():
        raise PermissionError("Não é permitido alterar a prioridade de processos críticos do sistema ou do próprio AeroDisk Radar.")

    try:
        proc = psutil.Process(pid)
        pname = proc.name()
        current_nice = int(proc.nice())
    except psutil.NoSuchProcess as exc:
        raise FileNotFoundError(f"Processo PID {pid} não encontrado.") from exc
    except psutil.AccessDenied as exc:
        raise PermissionError(f"Acesso negado ao acessar PID {pid}.") from exc

    lname = pname.lower()
    if lname in core_win_exes:
        raise PermissionError(f"'{pname}' pertence ao núcleo do Windows e não pode ser alterado.")

    if level in ("idle", "below_normal") and lname in protected_exes:
        raise PermissionError(f"'{pname}' está protegido pelo Escudo e não pode ter a prioridade reduzida.")

    target_cls, target_label = PRIORITY_MAP[level]
    if pid not in _MODIFIED_PRIORITIES:
        _MODIFIED_PRIORITIES[pid] = current_nice

    try:
        proc.nice(target_cls)
    except psutil.AccessDenied as exc:
        raise PermissionError(f"Acesso negado ao alterar prioridade de '{pname}' (execute como Administrador).") from exc

    if level == "normal":
        _MODIFIED_PRIORITIES.pop(pid, None)
        _BATCH_SAVED_PRIORITIES.pop(pid, None)

    return {
        "ok": True,
        "pid": pid,
        "name": pname,
        "priority_key": level,
        "priority_label": target_label,
        "message": f"Prioridade de '{pname}' (PID {pid}) definida para {target_label}.",
    }


def reduce_background_priorities(
    level: str,
    protected_exes: Set[str],
    core_win_exes: Set[str],
    foreground_pids: Set[int],
) -> Dict[str, Any]:
    """Lowers priority on known non-protected, non-foreground background apps (browsers, launchers, updaters)."""
    if level not in ("below_normal", "idle"):
        level = "below_normal"
    target_cls, target_label = PRIORITY_MAP[level]
    self_pid = os.getpid()
    changed: List[Dict[str, Any]] = []
    skipped_protected = 0

    for proc in psutil.process_iter(["pid", "name"]):
        pid = int(proc.info.get("pid") or 0)
        pname = str(proc.info.get("name") or "")
        lname = pname.lower()
        if pid <= 4 or pid == self_pid or lname not in BACKGROUND_THROTTLE_CANDIDATES:
            continue
        if pid in foreground_pids or lname in core_win_exes or lname in protected_exes:
            skipped_protected += 1
            continue
        try:
            cur_nice = int(proc.nice())
            if cur_nice == target_cls:
                continue
            if pid not in _BATCH_SAVED_PRIORITIES:
                _BATCH_SAVED_PRIORITIES[pid] = cur_nice
            proc.nice(target_cls)
            changed.append({"pid": pid, "name": pname})
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue

    return {
        "ok": True,
        "level": level,
        "label": target_label,
        "changed_count": len(changed),
        "skipped_protected": skipped_protected,
        "batch_reduced_count": len(_BATCH_SAVED_PRIORITIES),
        "changed": changed[:20],
        "message": (
            f"{len(changed)} processo(s) de fundo reduzido(s) para {target_label}."
            if changed
            else f"Nenhum processo de fundo elegível precisava ser reduzido ({skipped_protected} protegido(s)/em foco)."
        ),
    }


def restore_background_priorities() -> Dict[str, Any]:
    """Restores all processes lowered by reduce_background_priorities() to their original priority."""
    restored = 0
    for pid, orig_nice in list(_BATCH_SAVED_PRIORITIES.items()):
        try:
            p = psutil.Process(pid)
            p.nice(orig_nice)
            restored += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            pass
        finally:
            _BATCH_SAVED_PRIORITIES.pop(pid, None)
            _MODIFIED_PRIORITIES.pop(pid, None)

    return {
        "ok": True,
        "restored_count": restored,
        "batch_reduced_count": len(_BATCH_SAVED_PRIORITIES),
        "message": (
            f"Prioridade restaurada em {restored} processo(s) de fundo."
            if restored
            else "Nenhum processo em lote aguardando restauração."
        ),
    }


# =============================================================================
# 3. LIGHTWEIGHT 7-DAY PEAK HISTORY RECORDER (D:\OptimizerPro\data\peak_history.json)
# =============================================================================


class PeakHistoryRecorder:
    CPU_THRESHOLD = 80.0
    RAM_THRESHOLD = 85.0
    SUSTAIN_SAMPLES = 2
    MIN_SAMPLE_INTERVAL_SECS = 5.0
    COOLDOWN_SECONDS = 60.0
    RETENTION_DAYS = 7
    MAX_ENTRIES = 500

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = Path(data_dir)
        self._file_path = self._data_dir / "peak_history.json"
        self._lock = threading.RLock()
        self._last_sample_ts = 0.0
        self._last_record_ts = 0.0
        self._consec_cpu_high = 0
        self._consec_ram_high = 0
        self._entries: List[Dict[str, Any]] = []
        self._load_locked()

    @property
    def file_path(self) -> Path:
        return self._file_path

    def _ensure_dir(self) -> None:
        self._data_dir.mkdir(parents=True, exist_ok=True)

    def _prune_locked(self, entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        cutoff = time.time() - (self.RETENTION_DAYS * 86400)
        kept = [e for e in entries if float(e.get("ts", 0.0)) >= cutoff]
        if len(kept) > self.MAX_ENTRIES:
            kept = kept[-self.MAX_ENTRIES :]
        return kept

    def _load_locked(self) -> None:
        if not self._file_path.exists():
            self._entries = []
            return
        try:
            raw = json.loads(self._file_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                self._entries = self._prune_locked(raw)
            else:
                self._entries = []
        except Exception:
            self._entries = []

    def _save_locked(self) -> None:
        self._ensure_dir()
        self._entries = self._prune_locked(self._entries)
        tmp_path = self._file_path.with_suffix(".json.tmp")
        payload = json.dumps(self._entries, ensure_ascii=False, indent=2)
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(str(tmp_path), str(self._file_path))

    def _capture_top3(self, focus: str = "cpu") -> List[Dict[str, Any]]:
        """Lightweight single-pass top 3 consumer capture executed ONLY when a peak occurs."""
        logical_cpus = float(psutil.cpu_count(logical=True) or 1)
        procs: List[psutil.Process] = []
        for p in psutil.process_iter(["pid", "name"]):
            pid = int(p.info.get("pid") or 0)
            if pid <= 4:
                continue
            try:
                p.cpu_percent(interval=None)
                procs.append(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        time.sleep(0.15)
        items: List[Dict[str, Any]] = []
        for p in procs:
            try:
                with p.oneshot():
                    pname = p.name()
                    cpu_norm = min(100.0, max(0.0, round(p.cpu_percent(interval=None) / logical_cpus, 1)))
                    ram_mb = round(p.memory_info().rss / (1024 * 1024), 1)
                    items.append(
                        {
                            "pid": int(p.pid),
                            "name": pname,
                            "cpu_percent": cpu_norm,
                            "ram_mb": ram_mb,
                        }
                    )
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                continue

        if focus == "ram":
            items.sort(key=lambda x: (-x["ram_mb"], -x["cpu_percent"]))
        else:
            items.sort(key=lambda x: (-x["cpu_percent"], -x["ram_mb"]))
        return items[:3]

    def sample(
        self,
        cpu_pct: Optional[float] = None,
        ram_pct: Optional[float] = None,
    ) -> Optional[Dict[str, Any]]:
        """O(1) peak check. Never scans processes or writes disk unless sustained peak threshold is crossed."""
        now = time.time()
        with self._lock:
            if (now - self._last_sample_ts) < self.MIN_SAMPLE_INTERVAL_SECS:
                return None
            self._last_sample_ts = now

        try:
            c_val = float(cpu_pct) if cpu_pct is not None else float(psutil.cpu_percent(interval=None))
            r_val = float(ram_pct) if ram_pct is not None else float(psutil.virtual_memory().percent)
        except Exception:
            return None

        with self._lock:
            self._consec_cpu_high = (self._consec_cpu_high + 1) if c_val > self.CPU_THRESHOLD else 0
            self._consec_ram_high = (self._consec_ram_high + 1) if r_val > self.RAM_THRESHOLD else 0

            cpu_tripped = self._consec_cpu_high >= self.SUSTAIN_SAMPLES
            ram_tripped = self._consec_ram_high >= self.SUSTAIN_SAMPLES

            if not (cpu_tripped or ram_tripped):
                return None
            if (now - self._last_record_ts) < self.COOLDOWN_SECONDS:
                return None
            self._last_record_ts = now

        trigger = "CPU+RAM" if (cpu_tripped and ram_tripped) else ("CPU" if cpu_tripped else "RAM")
        focus = "cpu" if cpu_tripped else "ram"
        top3 = self._capture_top3(focus=focus)
        entry = {
            "id": uuid.uuid4().hex[:10],
            "ts": round(now, 1),
            "timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            "trigger": trigger,
            "cpu_percent": round(c_val, 1),
            "ram_percent": round(r_val, 1),
            "top_processes": top3,
        }
        with self._lock:
            self._entries.append(entry)
            try:
                self._save_locked()
            except OSError:
                pass
        return entry

    def record_manual_snapshot(self) -> Dict[str, Any]:
        """Captures an immediate snapshot (user button) and persists it to disk D:."""
        now = time.time()
        c_val = round(float(psutil.cpu_percent(interval=None)), 1)
        r_val = round(float(psutil.virtual_memory().percent), 1)
        focus = "ram" if r_val >= c_val else "cpu"
        top3 = self._capture_top3(focus=focus)
        entry = {
            "id": uuid.uuid4().hex[:10],
            "ts": round(now, 1),
            "timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            "trigger": "Manual",
            "cpu_percent": c_val,
            "ram_percent": r_val,
            "top_processes": top3,
        }
        with self._lock:
            self._entries.append(entry)
            self._save_locked()
        return entry

    def get_history(self) -> Dict[str, Any]:
        with self._lock:
            self._entries = self._prune_locked(self._entries)
            ordered = list(reversed(self._entries))
            max_cpu = max((float(e.get("cpu_percent", 0.0)) for e in ordered), default=0.0)
            max_ram = max((float(e.get("ram_percent", 0.0)) for e in ordered), default=0.0)
            size_bytes = self._file_path.stat().st_size if self._file_path.exists() else 0
            return {
                "ok": True,
                "file_path": str(self._file_path),
                "file_size_kb": round(size_bytes / 1024.0, 1),
                "retention_days": self.RETENTION_DAYS,
                "thresholds": {
                    "cpu_percent": self.CPU_THRESHOLD,
                    "ram_percent": self.RAM_THRESHOLD,
                    "sustain_samples": self.SUSTAIN_SAMPLES,
                    "cooldown_seconds": int(self.COOLDOWN_SECONDS),
                },
                "count": len(ordered),
                "max_cpu_percent": round(max_cpu, 1),
                "max_ram_percent": round(max_ram, 1),
                "entries": ordered,
            }

    def clear_history(self) -> Dict[str, Any]:
        with self._lock:
            self._entries = []
            try:
                self._save_locked()
            except OSError:
                pass
        return {"ok": True, "count": 0, "message": "Histórico de picos limpo."}
