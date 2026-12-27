r"""
AeroDisk Radar — Lightweight Security, Safe Downloads Inspector & Gaming/AI Boost
(backend/security_gaming.py)
1. Windows Defender Scanner (MpCmdRun.exe with Start-MpScan fallback, non-blocking async jobs)
2. Recent Downloads Inspector (last 15 installable/archive files, scan + safe Recycle Bin move only)
3. High-Usage / Suspicious Process Alert (excludes AI/Dev/Windows Core shield, manual confirmation kill)
4. DirectX Shader Cache inspection & safe cleanup (never touches saves or D:\jogos ps4)
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import os
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import psutil

try:
    from send2trash import send2trash
except ImportError:  # pragma: no cover
    send2trash = None  # type: ignore

DOWNLOAD_INSPECT_EXTENSIONS: Set[str] = {
    ".exe",
    ".msi",
    ".bat",
    ".cmd",
    ".ps1",
    ".vbs",
    ".zip",
    ".rar",
    ".7z",
}

GAMER_PROTECTED_FILENAME_KEYWORDS: Tuple[str, ...] = (
    "gta5",
    "gtav",
    "gta v",
    "grand theft auto",
    "rockstar",
    "scripthook",
    "script hook",
    "menyoo",
    "plutonium",
    "black ops",
    "t6mp",
    "t6zm",
    "farcry3",
    "far cry 3",
    "most wanted",
    "nfsmw",
    "pcsx2",
    "god of war",
    "memcard",
    "sstates",
)

SUSPICIOUS_PATH_FRAGMENTS: Tuple[str, ...] = (
    "\\appdata\\local\\temp\\",
    "\\windows\\temp\\",
    "\\users\\public\\",
    "\\downloads\\",
)

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400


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


def _get_downloads_dirs() -> List[Path]:
    user_profile = Path(os.environ.get("USERPROFILE", str(Path.home())))
    dirs: List[Path] = []
    primary = user_profile / "Downloads"
    if primary.exists() and primary.is_dir():
        dirs.append(primary)
    alt = Path("D:/Downloads")
    if alt.exists() and alt.is_dir() and alt.resolve() != primary.resolve():
        dirs.append(alt)
    return dirs


def _is_inside_downloads(target_path: str) -> bool:
    try:
        resolved = Path(target_path).resolve()
        for d in _get_downloads_dirs():
            d_res = d.resolve()
            if resolved == d_res or d_res in resolved.parents:
                return True
    except OSError:
        return False
    return False


# =============================================================================
# 1. WINDOWS DEFENDER SCANNER (MpCmdRun.exe + Start-MpScan FALLBACK)
# =============================================================================


def find_mpcmdrun_exe() -> Optional[str]:
    """Locates the newest Windows Defender MpCmdRun.exe binary on the system."""
    candidates: List[Path] = []

    program_data = Path(os.environ.get("ProgramData", r"C:\ProgramData"))
    platform_root = program_data / "Microsoft" / "Windows Defender" / "Platform"
    if platform_root.exists() and platform_root.is_dir():
        try:
            versions = sorted(
                [p for p in platform_root.iterdir() if p.is_dir()],
                key=lambda p: p.name,
                reverse=True,
            )
            for ver_dir in versions:
                exe = ver_dir / "MpCmdRun.exe"
                if exe.exists():
                    candidates.append(exe)
                    break
        except OSError:
            pass

    prog_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    classic = prog_files / "Windows Defender" / "MpCmdRun.exe"
    if classic.exists():
        candidates.append(classic)

    return str(candidates[0]) if candidates else None


class DefenderScanJob:
    def __init__(self, scan_id: str, mode: str, target_label: str, target_path: Optional[str] = None) -> None:
        self.scan_id = scan_id
        self.mode = mode  # "quick" | "downloads" | "file"
        self.target_label = target_label
        self.target_path = target_path
        self.status: str = "running"  # "running" | "done" | "error"
        self.verdict: str = "running"  # "running" | "clean" | "threat" | "error"
        self.engine: str = "Windows Defender"
        self.message: str = f"Executando verificação ({target_label})..."
        self.details: str = ""
        self.started_at: float = time.time()
        self.finished_at: Optional[float] = None
        self._lock = threading.RLock()

    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            elapsed = round((self.finished_at or time.time()) - self.started_at, 1)
            return {
                "scan_id": self.scan_id,
                "mode": self.mode,
                "target_label": self.target_label,
                "target_path": self.target_path,
                "status": self.status,
                "verdict": self.verdict,
                "engine": self.engine,
                "message": self.message,
                "details": self.details,
                "elapsed_seconds": elapsed,
            }


class DefenderScanManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: Dict[str, DefenderScanJob] = {}
        self._latest_job_id: Optional[str] = None

    def get_job(self, scan_id: str) -> Optional[DefenderScanJob]:
        with self._lock:
            return self._jobs.get(scan_id)

    def get_latest_job(self) -> Optional[DefenderScanJob]:
        with self._lock:
            if not self._latest_job_id:
                return None
            return self._jobs.get(self._latest_job_id)

    def start_scan(self, mode: str, target_path: Optional[str] = None) -> DefenderScanJob:
        mode_l = (mode or "quick").strip().lower()
        if mode_l == "downloads":
            dl_dirs = _get_downloads_dirs()
            if not dl_dirs:
                raise FileNotFoundError("Pasta Downloads não encontrada.")
            target_path = str(dl_dirs[0])
            label = f"Pasta Downloads ({target_path})"
        elif mode_l == "file":
            if not target_path or not os.path.exists(target_path):
                raise FileNotFoundError("Arquivo alvo não encontrado para escaneamento.")
            target_path = os.path.normpath(target_path)
            label = os.path.basename(target_path) or target_path
        else:
            mode_l = "quick"
            target_path = None
            label = "Scan Rápido do Sistema"

        scan_id = uuid.uuid4().hex[:12]
        job = DefenderScanJob(scan_id=scan_id, mode=mode_l, target_label=label, target_path=target_path)
        with self._lock:
            self._jobs[scan_id] = job
            self._latest_job_id = scan_id

        t = threading.Thread(target=self._run_job, args=(job,), daemon=True, name=f"DefenderScan-{scan_id}")
        t.start()
        return job

    def _run_job(self, job: DefenderScanJob) -> None:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        mp_exe = find_mpcmdrun_exe()
        timeout_sec = 600 if job.mode == "quick" else 240

        try:
            if mp_exe:
                with job._lock:
                    job.engine = "Windows Defender (MpCmdRun.exe)"
                if job.mode == "quick":
                    cmd = [mp_exe, "-Scan", "-ScanType", "1"]
                else:
                    cmd = [mp_exe, "-Scan", "-ScanType", "3", "-File", str(job.target_path)]
            else:
                with job._lock:
                    job.engine = "Windows Defender (Start-MpScan)"
                if job.mode == "quick":
                    ps_cmd = "Start-MpScan -ScanType QuickScan"
                else:
                    escaped = str(job.target_path).replace("'", "''")
                    ps_cmd = f"Start-MpScan -ScanType CustomScan -ScanPath '{escaped}'"
                cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd]

            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                creationflags=creationflags,
                encoding="utf-8",
                errors="ignore",
            )
            combined = "\n".join(x for x in (res.stdout.strip(), res.stderr.strip()) if x).strip()
            low = combined.lower()

            # MpCmdRun exit codes: 0 = no threats, 2 = threats found
            threat_markers = ("found threat", "threats found", "ameaça", "detected", "list of found threats")
            no_threat_markers = ("found no threats", "nenhuma ameaça", "0 threats")

            if res.returncode == 2 or (any(m in low for m in threat_markers) and not any(n in low for n in no_threat_markers)):
                verdict = "threat"
                status = "done"
                msg = f"⚠️ Ameaça encontrada em {job.target_label}! Abra a Segurança do Windows para revisar ou colocar em quarentena."
            elif res.returncode == 0:
                verdict = "clean"
                status = "done"
                msg = f"✅ Limpo — Nenhuma ameaça encontrada em {job.target_label}."
            else:
                verdict = "error"
                status = "error"
                if "0x80508023" in low or "0x800106ba" in low or "service" in low or "disabled" in low:
                    msg = "Windows Defender parece estar desativado ou gerenciado por outro antivírus."
                else:
                    msg = f"Windows Defender retornou código {res.returncode}. Verifique se o serviço está ativo."

            excerpt = combined[:420] if combined else f"Código de retorno: {res.returncode}"
            with job._lock:
                job.status = status
                job.verdict = verdict
                job.message = msg
                job.details = excerpt
                job.finished_at = time.time()

        except subprocess.TimeoutExpired:
            with job._lock:
                job.status = "error"
                job.verdict = "error"
                job.message = f"Tempo limite excedido ao escanear {job.target_label}."
                job.details = "O Windows Defender demorou mais que o limite configurado."
                job.finished_at = time.time()
        except Exception as exc:
            with job._lock:
                job.status = "error"
                job.verdict = "error"
                job.message = f"Windows Defender indisponível: {exc}"
                job.details = str(exc)
                job.finished_at = time.time()


defender_manager = DefenderScanManager()


# =============================================================================
# 2. RECENT DOWNLOADS INSPECTOR (LAST 15 INSTALLERS / ARCHIVES + SAFE TRASH)
# =============================================================================


def list_recent_downloads(limit: int = 15) -> Dict[str, Any]:
    """
    Lists the latest installable/archive files in Downloads without touching anything.
    Any deletion must be explicitly triggered by the user and always goes to Recycle Bin.
    """
    dirs = _get_downloads_dirs()
    found: List[Dict[str, Any]] = []

    for d in dirs:
        try:
            with os.scandir(d) as it:
                for entry in it:
                    try:
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        ext = os.path.splitext(entry.name)[1].lower()
                        if ext not in DOWNLOAD_INSPECT_EXTENSIONS:
                            continue
                        low_name = entry.name.lower()
                        if any(kw in low_name for kw in GAMER_PROTECTED_FILENAME_KEYWORDS):
                            continue
                        st = entry.stat(follow_symlinks=False)
                        mtime = float(st.st_mtime)
                        found.append(
                            {
                                "name": entry.name,
                                "path": entry.path,
                                "ext": ext,
                                "size_bytes": int(st.st_size),
                                "size_str": _fmt_size(int(st.st_size)),
                                "modified_ts": mtime,
                                "modified_str": datetime.fromtimestamp(mtime).strftime("%d/%m/%Y %H:%M") if mtime > 0 else "--",
                                "is_script": ext in (".bat", ".cmd", ".ps1", ".vbs"),
                                "is_installer": ext in (".exe", ".msi"),
                            }
                        )
                    except OSError:
                        continue
        except OSError:
            continue

    found.sort(key=lambda x: x["modified_ts"], reverse=True)
    top_items = found[: max(1, min(limit, 50))]
    total_bytes = sum(i["size_bytes"] for i in top_items)

    return {
        "downloads_dirs": [str(d) for d in dirs],
        "count": len(top_items),
        "total_bytes": total_bytes,
        "total_str": _fmt_size(total_bytes),
        "items": top_items,
    }


def _send_to_recycle_bin_win32_fallback(file_path: str) -> bool:
    """Fallback native Win32 SHFileOperationW (FO_DELETE + FOF_ALLOWUNDO) — always Recycle Bin."""
    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", wintypes.WORD),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    FO_DELETE = 0x0003
    FOF_SILENT = 0x0004
    FOF_NOCONFIRMATION = 0x0010
    FOF_ALLOWUNDO = 0x0040
    FOF_NOERRORUI = 0x0400

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.SHFileOperationW.argtypes = [ctypes.POINTER(SHFILEOPSTRUCTW)]
    shell32.SHFileOperationW.restype = ctypes.c_int

    op = SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = FO_DELETE
    op.pFrom = file_path + "\0\0"
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    op.fAnyOperationsAborted = False
    res = shell32.SHFileOperationW(ctypes.byref(op))
    return res == 0 and not op.fAnyOperationsAborted


def move_download_to_trash(target_path: str) -> Dict[str, Any]:
    """
    Safely moves a single file inside Downloads to the Windows Recycle Bin.
    NEVER performs permanent deletion.
    """
    norm = os.path.normpath(target_path)
    if not _is_inside_downloads(norm):
        raise PermissionError("Apenas arquivos dentro da pasta Downloads podem ser movidos por este inspetor.")
    if not os.path.exists(norm) or not os.path.isfile(norm):
        raise FileNotFoundError(f"Arquivo não encontrado: {norm}")

    size_bytes = os.path.getsize(norm)
    name = os.path.basename(norm)

    if send2trash is not None:
        send2trash(norm)
    else:
        ok = _send_to_recycle_bin_win32_fallback(norm)
        if not ok:
            raise RuntimeError("Não foi possível enviar o arquivo para a Lixeira do Windows.")

    if os.path.exists(norm):
        raise RuntimeError("O arquivo está em uso por outro programa e não pôde ser movido para a Lixeira.")

    return {
        "ok": True,
        "name": name,
        "path": norm,
        "size_bytes": size_bytes,
        "size_str": _fmt_size(size_bytes),
        "method": "recycle_bin",
        "message": f"🗑️ '{name}' ({_fmt_size(size_bytes)}) movido com segurança para a Lixeira do Windows.",
    }


# =============================================================================
# 3. SUSPICIOUS / HIGH-USAGE PROCESS ALERT (OUTSIDE AI/DEV & CORE SHIELD)
# =============================================================================


def inspect_suspicious_high_usage_processes(
    protected_exes: Set[str],
    limit: int = 12,
) -> Dict[str, Any]:
    """
    Captures a 2-pass 0.35s CPU/RAM snapshot and highlights non-shielded, non-essential
    processes with high CPU (>= 12%), high RAM (>= 300 MB), or running from temp/downloads paths.
    """
    logical_cores = max(1, psutil.cpu_count(logical=True) or 1)
    my_pid = os.getpid()

    # Pass 1: prime CPU counters
    primed: List[psutil.Process] = []
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            pid = proc.info["pid"]
            pname_l = (proc.info.get("name") or "").lower()
            if pid <= 4 or pid == my_pid or not pname_l or pname_l in protected_exes:
                continue
            proc.cpu_percent(interval=None)
            primed.append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    time.sleep(0.35)

    flagged: List[Dict[str, Any]] = []
    for proc in primed:
        try:
            pid = proc.pid
            name = proc.name()
            pname_l = name.lower()
            if pname_l in protected_exes:
                continue

            raw_cpu = proc.cpu_percent(interval=None)
            cpu_pct = round(min(100.0, raw_cpu / logical_cores), 1)
            mem_info = proc.memory_info()
            ram_bytes = int(mem_info.rss) if mem_info else 0
            ram_mb = round(ram_bytes / (1024 ** 2), 1)

            try:
                exe_path = proc.exe() or ""
            except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                exe_path = "(Acesso restrito pelo sistema)"

            exe_low = exe_path.lower()
            is_suspicious_path = any(frag in exe_low for frag in SUSPICIOUS_PATH_FRAGMENTS)
            is_high_cpu = cpu_pct >= 12.0
            is_high_ram = ram_mb >= 300.0

            if not (is_suspicious_path or is_high_cpu or is_high_ram):
                continue

            reasons: List[str] = []
            if is_suspicious_path:
                reasons.append("Executando em pasta temporária/Downloads")
            if is_high_cpu:
                reasons.append(f"Alto uso de CPU ({cpu_pct}%)")
            if is_high_ram:
                reasons.append(f"Alto consumo de RAM ({_fmt_size(ram_bytes)})")

            severity = "high" if (is_suspicious_path or cpu_pct >= 30.0 or ram_mb >= 900.0) else "medium"
            score = (1000.0 if is_suspicious_path else 0.0) + (cpu_pct * 12.0) + (ram_mb * 0.4)

            flagged.append(
                {
                    "pid": pid,
                    "name": name,
                    "exe_path": exe_path,
                    "cpu_percent": cpu_pct,
                    "ram_bytes": ram_bytes,
                    "ram_mb": ram_mb,
                    "ram_str": _fmt_size(ram_bytes),
                    "is_suspicious_path": is_suspicious_path,
                    "severity": severity,
                    "reason": " • ".join(reasons),
                    "_score": score,
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    flagged.sort(key=lambda x: x["_score"], reverse=True)
    for item in flagged:
        item.pop("_score", None)

    return {
        "timestamp": datetime.now().strftime("%H:%M:%S"),
        "count": len(flagged),
        "items": flagged[:limit],
    }


def terminate_process_manual(pid: int, protected_exes: Set[str]) -> Dict[str, Any]:
    """Terminates a single user-confirmed process, strictly enforcing AI/Dev/Windows Core shield."""
    if pid <= 4 or pid == os.getpid():
        raise PermissionError("Processo essencial do sistema não pode ser encerrado.")

    try:
        proc = psutil.Process(pid)
        pname = proc.name()
    except psutil.NoSuchProcess as exc:
        raise FileNotFoundError(f"Processo PID {pid} já foi encerrado.") from exc

    if pname.lower() in protected_exes:
        raise PermissionError(f"'{pname}' faz parte da Blindagem IA & Dev / Windows Core e está protegido.")

    try:
        ram_bytes = int(proc.memory_info().rss)
    except Exception:
        ram_bytes = 0

    try:
        proc.terminate()
        try:
            proc.wait(timeout=1.8)
        except psutil.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=0.8)
    except psutil.AccessDenied as exc:
        raise PermissionError(f"Sem permissão para encerrar '{pname}' (PID {pid}). Execute como Administrador.") from exc

    return {
        "ok": True,
        "pid": pid,
        "name": pname,
        "freed_ram_bytes": ram_bytes,
        "freed_ram_str": _fmt_size(ram_bytes),
        "message": f"Processo '{pname}' (PID {pid}) encerrado com segurança.",
    }


# =============================================================================
# 4. SAFE DIRECTX SHADER CACHE INSPECTION & CLEANUP (NEVER TOUCHES D:\jogos ps4)
# =============================================================================


def _get_directx_shader_dirs(include_amd_gl_vk: bool = False) -> List[Path]:
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    candidates = [
        local_app / "D3DSCache",
        local_app / "NVIDIA" / "DXCache",
        local_app / "AMD" / "DxCache",
        local_app / "Intel" / "ShaderCache",
    ]
    if include_amd_gl_vk:
        candidates.extend([
            local_app / "AMD" / "GLCache",
            local_app / "AMD" / "VkCache",
        ])
    return [d for d in candidates if d.exists() and d.is_dir()]


def measure_directx_shader_cache(include_amd_gl_vk: bool = True) -> Dict[str, Any]:
    """Measures temporary DirectX / AMD (DX + GL + VK) Shader Cache size without touching saves or D:\\jogos ps4."""
    dirs = _get_directx_shader_dirs(include_amd_gl_vk=include_amd_gl_vk)
    total_bytes = 0
    total_files = 0
    for d in dirs:
        stack = [str(d)]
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
                                total_bytes += st.st_size
                                total_files += 1
                            elif entry.is_dir(follow_symlinks=False):
                                stack.append(entry.path)
                        except OSError:
                            continue
            except OSError:
                continue

    return {
        "dirs": [str(d) for d in dirs],
        "size_bytes": total_bytes,
        "size_mb": round(total_bytes / (1024 ** 2), 1),
        "size_str": _fmt_size(total_bytes),
        "file_count": total_files,
        "includes_amd_gl_vk": include_amd_gl_vk,
    }


def clean_directx_shader_cache_safe(include_amd_gl_vk: bool = True) -> Dict[str, Any]:
    """
    Cleans temporary DirectX & AMD (DxCache, GLCache, VkCache) Shader Cache files safely
    (skips locked/in-use files, never touches game saves or D:\\jogos ps4 / E:\\).
    """
    dirs = _get_directx_shader_dirs(include_amd_gl_vk=include_amd_gl_vk)
    freed_bytes = 0
    removed_files = 0
    now = time.time()

    for d in dirs:
        stack = [str(d)]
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
                                # Skip files modified in the last 30s (likely active shader compile)
                                if (now - st.st_mtime) < 30:
                                    continue
                                sz = st.st_size
                                try:
                                    os.unlink(entry.path)
                                    freed_bytes += sz
                                    removed_files += 1
                                except OSError:
                                    continue
                            elif entry.is_dir(follow_symlinks=False):
                                stack.append(entry.path)
                        except OSError:
                            continue
            except OSError:
                continue

    return {
        "freed_bytes": freed_bytes,
        "freed_mb": round(freed_bytes / (1024 ** 2), 1),
        "freed_str": _fmt_size(freed_bytes),
        "files_removed": removed_files,
        "includes_amd_gl_vk": include_amd_gl_vk,
    }


# =============================================================================
# 5. GAME MODE 1-CLICK + AUTOMATIC CPU PRIORITY BOOST (RYZEN / RADEON)
# =============================================================================

HIGH_PERF_POWER_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
BALANCED_POWER_GUID = "381b4222-f694-41f0-9685-ff5bb260df2e"


class GameModeController:
    """
    1-Click Game Mode with automatic reversible restoration:
    - Closes idle background processes (KNOWN_BACKGROUND_IDLE_TARGETS, never touching protected AI/Dev/Windows/visible apps)
    - Purges Windows Standby List
    - Switches power plan to High Performance (restores previous/Balanced on disable)
    - Runs lightweight CPU Priority Boost loop: elevates active games/emulators to HIGH_PRIORITY_CLASS
      and lowers non-critical background processes to BELOW_NORMAL_PRIORITY_CLASS.
    """

    def __init__(
        self,
        *,
        idle_targets: Set[str],
        protected_exes: Set[str],
        gaming_exes: Set[str],
        get_visible_pids_fn: Any,
        purge_standby_fn: Any,
    ) -> None:
        self._idle_targets = idle_targets
        self._protected_exes = protected_exes
        self._gaming_exes = gaming_exes
        self._get_visible_pids_fn = get_visible_pids_fn
        self._purge_standby_fn = purge_standby_fn

        self._lock = threading.RLock()
        self._active = False
        self._prev_power_guid: Optional[str] = None
        self._closed_processes: List[str] = []
        self._standby_freed_mb: float = 0.0
        self._boosted_games: Dict[int, str] = {}
        self._lowered_pids: Set[int] = set()
        self._activated_at: Optional[str] = None
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._cpu_boost_loop, name="AeroDisk-GameMode-Boost", daemon=True)
        self._thread.start()

    def _run_powercfg(self, args: List[str]) -> Tuple[int, str]:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            res = subprocess.run(
                ["powercfg"] + args,
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=creationflags,
                encoding="utf-8",
                errors="ignore",
            )
            return res.returncode, (res.stdout or "").strip()
        except Exception:
            return -1, ""

    def _get_active_power_guid(self) -> Optional[str]:
        import re
        code, out = self._run_powercfg(["/getactivescheme"])
        if code == 0 and out:
            m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", out)
            if m:
                return m.group(1).lower()
        return None

    def _apply_cpu_priority_pass(self) -> None:
        my_pid = os.getpid()
        active_games: Dict[int, str] = {}
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                pid = proc.info["pid"]
                pname = (proc.info.get("name") or "").strip()
                pl = pname.lower()
                if pid <= 4 or pid == my_pid:
                    continue
                if pl in self._gaming_exes:
                    active_games[pid] = pname
                    try:
                        if proc.nice() != psutil.HIGH_PRIORITY_CLASS:
                            proc.nice(psutil.HIGH_PRIORITY_CLASS)
                    except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                        pass
                elif self._active and pl in self._idle_targets and pl not in self._protected_exes:
                    try:
                        if proc.nice() == psutil.NORMAL_PRIORITY_CLASS:
                            proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
                            with self._lock:
                                self._lowered_pids.add(pid)
                    except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                        pass
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue

        with self._lock:
            self._boosted_games = active_games

    def _cpu_boost_loop(self) -> None:
        while not self._stop_event.wait(4.0):
            try:
                self._apply_cpu_priority_pass()
            except Exception:
                continue

    def _restore_priorities(self) -> None:
        with self._lock:
            pids_to_restore = set(self._boosted_games.keys()) | set(self._lowered_pids)
            self._lowered_pids.clear()
        for pid in pids_to_restore:
            try:
                p = psutil.Process(pid)
                p.nice(psutil.NORMAL_PRIORITY_CLASS)
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                continue

    def toggle(self, enable: bool) -> Dict[str, Any]:
        with self._lock:
            if enable:
                self._prev_power_guid = self._get_active_power_guid()
                code, _ = self._run_powercfg(["/setactive", HIGH_PERF_POWER_GUID])
                if code != 0:
                    # Fallback: duplicate high performance scheme if hidden on OEM laptops
                    d_code, d_out = self._run_powercfg(["/duplicatescheme", HIGH_PERF_POWER_GUID])
                    if d_code == 0 and d_out:
                        import re
                        m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", d_out)
                        if m:
                            self._run_powercfg(["/setactive", m.group(1)])

                # Close idle background processes safely (never close visible windows or protected apps)
                visible_pids = self._get_visible_pids_fn()
                closed: List[str] = []
                my_pid = os.getpid()
                for proc in psutil.process_iter(["pid", "name"]):
                    try:
                        pid = proc.info["pid"]
                        pname = (proc.info.get("name") or "").strip()
                        pl = pname.lower()
                        if pid <= 4 or pid == my_pid or pid in visible_pids:
                            continue
                        if pl in self._protected_exes or pl not in self._idle_targets:
                            continue
                        proc.terminate()
                        try:
                            proc.wait(timeout=1.2)
                        except psutil.TimeoutExpired:
                            proc.kill()
                        closed.append(pname)
                    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                        continue

                sb = self._purge_standby_fn()
                self._closed_processes = sorted(set(closed))
                self._standby_freed_mb = float(sb.get("ram_freed_mb", 0.0))
                self._active = True
                self._activated_at = datetime.now().strftime("%H:%M:%S")
                self._apply_cpu_priority_pass()
                msg = (
                    f"🎮 Modo Jogo ATIVADO! {len(self._closed_processes)} app(s) ocioso(s) fechado(s), "
                    f"Standby List purgada (+{self._standby_freed_mb:.0f} MB), Alto Desempenho e Boost de CPU ativos."
                )
            else:
                target_guid = self._prev_power_guid or BALANCED_POWER_GUID
                code, _ = self._run_powercfg(["/setactive", target_guid])
                if code != 0:
                    self._run_powercfg(["/setactive", BALANCED_POWER_GUID])
                self._active = False
                self._restore_priorities()
                msg = "Modo Jogo DESATIVADO — plano de energia Equilibrado e prioridades de CPU restaurados."

        status = self.get_status()
        status["message"] = msg
        return status

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "active": self._active,
                "activated_at": self._activated_at,
                "closed_processes_count": len(self._closed_processes),
                "closed_processes": list(self._closed_processes),
                "standby_freed_mb": self._standby_freed_mb,
                "boosted_games": list(self._boosted_games.values()),
                "boosted_games_count": len(self._boosted_games),
                "cpu_boost_enabled": True,
            }
