r"""
AeroDisk Radar — Advanced Performance Modules (backend/system_extras.py)
1. RAM Auto-Pilot Watchdog (polls every 10s; triggers EmptyWorkingSet when RAM > 85% without closing apps)
2. Windows Startup Manager (reads & safely toggles HKCU and HKLM Run entries via reversible backup key)
3. Safe Orphan Dev Caches Cleaner (pip cache purge, npm cache clean, docker image prune -f — never touches active containers/projects)
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
import winreg
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

import psutil

# =============================================================================
# 1. RAM AUTO-PILOT WATCHDOG (SILENT BACKGROUND MONITOR — > 85%)
# =============================================================================


class RamAutoPilotWatchdog:
    POLL_INTERVAL_SECONDS = 10.0
    COOLDOWN_SECONDS = 300.0  # Cooldown obrigatório de 5 minutos (anti-thrashing)

    def __init__(
        self,
        trim_fn: Callable[[], Dict[str, Any]],
        initial_enabled: bool = False,
        threshold_percent: float = 85.0,
        on_state_change: Optional[Callable[[bool, float], None]] = None,
        on_tick: Optional[Callable[[], Any]] = None,
    ) -> None:
        self._trim_fn = trim_fn
        self._on_state_change = on_state_change
        self._on_tick = on_tick
        self._lock = threading.RLock()
        self._enabled = bool(initial_enabled)
        self._threshold = float(threshold_percent)
        self._trigger_count = 0
        self._total_freed_bytes = 0
        self._last_triggered_ts = 0.0
        self._last_triggered_str: Optional[str] = None
        self._logs: Deque[Dict[str, Any]] = deque(maxlen=60)
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="AeroDisk-RAM-Watchdog", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop_event.wait(self.POLL_INTERVAL_SECONDS):
            if self._on_tick is not None:
                try:
                    self._on_tick()
                except Exception:
                    pass
            with self._lock:
                enabled = self._enabled
                threshold = self._threshold
                since_last = time.time() - self._last_triggered_ts
            if not enabled:
                continue
            try:
                vm = psutil.virtual_memory()
                if vm.percent > threshold and since_last >= self.COOLDOWN_SECONDS:
                    self._execute_auto_trim(vm.percent)
            except Exception:
                continue

    def _execute_auto_trim(self, ram_before_pct: float) -> None:
        vm_before = psutil.virtual_memory()
        avail_before_gb = round(vm_before.available / (1024 ** 3), 2)
        res = self._trim_fn()
        vm_after = psutil.virtual_memory()
        freed_bytes = int(res.get("system_ram_freed_bytes", max(0, vm_after.available - vm_before.available)))
        ws_reduced_bytes = int(res.get("working_set_reduced_bytes", res.get("working_set_freed_bytes", 0)))
        ram_after_pct = float(res.get("ram_after_percent", vm_after.percent))
        avail_after_gb = float(res.get("ram_available_after_gb", round(vm_after.available / (1024 ** 3), 2)))
        avail_before_gb = float(res.get("ram_available_before_gb", avail_before_gb))
        trimmed = int(res.get("trimmed_processes", 0))
        now_str = datetime.now().strftime("%H:%M:%S")
        freed_mb = round(freed_bytes / (1024 * 1024), 1)
        freed_gb = round(freed_bytes / (1024 ** 3), 2)
        ws_mb = round(ws_reduced_bytes / (1024 * 1024), 1)

        entry = {
            "timestamp": now_str,
            "ram_before_percent": round(ram_before_pct, 1),
            "ram_after_percent": round(ram_after_pct, 1),
            "ram_available_before_gb": avail_before_gb,
            "ram_available_after_gb": avail_after_gb,
            "freed_bytes": freed_bytes,
            "freed_mb": freed_mb,
            "freed_gb": freed_gb,
            "working_set_reduced_mb": ws_mb,
            "trimmed_processes": trimmed,
            "message": (
                f"[{now_str}] Watchdog RAM Livre: {avail_before_gb:.2f} GB → {avail_after_gb:.2f} GB "
                f"(+{freed_mb:.0f} MB reais • WS est.: {ws_mb:.0f} MB em {trimmed} processos • cooldown 5 min)."
            ),
        }
        with self._lock:
            self._trigger_count += 1
            self._total_freed_bytes += freed_bytes
            self._last_triggered_ts = time.time()
            self._last_triggered_str = now_str
            self._logs.appendleft(entry)

    def configure(self, enabled: bool, threshold_percent: Optional[float] = None) -> Dict[str, Any]:
        with self._lock:
            self._enabled = bool(enabled)
            if threshold_percent is not None:
                self._threshold = max(60.0, min(95.0, float(threshold_percent)))
            state_enabled = self._enabled
            state_thresh = self._threshold
            if state_enabled:
                now_str = datetime.now().strftime("%H:%M:%S")
                vm_now = psutil.virtual_memory()
                avail_now = round(vm_now.available / (1024 ** 3), 2)
                self._logs.appendleft(
                    {
                        "timestamp": now_str,
                        "ram_before_percent": round(vm_now.percent, 1),
                        "ram_after_percent": round(vm_now.percent, 1),
                        "ram_available_before_gb": avail_now,
                        "ram_available_after_gb": avail_now,
                        "freed_bytes": 0,
                        "freed_mb": 0.0,
                        "freed_gb": 0.0,
                        "trimmed_processes": 0,
                        "message": f"[{now_str}] Piloto Automático ativado (gatilho > {state_thresh:.0f}% • cooldown 5 min • janela em foco protegida).",
                    }
                )
        if self._on_state_change:
            self._on_state_change(state_enabled, state_thresh)
        return self.get_status()

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            logs_list = list(self._logs)
            remaining_cd = max(0, int(self.COOLDOWN_SECONDS - (time.time() - self._last_triggered_ts))) if self._last_triggered_ts > 0 else 0
            return {
                "enabled": self._enabled,
                "threshold_percent": self._threshold,
                "poll_interval_seconds": int(self.POLL_INTERVAL_SECONDS),
                "cooldown_seconds": int(self.COOLDOWN_SECONDS),
                "cooldown_remaining_seconds": remaining_cd,
                "trigger_count": self._trigger_count,
                "total_freed_mb": round(self._total_freed_bytes / (1024 * 1024), 1),
                "total_freed_gb": round(self._total_freed_bytes / (1024 ** 3), 2),
                "last_triggered": self._last_triggered_str,
                "last_log": logs_list[0] if logs_list else None,
                "logs": logs_list,
            }


# =============================================================================
# 2. WINDOWS STARTUP MANAGER (HKCU & HKLM RUN KEYS — SAFE REVERSIBLE TOGGLE)
# =============================================================================

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
DISABLED_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run_AeroDiskDisabled"

HEAVY_STARTUP_KEYWORDS = (
    "steam", "epic", "discord", "spotify", "teams", "adobe", "creative cloud",
    "docker", "onedrive", "dropbox", "razer", "icue", "lghub", "armoury",
    "overwolf", "riot", "battle.net", "ea", "ubisoft", "xbox", "copilot", "edge", "chrome",
)

CRITICAL_STARTUP_KEYWORDS = (
    "securityhealth", "windowsdefender", "realtek", "rtk", "igfx", "nvbackend", "amd", "synaptics", "touchpad",
)


def _hive_for_scope(scope: str) -> int:
    if scope.upper() == "HKLM":
        return winreg.HKEY_LOCAL_MACHINE
    return winreg.HKEY_CURRENT_USER


def _extract_exe_from_command(cmd: str) -> str:
    s = (cmd or "").strip()
    if not s:
        return ""
    if s.startswith('"'):
        end = s.find('"', 1)
        if end > 1:
            return os.path.basename(s[1:end])
    first = s.split()[0]
    return os.path.basename(first.strip('"'))


def _classify_startup_impact(name: str, command: str) -> Tuple[str, bool]:
    blob = f"{name} {command}".lower()
    is_critical = any(k in blob for k in CRITICAL_STARTUP_KEYWORDS)
    if is_critical:
        return "Baixo", True
    if any(k in blob for k in HEAVY_STARTUP_KEYWORDS):
        return "Alto", False
    if "update" in blob or "helper" in blob or "tray" in blob:
        return "Médio", False
    return "Médio", False


def _read_reg_run_entries(hive: int, subkey: str, scope: str, enabled: bool) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    access = winreg.KEY_READ
    if hive == winreg.HKEY_LOCAL_MACHINE:
        access |= getattr(winreg, "KEY_WOW64_64KEY", 0)
    try:
        with winreg.OpenKey(hive, subkey, 0, access) as key:
            idx = 0
            while True:
                try:
                    val_name, val_data, val_type = winreg.EnumValue(key, idx)
                    idx += 1
                    cmd_str = str(val_data)
                    impact, is_critical = _classify_startup_impact(val_name, cmd_str)
                    entries.append(
                        {
                            "name": val_name,
                            "command": cmd_str,
                            "exe_name": _extract_exe_from_command(cmd_str),
                            "scope": scope,
                            "scope_label": "Usuário (HKCU)" if scope == "HKCU" else "Sistema (HKLM)",
                            "enabled": enabled,
                            "impact": impact,
                            "is_critical": is_critical,
                            "reg_type": val_type,
                        }
                    )
                except OSError:
                    break
    except FileNotFoundError:
        pass
    except OSError:
        pass
    return entries


def list_startup_items() -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []
    seen: set[Tuple[str, str]] = set()

    for scope, hive in (("HKCU", winreg.HKEY_CURRENT_USER), ("HKLM", winreg.HKEY_LOCAL_MACHINE)):
        for enabled, subkey in ((True, RUN_KEY_PATH), (False, DISABLED_KEY_PATH)):
            for entry in _read_reg_run_entries(hive, subkey, scope, enabled):
                key_id = (scope, entry["name"].lower())
                if key_id not in seen:
                    seen.add(key_id)
                    items.append(entry)

    # Sort: enabled first, High impact first, then alphabetical
    impact_rank = {"Alto": 0, "Médio": 1, "Baixo": 2}
    items.sort(key=lambda x: (0 if x["enabled"] else 1, impact_rank.get(x["impact"], 1), x["name"].lower()))

    enabled_cnt = sum(1 for i in items if i["enabled"])
    disabled_cnt = sum(1 for i in items if not i["enabled"])
    high_enabled = sum(1 for i in items if i["enabled"] and i["impact"] == "Alto")

    return {
        "items": items,
        "total_count": len(items),
        "enabled_count": enabled_cnt,
        "disabled_count": disabled_cnt,
        "high_impact_enabled": high_enabled,
    }


def toggle_startup_item(name: str, scope: str, enable: bool) -> Dict[str, Any]:
    scope_u = scope.upper()
    if scope_u not in ("HKCU", "HKLM"):
        raise ValueError("Escopo inválido. Use HKCU ou HKLM.")

    hive = _hive_for_scope(scope_u)
    src_subkey = DISABLED_KEY_PATH if enable else RUN_KEY_PATH
    dst_subkey = RUN_KEY_PATH if enable else DISABLED_KEY_PATH

    wow_flag = getattr(winreg, "KEY_WOW64_64KEY", 0) if hive == winreg.HKEY_LOCAL_MACHINE else 0

    try:
        with winreg.OpenKey(hive, src_subkey, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE | wow_flag) as src_key:
            val_data, val_type = winreg.QueryValueEx(src_key, name)
            with winreg.CreateKeyEx(hive, dst_subkey, 0, winreg.KEY_SET_VALUE | wow_flag) as dst_key:
                winreg.SetValueEx(dst_key, name, 0, val_type, val_data)
            winreg.DeleteValue(src_key, name)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Item de inicialização '{name}' não encontrado em {scope_u}.") from exc
    except PermissionError as exc:
        raise PermissionError(
            f"Sem permissão para alterar '{name}' em {scope_u}. Execute o AeroDisk Radar como Administrador."
        ) from exc

    return {
        "ok": True,
        "name": name,
        "scope": scope_u,
        "enabled": enable,
        "message": f"'{name}' {'ativado' if enable else 'desativado'} na inicialização do Windows ({scope_u}).",
        "startup": list_startup_items(),
    }


# =============================================================================
# 3. SAFE ORPHAN DEV CACHES CLEANER (pip / npm / dead Docker images)
# =============================================================================


def _dir_size_fast(path: Path) -> int:
    if not path.exists() or not path.is_dir():
        return 0
    total = 0
    stack = [str(path)]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                        elif entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def _run_hidden_cmd(cmd: List[str], timeout: int = 30) -> Tuple[int, str, str]:
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=creationflags,
            encoding="utf-8",
            errors="ignore",
        )
        return res.returncode, res.stdout.strip(), res.stderr.strip()
    except Exception as exc:
        return -1, "", str(exc)


def _parse_docker_reclaimed_bytes(output: str) -> int:
    m = re.search(r"Total reclaimed space:\s*([0-9.]+)\s*([kKmMgGtT]?B)", output or "")
    if not m:
        return 0
    val = float(m.group(1))
    unit = m.group(2).upper()
    mult = {
        "B": 1,
        "KB": 1024,
        "MB": 1024 ** 2,
        "GB": 1024 ** 3,
        "TB": 1024 ** 4,
    }.get(unit, 1)
    return int(val * mult)


def clean_orphan_dev_caches() -> Dict[str, Any]:
    """
    Safely purges dead/orphan developer caches without affecting ANY active project,
    virtual environment, installed package, or active Docker container:
    1. pip cache purge (%LOCALAPPDATA%\\pip\\cache)
    2. npm cache clean --force (%LOCALAPPDATA%\\npm-cache / %APPDATA%\\npm-cache)
    3. docker image prune -f (dangling/dead images ONLY; skips cleanly if Docker daemon is off)
    """
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    roaming_app = Path(os.environ.get("APPDATA", ""))

    breakdown: List[Dict[str, Any]] = []
    total_freed = 0

    # 1. pip cache purge
    pip_cache_dir = local_app / "pip" / "cache"
    pip_before = _dir_size_fast(pip_cache_dir)
    pip_status = "Ignorado (vazio)"
    if pip_before > 0:
        pip_exe = shutil.which("pip") or shutil.which("pip3")
        if pip_exe:
            _run_hidden_cmd([pip_exe, "cache", "purge"], timeout=30)
        else:
            py_exe = shutil.which("py") or shutil.which("python")
            if py_exe:
                _run_hidden_cmd([py_exe, "-m", "pip", "cache", "purge"], timeout=30)
            else:
                shutil.rmtree(pip_cache_dir, ignore_errors=True)
        pip_after = _dir_size_fast(pip_cache_dir)
        pip_freed = max(0, pip_before - pip_after)
        total_freed += pip_freed
        pip_status = "Limpo com segurança"
    else:
        pip_freed = 0
    breakdown.append(
        {
            "category": f"Cache Órfão Python (pip cache purge • {pip_status})",
            "bytes_freed": pip_freed,
            "mb_freed": round(pip_freed / (1024 * 1024), 2),
            "files_removed": 1 if pip_freed > 0 else 0,
        }
    )

    # 2. npm cache clean --force
    npm_dirs = [local_app / "npm-cache", roaming_app / "npm-cache"]
    npm_before = sum(_dir_size_fast(d) for d in npm_dirs)
    npm_status = "Ignorado (vazio)"
    if npm_before > 0:
        npm_exe = shutil.which("npm") or shutil.which("npm.cmd")
        if npm_exe:
            _run_hidden_cmd([npm_exe, "cache", "clean", "--force"], timeout=30)
        else:
            for d in npm_dirs:
                cacache = d / "_cacache"
                if cacache.exists():
                    shutil.rmtree(cacache, ignore_errors=True)
        npm_after = sum(_dir_size_fast(d) for d in npm_dirs)
        npm_freed = max(0, npm_before - npm_after)
        total_freed += npm_freed
        npm_status = "Limpo com segurança"
    else:
        npm_freed = 0
    breakdown.append(
        {
            "category": f"Cache Órfão Node (npm cache • {npm_status})",
            "bytes_freed": npm_freed,
            "mb_freed": round(npm_freed / (1024 * 1024), 2),
            "files_removed": 1 if npm_freed > 0 else 0,
        }
    )

    # 3. docker image prune -f (ONLY dangling dead images — never touches running/stopped containers)
    docker_freed = 0
    docker_status = "Docker offline/não instalado"
    docker_exe = shutil.which("docker")
    if docker_exe:
        chk_code, _, _ = _run_hidden_cmd([docker_exe, "info", "--format", "{{.ServerVersion}}"], timeout=3)
        if chk_code == 0:
            p_code, p_out, _ = _run_hidden_cmd([docker_exe, "image", "prune", "-f"], timeout=35)
            if p_code == 0:
                docker_freed = _parse_docker_reclaimed_bytes(p_out)
                total_freed += docker_freed
                docker_status = "Imagens órfãs removidas (containers ativos preservados)"
            else:
                docker_status = "Docker ocupado"
    breakdown.append(
        {
            "category": f"Docker Imagens Mortas (docker image prune -f • {docker_status})",
            "bytes_freed": docker_freed,
            "mb_freed": round(docker_freed / (1024 * 1024), 2),
            "files_removed": 1 if docker_freed > 0 else 0,
        }
    )

    return {
        "total_bytes_freed": total_freed,
        "total_gb_freed": round(total_freed / (1024 ** 3), 3),
        "total_mb_freed": round(total_freed / (1024 ** 2), 2),
        "breakdown": breakdown,
    }


def inspect_orphan_dev_caches_dry_run() -> Dict[str, Any]:
    """Non-destructive size preview of pip / npm / Docker orphan caches for Dry-Run mode."""
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    roaming_app = Path(os.environ.get("APPDATA", ""))

    pip_bytes = _dir_size_fast(local_app / "pip" / "cache")
    npm_bytes = sum(_dir_size_fast(d) for d in (local_app / "npm-cache", roaming_app / "npm-cache"))
    total_bytes = pip_bytes + npm_bytes

    breakdown = [
        {
            "category": "Cache Órfão Python (pip cache purge • Simulação)",
            "bytes_freed": pip_bytes,
            "mb_freed": round(pip_bytes / (1024 * 1024), 2),
            "files_removed": 1 if pip_bytes > 0 else 0,
        },
        {
            "category": "Cache Órfão Node (npm cache • Simulação)",
            "bytes_freed": npm_bytes,
            "mb_freed": round(npm_bytes / (1024 * 1024), 2),
            "files_removed": 1 if npm_bytes > 0 else 0,
        },
        {
            "category": "Docker Imagens Mortas (docker image prune -f • Simulação)",
            "bytes_freed": 0,
            "mb_freed": 0.0,
            "files_removed": 0,
        },
    ]
    return {
        "total_bytes_freed": total_bytes,
        "total_gb_freed": round(total_bytes / (1024 ** 3), 3),
        "total_mb_freed": round(total_bytes / (1024 ** 2), 2),
        "breakdown": breakdown,
    }
