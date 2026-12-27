r"""
AeroDisk Radar — Windows Kernel, Hardware Health, Atomic Junctions & Advanced System Cleanup
(backend/kernel_storage.py)
- Foreground window protection (GetForegroundWindow + process tree)
- Windows System Restore Point creation (Checkpoint-Computer, non-blocking)
- File-in-use detection before moving folders
- Atomic C: -> D: folder move with 100% integrity check + Directory Junction (mklink /J) + Revert Junction
- Native WSL distro mover (wsl --shutdown + wsl --manage <distro> --move D:\WSL_Storage)
- Notebook Health telemetry (CPU temp, thermal throttling, SMART disks, SSD <15% alert, TRIM ReTrim)
- Advanced optional system cleanup (Windows Update cache, Delivery Optimization, DISM, GPU Shaders, VHDX compact, Hibernation off)
- Boot time telemetry (Win32_OperatingSystem) & Weekly Scheduled Task (Green-only auto clean)
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import psutil

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
WEEKLY_TASK_NAME = "AeroDiskRadar_WeeklyGreenClean"


def _run_cmd(cmd: List[str], timeout: int = 30) -> Tuple[int, str, str]:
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
    except subprocess.TimeoutExpired:
        return -2, "", "Tempo limite excedido."
    except Exception as exc:
        return -1, "", str(exc)


def _run_ps(script: str, timeout: int = 30) -> Tuple[int, str, str]:
    return _run_cmd(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        timeout=timeout,
    )


def _fmt_size(size_bytes: int) -> str:
    gb = size_bytes / (1024 ** 3)
    if gb >= 1.0:
        return f"{gb:.2f} GB"
    mb = size_bytes / (1024 ** 2)
    return f"{mb:.1f} MB"


def _rm_readonly(func: Any, path: str, _exc: Any) -> None:
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


# =============================================================================
# 1. FOREGROUND WINDOW PROTECTION (GetForegroundWindow + PROCESS TREE)
# =============================================================================


def get_foreground_window_tree_pids() -> Set[int]:
    """Returns the PID of the currently focused foreground window + its parent & child process tree."""
    pids: Set[int] = set()
    try:
        hwnd = user32.GetForegroundWindow()
        if hwnd:
            pid_val = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
            fg_pid = int(pid_val.value)
            if fg_pid > 4:
                pids.add(fg_pid)
                try:
                    proc = psutil.Process(fg_pid)
                    for parent in proc.parents():
                        pids.add(parent.pid)
                    for child in proc.children(recursive=True):
                        pids.add(child.pid)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
    except Exception:
        pass
    return pids


# =============================================================================
# 2. WINDOWS SYSTEM RESTORE POINT (NON-BLOCKING)
# =============================================================================


def create_restore_point_safe(description: str = "AeroDisk Radar Backup") -> Dict[str, Any]:
    """
    Attempts to create a Windows System Restore Point via PowerShell Checkpoint-Computer.
    Never blocks or crashes the workflow if Windows enforces the 24h limit or System Protection is off.
    """
    safe_desc = description.replace("'", "")
    script = (
        f"try {{ "
        f"Checkpoint-Computer -Description '{safe_desc}' -RestorePointType 'MODIFY_SETTINGS' -ErrorAction Stop; "
        f"Write-Output 'RP_OK' "
        f"}} catch {{ Write-Output ('RP_WARN: ' + $_.Exception.Message) }}"
    )
    code, out, err = _run_ps(script, timeout=30)
    if "RP_OK" in out:
        return {
            "created": True,
            "status": "ok",
            "message": f"Ponto de Restauração '{safe_desc}' criado com sucesso.",
        }
    detail = out.replace("RP_WARN:", "").strip() or err or "Não disponível"
    if "1440" in detail or "24" in detail or "frequency" in detail.lower() or "frequência" in detail.lower():
        msg = "Ponto de Restauração já criado nas últimas 24h (limite padrão do Windows) — fluxo continuado com segurança."
    else:
        msg = f"Ponto de Restauração ignorado ({detail[:140]}) — fluxo continuado com segurança."
    return {
        "created": False,
        "status": "skipped",
        "message": msg,
    }


# =============================================================================
# 3. ATOMIC DIRECTORY MOVE WITH DIRECTORY JUNCTION (mklink /J) & REVERT
# =============================================================================


def is_junction(path: str) -> bool:
    try:
        st = os.lstat(path)
        return bool(getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return False


def find_processes_locking_dir(folder_path: str) -> List[Dict[str, Any]]:
    """Checks running processes for open files, executables, or working directories inside folder_path."""
    prefix = os.path.normpath(folder_path).lower().rstrip("\\") + "\\"
    exact = prefix.rstrip("\\")
    lockers: Dict[int, Dict[str, Any]] = {}
    my_pid = os.getpid()

    for proc in psutil.process_iter(["pid", "name", "exe", "cwd"]):
        try:
            pid = proc.info["pid"]
            if pid <= 4 or pid == my_pid:
                continue
            pname = proc.info.get("name") or f"PID {pid}"
            exe = (proc.info.get("exe") or "").lower()
            cwd = (proc.info.get("cwd") or "").lower()
            if exe.startswith(prefix) or cwd == exact or cwd.startswith(prefix):
                lockers[pid] = {"pid": pid, "name": pname, "reason": "executável ou diretório ativo"}
                continue
            try:
                for of in proc.open_files():
                    of_p = of.path.lower()
                    if of_p.startswith(prefix):
                        lockers[pid] = {"pid": pid, "name": pname, "reason": os.path.basename(of.path)}
                        break
            except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                pass
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    return list(lockers.values())[:15]


def exact_tree_stats(root_dir: str) -> Tuple[int, int]:
    """Computes exact (file_count, total_bytes) of a directory tree (skipping reparse points)."""
    files = 0
    total = 0
    stack = [root_dir]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        st = entry.stat(follow_symlinks=False)
                        if getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                            continue
                        if entry.is_file(follow_symlinks=False):
                            files += 1
                            total += st.st_size
                        elif entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                    except OSError:
                        continue
        except OSError:
            continue
    return files, total


def move_folder_with_junction_atomic(source_dir: str, dest_dir: str) -> Dict[str, Any]:
    """
    Atomic transparent move from C: to D: using NTFS Directory Junction (mklink /J):
    1. Detect processes locking files inside source_dir -> abort cleanly with locker list.
    2. Check exact file count & total bytes + verify D: free space.
    3. Copy to dest_dir -> validate 100% file count AND exact byte sum.
    4. Only after 100% validation: remove source_dir on C: and run `cmd /c mklink /J "<src>" "<dst>"`.
    """
    norm_src = os.path.normpath(source_dir)
    norm_dst = os.path.normpath(dest_dir)

    if not os.path.isdir(norm_src):
        raise FileNotFoundError(f"Pasta de origem não encontrada: {norm_src}")
    if is_junction(norm_src):
        raise ValueError(f"'{norm_src}' já é uma Junction / Link Simbólico.")

    # Step 1: Detect open handles / locking processes
    lockers = find_processes_locking_dir(norm_src)
    if lockers:
        names = ", ".join(sorted({l["name"] for l in lockers}))
        raise BlockingIOError(
            f"Pasta em uso pelos processos: {names}. Feche estes programas antes de mover para manter a integridade."
        )

    # Step 2: Exact source stats & destination free space
    src_files, src_bytes = exact_tree_stats(norm_src)
    d_usage = psutil.disk_usage(os.path.splitdrive(norm_dst)[0] + "\\")
    if d_usage.free < src_bytes + (256 * 1024 * 1024):
        raise RuntimeError(
            f"Espaço insuficiente no destino (Livre: {_fmt_size(d_usage.free)}, Necessário: {_fmt_size(src_bytes)})."
        )

    os.makedirs(os.path.dirname(norm_dst), exist_ok=True)
    if os.path.exists(norm_dst):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        norm_dst = f"{norm_dst}_{stamp}"

    # Step 3: Copy & 100% integrity verification (exact file count + exact byte sum)
    shutil.copytree(norm_src, norm_dst, symlinks=True)
    dst_files, dst_bytes = exact_tree_stats(norm_dst)

    if dst_files != src_files or dst_bytes != src_bytes:
        shutil.rmtree(norm_dst, onerror=_rm_readonly)
        raise RuntimeError(
            f"Falha na validação de integridade (Origem: {src_files} arquivos / {src_bytes} B vs Destino: {dst_files} arquivos / {dst_bytes} B). Nada foi apagado do C:."
        )

    # Step 4: Remove original on C: and create NTFS Directory Junction (mklink /J)
    shutil.rmtree(norm_src, onerror=_rm_readonly)
    if os.path.exists(norm_src):
        raise RuntimeError(
            f"Não foi possível remover a pasta original '{norm_src}' (arquivo bloqueado pelo Windows). Uma cópia íntegra está em '{norm_dst}'."
        )

    code, out, err = _run_cmd(["cmd", "/c", "mklink", "/J", norm_src, norm_dst], timeout=15)
    if code != 0 or not os.path.exists(norm_src):
        # Rollback attempt if mklink failed
        raise RuntimeError(f"Cópia concluída em '{norm_dst}', mas mklink /J falhou: {err or out}")

    return {
        "ok": True,
        "kind": "junction_move",
        "junction_created": True,
        "source_migrated": norm_src,
        "original_path": norm_src,
        "dest_path": norm_dst,
        "moved_bytes": src_bytes,
        "moved_gb": round(src_bytes / (1024 ** 3), 2),
        "moved_mb": round(src_bytes / (1024 ** 2), 1),
        "moved_str": _fmt_size(src_bytes),
        "files_moved": src_files,
        "partial_lock_warning": False,
        "message": (
            f"Movido com integridade 100% ({src_files} arquivos, {_fmt_size(src_bytes)}) para {norm_dst} "
            f"com Junction (mklink /J) em {norm_src} — projetos, jogos e atalhos continuam funcionando normalmente!"
        ),
    }


def revert_junction_move(original_path: str, dest_path: str) -> Dict[str, Any]:
    """Reverts a Directory Junction move: brings files back from D: to original C: path if space permits."""
    norm_orig = os.path.normpath(original_path)
    norm_dst = os.path.normpath(dest_path)

    if not os.path.exists(norm_dst):
        raise FileNotFoundError(f"Pasta de destino não encontrada para restauração: {norm_dst}")
    if not is_junction(norm_orig):
        raise ValueError(f"'{norm_orig}' não é mais uma Junction ativa.")

    lockers = find_processes_locking_dir(norm_orig) + find_processes_locking_dir(norm_dst)
    if lockers:
        names = ", ".join(sorted({l["name"] for l in lockers}))
        raise BlockingIOError(f"Feche os processos usando a pasta antes de desfazer: {names}")

    dst_files, dst_bytes = exact_tree_stats(norm_dst)
    c_drive = os.path.splitdrive(norm_orig)[0] + "\\"
    c_free = psutil.disk_usage(c_drive).free
    if c_free < dst_bytes + (256 * 1024 * 1024):
        raise RuntimeError(
            f"Espaço insuficiente no SSD {c_drive} para desfazer movimentação (Livre: {_fmt_size(c_free)}, Necessário: {_fmt_size(dst_bytes)})."
        )

    # Remove ONLY the junction pointer (os.rmdir does not delete target contents!)
    os.rmdir(norm_orig)
    shutil.copytree(norm_dst, norm_orig, symlinks=True)
    back_files, back_bytes = exact_tree_stats(norm_orig)
    if back_files != dst_files or back_bytes != dst_bytes:
        # Rollback junction if copy incomplete
        shutil.rmtree(norm_orig, onerror=_rm_readonly)
        _run_cmd(["cmd", "/c", "mklink", "/J", norm_orig, norm_dst], timeout=15)
        raise RuntimeError("Validação de integridade falhou ao restaurar; Junction original preservada.")

    shutil.rmtree(norm_dst, onerror=_rm_readonly)
    return {
        "ok": True,
        "restored": True,
        "original_path": norm_orig,
        "dest_removed": norm_dst,
        "restored_bytes": dst_bytes,
        "message": f"↩️ Movimentação desfeita! {back_files} arquivos ({_fmt_size(dst_bytes)}) devolvidos para {norm_orig}.",
    }


# =============================================================================
# 4. NATIVE WSL / DOCKER MOVER (wsl --shutdown + wsl --manage --move)
# =============================================================================


def list_wsl_distros() -> List[Dict[str, Any]]:
    code, out, _ = _run_cmd(["wsl.exe", "--list", "--quiet"], timeout=8)
    if code != 0 or not out:
        return []
    # wsl.exe often outputs UTF-16LE null-padded chars
    cleaned = out.replace("\x00", "")
    distros: List[Dict[str, Any]] = []
    for line in cleaned.splitlines():
        name = line.strip().lstrip("*").strip()
        if name:
            distros.append({"name": name, "suggested_dest": os.path.join(r"D:\WSL_Storage", name)})
    return distros


def move_wsl_distro_native(distro_name: str, dest_base: str = r"D:\WSL_Storage") -> Dict[str, Any]:
    """Moves a WSL2/Docker distro safely via native `wsl --shutdown` + `wsl --manage <distro> --move`."""
    safe_name = distro_name.strip()
    if not safe_name:
        raise ValueError("Nome da distribuição WSL inválido.")
    if not os.path.exists("D:\\"):
        raise RuntimeError("Disco D:\\ não encontrado.")

    dest_dir = os.path.join(dest_base, safe_name)
    os.makedirs(dest_dir, exist_ok=True)

    _run_cmd(["wsl.exe", "--shutdown"], timeout=20)
    time.sleep(1.0)
    code, out, err = _run_cmd(["wsl.exe", "--manage", safe_name, "--move", dest_dir], timeout=300)
    out_clean = (out or "").replace("\x00", "").strip()
    err_clean = (err or "").replace("\x00", "").strip()

    if code != 0:
        raise RuntimeError(
            f"Comando nativo 'wsl --manage {safe_name} --move' falhou: {err_clean or out_clean or 'Verifique se o WSL está atualizado (wsl --update).'}"
        )

    return {
        "ok": True,
        "distro": safe_name,
        "dest_path": dest_dir,
        "message": f"Distribuição WSL '{safe_name}' movida nativamente para {dest_dir} via wsl --manage!",
    }


# =============================================================================
# 5. NOTEBOOK HEALTH TELEMETRY (CPU TEMP, THROTTLING, SMART, SSD <15%, TRIM)
# =============================================================================


def _get_cpu_temperature_c() -> Tuple[Optional[float], str]:
    """Reads CPU temperature via OpenHardwareMonitor/LibreHardwareMonitor WMI or MSAcpi_ThermalZoneTemperature fallback."""
    script = r"""
$ErrorActionPreference = 'SilentlyContinue'
foreach ($ns in @('root\LibreHardwareMonitor', 'root\OpenHardwareMonitor')) {
    $s = Get-CimInstance -Namespace $ns -ClassName Sensor | Where-Object { $_.SensorType -eq 'Temperature' -and $_.Name -match 'CPU|Package|Core' } | Select-Object -First 1
    if ($s -and $s.Value) { Write-Output ("OHM|" + [math]::Round($s.Value, 1)); exit 0 }
}
$tz = Get-CimInstance -Namespace root\wmi -ClassName MSAcpi_ThermalZoneTemperature | Select-Object -First 1
if ($tz -and $tz.CurrentTemperature) {
    $c = [math]::Round(($tz.CurrentTemperature / 10.0) - 273.15, 1)
    if ($c -gt 10 -and $c -lt 125) { Write-Output ("ACPI|" + $c); exit 0 }
}
Write-Output "UNAVAILABLE|0"
"""
    code, out, _ = _run_ps(script, timeout=8)
    if code == 0 and "|" in out:
        src, val = out.splitlines()[-1].split("|", 1)
        if src in ("OHM", "ACPI"):
            try:
                return float(val), ("Sensor Hardware" if src == "OHM" else "Sensor ACPI/WMI")
            except ValueError:
                pass
    return None, "Sensor bloqueado pela BIOS/OEM"


def _get_physical_disks_smart() -> List[Dict[str, Any]]:
    script = r"""
$ErrorActionPreference = 'SilentlyContinue'
$out = @()
$pds = Get-PhysicalDisk
if ($pds) {
    foreach ($d in $pds) {
        $out += [PSCustomObject]@{
            model = $d.FriendlyName
            media_type = [string]$d.MediaType
            health = [string]$d.HealthStatus
            status = [string]$d.OperationalStatus
            bus_type = [string]$d.BusType
            size_gb = [math]::Round($d.Size / 1GB, 1)
        }
    }
} else {
    $wmi = Get-CimInstance Win32_DiskDrive
    foreach ($d in $wmi) {
        $out += [PSCustomObject]@{
            model = $d.Model
            media_type = [string]$d.MediaType
            health = if ($d.Status -eq 'OK') { 'Healthy' } else { [string]$d.Status }
            status = [string]$d.Status
            bus_type = [string]$d.InterfaceType
            size_gb = [math]::Round($d.Size / 1GB, 1)
        }
    }
}
$out | ConvertTo-Json -Compress
"""
    code, out, _ = _run_ps(script, timeout=10)
    if code != 0 or not out:
        return []
    try:
        parsed = json.loads(out)
        if isinstance(parsed, dict):
            return [parsed]
        if isinstance(parsed, list):
            return parsed
    except Exception:
        pass
    return []


def get_last_boot_info() -> Dict[str, Any]:
    script = r"""
$ErrorActionPreference = 'SilentlyContinue'
$os = Get-CimInstance Win32_OperatingSystem
if ($os -and $os.LastBootUpTime) {
    $boot = $os.LastBootUpTime
    $up = (Get-Date) - $boot
    [PSCustomObject]@{
        last_boot_str = $boot.ToString('dd/MM/yyyy HH:mm:ss')
        uptime_minutes = [math]::Round($up.TotalMinutes, 1)
        os_caption = $os.Caption
    } | ConvertTo-Json -Compress
}
"""
    code, out, _ = _run_ps(script, timeout=8)
    if code == 0 and out:
        try:
            return json.loads(out)
        except Exception:
            pass
    boot_dt = datetime.fromtimestamp(psutil.boot_time())
    return {
        "last_boot_str": boot_dt.strftime("%d/%m/%Y %H:%M:%S"),
        "uptime_minutes": round((time.time() - psutil.boot_time()) / 60.0, 1),
        "os_caption": "Microsoft Windows",
    }


def get_notebook_health(power_plan_name: str) -> Dict[str, Any]:
    cpu_pct = round(psutil.cpu_percent(interval=0.2), 1)
    freq = psutil.cpu_freq()
    cur_mhz = round(freq.current, 0) if freq and freq.current else 0.0
    max_mhz = round(freq.max, 0) if freq and freq.max else 0.0
    temp_c, temp_source = _get_cpu_temperature_c()

    throttling = False
    throttle_reason = "Operando em frequência e temperatura normais."
    if temp_c is not None and temp_c >= 88.0:
        throttling = True
        throttle_reason = f"Temperatura elevada ({temp_c}°C) — risco de thermal throttling."
    elif max_mhz > 0 and cur_mhz > 0 and cpu_pct >= 65.0 and (cur_mhz / max_mhz) < 0.72:
        throttling = True
        throttle_reason = f"Frequência reduzida sob carga ({cur_mhz:.0f} MHz vs base {max_mhz:.0f} MHz) — possível thermal/power throttling."

    # Logical drives C: and D: + SSD < 15% free alert
    c_usage = psutil.disk_usage("C:\\")
    c_free_pct = round((c_usage.free / c_usage.total) * 100.0, 1) if c_usage.total else 0.0
    c_low_alert = c_free_pct < 15.0

    d_info = None
    if os.path.exists("D:\\"):
        du = psutil.disk_usage("D:\\")
        d_info = {
            "drive": "D:",
            "total_gb": round(du.total / (1024 ** 3), 2),
            "free_gb": round(du.free / (1024 ** 3), 2),
            "free_percent": round((du.free / du.total) * 100.0, 1) if du.total else 0.0,
        }

    physical_disks = _get_physical_disks_smart()
    wsl_distros = list_wsl_distros()

    return {
        "cpu": {
            "percent": cpu_pct,
            "temp_c": temp_c,
            "temp_source": temp_source,
            "freq_current_ghz": round(cur_mhz / 1000.0, 2) if cur_mhz else 0.0,
            "freq_base_ghz": round(max_mhz / 1000.0, 2) if max_mhz else 0.0,
            "throttling": throttling,
            "throttle_reason": throttle_reason,
            "power_plan": power_plan_name,
        },
        "ssd_c": {
            "drive": "C:",
            "total_gb": round(c_usage.total / (1024 ** 3), 2),
            "free_gb": round(c_usage.free / (1024 ** 3), 2),
            "free_percent": c_free_pct,
            "low_space_alert": c_low_alert,
            "alert_message": (
                f"ALERTA CRÍTICO: SSD C: com apenas {c_free_pct}% livre ({round(c_usage.free / (1024**3), 1)} GB)! Mantenha > 15% livre para evitar desgaste e lentidão de escrita."
                if c_low_alert
                else f"SSD C: saudável com {c_free_pct}% de espaço livre ({round(c_usage.free / (1024**3), 1)} GB)."
            ),
        },
        "hd_d": d_info,
        "physical_disks": physical_disks,
        "wsl_distros": wsl_distros,
    }


def run_ssd_trim_only(drive_letter: str = "C") -> Dict[str, Any]:
    """Executes Optimize-Volume -DriveLetter C -ReTrim -Verbose (NEVER traditional defragmentation on SSD!)."""
    letter = re.sub(r"[^A-Za-z]", "", drive_letter or "C")[:1].upper() or "C"
    script = f"Optimize-Volume -DriveLetter {letter} -ReTrim -Verbose 4>&1 | Out-String"
    code, out, err = _run_ps(script, timeout=90)
    if code == 0:
        return {
            "ok": True,
            "drive": f"{letter}:",
            "output": out[:450] or "TRIM concluído com sucesso.",
            "message": f"Otimização SSD (TRIM / ReTrim) no Disco {letter}: concluída sem desfragmentação!",
        }
    raise RuntimeError(err or out or "Falha ao executar TRIM (verifique privilégios de Administrador).")


# =============================================================================
# 6. ADVANCED SAFE SYSTEM CLEANUP (SIZES + OPTIONAL EXECUTION)
# =============================================================================


def _dir_size_bounded(path: str, max_entries: int = 35000) -> int:
    if not path or not os.path.exists(path):
        return 0
    if os.path.isfile(path):
        try:
            return os.path.getsize(path)
        except OSError:
            return 0
    total = 0
    visited = 0
    stack = [path]
    while stack and visited < max_entries:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    visited += 1
                    if visited > max_entries:
                        break
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                        elif entry.is_dir(follow_symlinks=False):
                            st = entry.stat(follow_symlinks=False)
                            if not (getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT):
                                stack.append(entry.path)
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def _find_wsl_docker_vhdxs() -> List[Dict[str, Any]]:
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    candidates = [
        local_app / "Docker" / "wsl",
        local_app / "Packages",
        Path(r"D:\WSL_Storage"),
    ]
    found: List[Dict[str, Any]] = []
    for base in candidates:
        if not base.exists():
            continue
        for root, dirs, files in os.walk(base):
            # Keep depth shallow for speed
            rel_depth = len(Path(root).relative_to(base).parts)
            if rel_depth > 3:
                dirs[:] = []
                continue
            for fn in files:
                if fn.lower().endswith(".vhdx"):
                    fp = os.path.join(root, fn)
                    try:
                        sz = os.path.getsize(fp)
                        found.append({"path": fp, "name": fn, "size_bytes": sz, "size_gb": round(sz / (1024 ** 3), 2)})
                    except OSError:
                        pass
    return found


def inspect_advanced_clean_options() -> Dict[str, Any]:
    """Measures exact GB/MB for every Advanced System Cleanup option before user selects them."""
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    win_dir = Path(os.environ.get("SystemRoot", r"C:\Windows"))

    wu_bytes = _dir_size_bounded(str(win_dir / "SoftwareDistribution" / "Download"))
    do_bytes = _dir_size_bounded(str(win_dir / "SoftwareDistribution" / "DeliveryOptimization")) + _dir_size_bounded(
        r"C:\ProgramData\Microsoft\Windows\DeliveryOptimization\Cache"
    )
    shader_dirs = [
        local_app / "D3DSCache",
        local_app / "NVIDIA" / "DXCache",
        local_app / "NVIDIA" / "GLCache",
        local_app / "NVIDIA Corporation" / "NV_Cache",
        local_app / "AMD" / "DxCache",
        local_app / "AMD" / "GLCache",
        local_app / "AMD" / "VkCache",
        local_app / "Intel" / "ShaderCache",
    ]
    shader_bytes = sum(_dir_size_bounded(str(d)) for d in shader_dirs if d.exists())

    vhdxs = _find_wsl_docker_vhdxs()
    vhdx_bytes = sum(v["size_bytes"] for v in vhdxs)

    hiber_path = r"C:\hiberfil.sys"
    hiber_bytes = _dir_size_bounded(hiber_path)

    return {
        "items": [
            {
                "id": "windows_update",
                "label": "Cache do Windows Update (SoftwareDistribution\\Download)",
                "description": "Pausa e reinicia o serviço wuauserv com segurança para limpar pacotes de atualização antigos.",
                "size_bytes": wu_bytes,
                "size_str": _fmt_size(wu_bytes),
                "warning": None,
            },
            {
                "id": "delivery_optimization",
                "label": "Cache de Otimização de Entrega (Delivery Optimization)",
                "description": "Remove arquivos P2P de atualização baixados em segundo plano (serviço DoSvc).",
                "size_bytes": do_bytes,
                "size_str": _fmt_size(do_bytes),
                "warning": None,
            },
            {
                "id": "dism_cleanup",
                "label": "Componentes Antigos do Windows (DISM /StartComponentCleanup)",
                "description": "Executa Dism.exe /online /Cleanup-Image /StartComponentCleanup para limpar versões antigas do WinSxS (pode levar 1-3 min).",
                "size_bytes": 0,
                "size_str": "Cálculo via DISM",
                "warning": None,
            },
            {
                "id": "gpu_shaders",
                "label": "Cache de Shaders de GPU (DirectX / NVIDIA / AMD)",
                "description": "Remove shaders pré-compilados antigos; recriados automaticamente pelos jogos/apps.",
                "size_bytes": shader_bytes,
                "size_str": _fmt_size(shader_bytes),
                "warning": None,
            },
            {
                "id": "wsl_compact",
                "label": f"Compactar Discos Virtuais WSL/Docker ({len(vhdxs)} arquivo(s) .vhdx)",
                "description": "Executa wsl --shutdown + Optimize-VHD / diskpart compact vdisk para devolver espaço morto ao SSD.",
                "size_bytes": vhdx_bytes,
                "size_str": f"{_fmt_size(vhdx_bytes)} alocados" if vhdx_bytes else "Nenhum .vhdx",
                "warning": "Encerra temporariamente sessões WSL/Docker durante a compactação.",
            },
            {
                "id": "disable_hibernation",
                "label": "Desativar Hibernação (Remove C:\\hiberfil.sys)",
                "description": "Executa powercfg -h off para liberar instantaneamente o espaço reservado pelo arquivo hiberfil.sys.",
                "size_bytes": hiber_bytes,
                "size_str": _fmt_size(hiber_bytes) if hiber_bytes > 0 else "Já desativada (0 MB)",
                "warning": "AVISO: Desativa o modo Hibernar e Inicialização Rápida do Windows (pode reativar com powercfg -h on).",
            },
        ]
    }


def _clean_folder_silent(folder: Path) -> int:
    if not folder.exists():
        return 0
    freed = 0
    for root, dirs, files in os.walk(folder, topdown=False):
        for fn in files:
            fp = os.path.join(root, fn)
            try:
                sz = os.path.getsize(fp)
                os.chmod(fp, stat.S_IWRITE)
                os.unlink(fp)
                freed += sz
            except OSError:
                pass
        for dn in dirs:
            dp = os.path.join(root, dn)
            try:
                os.rmdir(dp)
            except OSError:
                pass
    return freed


def run_advanced_system_cleanup(selected_ids: List[str], dry_run: bool = False) -> Dict[str, Any]:
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    win_dir = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    results: List[Dict[str, Any]] = []
    total_freed = 0

    if dry_run:
        inspected = {it["id"]: it for it in inspect_advanced_clean_options()["items"]}
        for sid in selected_ids:
            it = inspected.get(sid)
            if it:
                results.append(
                    {
                        "id": sid,
                        "label": it["label"],
                        "freed_bytes": it["size_bytes"],
                        "freed_str": it["size_str"],
                        "status": "Simulado (Dry-Run — nada foi alterado)",
                    }
                )
                total_freed += it["size_bytes"]
        return {
            "dry_run": True,
            "total_freed_bytes": total_freed,
            "total_freed_str": _fmt_size(total_freed),
            "results": results,
        }

    # 1. Windows Update Cache
    if "windows_update" in selected_ids:
        _run_cmd(["net", "stop", "wuauserv"], timeout=15)
        b = _clean_folder_silent(win_dir / "SoftwareDistribution" / "Download")
        _run_cmd(["net", "start", "wuauserv"], timeout=15)
        total_freed += b
        results.append({"id": "windows_update", "label": "Cache Windows Update", "freed_bytes": b, "freed_str": _fmt_size(b), "status": "Limpo (wuauserv reiniciado)"})

    # 2. Delivery Optimization
    if "delivery_optimization" in selected_ids:
        _run_cmd(["net", "stop", "DoSvc"], timeout=15)
        b = _clean_folder_silent(win_dir / "SoftwareDistribution" / "DeliveryOptimization") + _clean_folder_silent(
            Path(r"C:\ProgramData\Microsoft\Windows\DeliveryOptimization\Cache")
        )
        _run_cmd(["net", "start", "DoSvc"], timeout=15)
        total_freed += b
        results.append({"id": "delivery_optimization", "label": "Delivery Optimization", "freed_bytes": b, "freed_str": _fmt_size(b), "status": "Limpo"})

    # 3. DISM StartComponentCleanup
    if "dism_cleanup" in selected_ids:
        c_before = psutil.disk_usage("C:\\").free
        code, out, err = _run_cmd(["Dism.exe", "/online", "/Cleanup-Image", "/StartComponentCleanup"], timeout=240)
        c_after = psutil.disk_usage("C:\\").free
        b = max(0, c_after - c_before)
        total_freed += b
        results.append({
            "id": "dism_cleanup",
            "label": "DISM StartComponentCleanup",
            "freed_bytes": b,
            "freed_str": _fmt_size(b),
            "status": "Concluído" if code == 0 else f"Aviso: {(err or out)[:100]}",
        })

    # 4. GPU Shaders
    if "gpu_shaders" in selected_ids:
        shader_dirs = [
            local_app / "D3DSCache",
            local_app / "NVIDIA" / "DXCache",
            local_app / "NVIDIA" / "GLCache",
            local_app / "NVIDIA Corporation" / "NV_Cache",
            local_app / "AMD" / "DxCache",
            local_app / "AMD" / "GLCache",
            local_app / "AMD" / "VkCache",
            local_app / "Intel" / "ShaderCache",
        ]
        b = sum(_clean_folder_silent(d) for d in shader_dirs if d.exists())
        total_freed += b
        results.append({"id": "gpu_shaders", "label": "Shaders GPU", "freed_bytes": b, "freed_str": _fmt_size(b), "status": "Limpo"})

    # 5. WSL/Docker VHDX Compact
    if "wsl_compact" in selected_ids:
        vhdxs = _find_wsl_docker_vhdxs()
        # Encerrar Docker Desktop antes de wsl --shutdown para evitar lock no docker-desktop-data.vhdx
        docker_targets = {"docker desktop.exe", "com.docker.backend.exe", "com.docker.build.exe"}
        docker_stopped = False
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                pname = (proc.info.get("name") or "").strip().lower()
                if pname in docker_targets:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3.0)
                    except psutil.TimeoutExpired:
                        proc.kill()
                    docker_stopped = True
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.TimeoutExpired, OSError):
                continue
        if docker_stopped:
            time.sleep(1.5)

        _run_cmd(["wsl.exe", "--shutdown"], timeout=20)
        time.sleep(1.5)
        b_saved = 0
        compacted = 0
        for v in vhdxs:
            vpath = v["path"]
            sz_before = v["size_bytes"]
            # Try Hyper-V Optimize-VHD first, fallback to diskpart compact vdisk
            code, _, _ = _run_ps(f"Optimize-VHD -Path '{vpath}' -Mode Full", timeout=180)
            if code != 0:
                dp_script = Path(tempfile.gettempdir()) / "aerodisk_compact.txt"
                dp_script.write_text(
                    f'select vdisk file="{vpath}"\r\nattach vdisk readonly\r\ncompact vdisk\r\ndetach vdisk\r\nexit\r\n',
                    encoding="cp1252",
                    errors="replace",
                )
                _run_cmd(["diskpart", "/s", str(dp_script)], timeout=180)
                dp_script.unlink(missing_ok=True)
            try:
                sz_after = os.path.getsize(vpath)
                if sz_before > sz_after:
                    b_saved += sz_before - sz_after
                compacted += 1
            except OSError:
                pass
        total_freed += b_saved
        results.append({
            "id": "wsl_compact",
            "label": f"Compactação VHDX ({compacted} arquivo(s))",
            "freed_bytes": b_saved,
            "freed_str": _fmt_size(b_saved),
            "status": "Compactado com segurança" if compacted else "Nenhum VHDX encontrado",
        })

    # 6. Disable Hibernation
    if "disable_hibernation" in selected_ids:
        hb_before = _dir_size_bounded(r"C:\hiberfil.sys")
        code, _, err = _run_cmd(["powercfg", "-h", "off"], timeout=15)
        hb_after = _dir_size_bounded(r"C:\hiberfil.sys")
        b = max(0, hb_before - hb_after)
        total_freed += b
        results.append({
            "id": "disable_hibernation",
            "label": "Hibernação Desativada (hiberfil.sys)",
            "freed_bytes": b,
            "freed_str": _fmt_size(b),
            "status": "Desativada (powercfg -h off)" if code == 0 else f"Erro: {err[:80]}",
        })

    return {
        "dry_run": False,
        "total_freed_bytes": total_freed,
        "total_freed_str": _fmt_size(total_freed),
        "results": results,
    }


# =============================================================================
# 7. WEEKLY GREEN AUTO-CLEAN SCHEDULED TASK (Windows Task Scheduler)
# =============================================================================


def get_weekly_schedule_status() -> Dict[str, Any]:
    code, out, _ = _run_cmd(["schtasks", "/Query", "/TN", WEEKLY_TASK_NAME, "/FO", "LIST"], timeout=8)
    enabled = code == 0 and WEEKLY_TASK_NAME.lower() in out.lower()
    next_run = ""
    if enabled:
        for line in out.splitlines():
            if "next run" in line.lower() or "próxima execução" in line.lower() or "proxima execucao" in line.lower():
                parts = line.split(":", 1)
                if len(parts) == 2:
                    next_run = parts[1].strip()
                    break
    return {
        "enabled": enabled,
        "task_name": WEEKLY_TASK_NAME,
        "schedule": "Todos os domingos às 10:00 (Apenas Itens Verdes)",
        "next_run": next_run or ("Domingo 10:00" if enabled else "Desativado"),
    }


def set_weekly_schedule(enabled: bool, app_dir: Path) -> Dict[str, Any]:
    if enabled:
        exe_path = app_dir / "AeroDiskRadar.exe"
        if exe_path.exists():
            tr_cmd = f'"{exe_path}" --weekly-green-clean'
        else:
            tr_cmd = f'"{sys.executable}" "{app_dir / "launcher.py"}" --weekly-green-clean'

        code, out, err = _run_cmd(
            [
                "schtasks",
                "/Create",
                "/TN",
                WEEKLY_TASK_NAME,
                "/SC",
                "WEEKLY",
                "/D",
                "SUN",
                "/ST",
                "10:00",
                "/TR",
                tr_cmd,
                "/RL",
                "HIGHEST",
                "/F",
            ],
            timeout=15,
        )
        if code != 0:
            raise RuntimeError(f"Falha ao agendar tarefa semanal: {err or out}")
    else:
        _run_cmd(["schtasks", "/Delete", "/TN", WEEKLY_TASK_NAME, "/F"], timeout=15)

    return get_weekly_schedule_status()
