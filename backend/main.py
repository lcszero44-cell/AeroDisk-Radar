r"""
NexusCleaner & Storage Radar Pro — Backend Engine
Senior Windows Systems Architecture with Full Shield for:
- Local AI & Containers (Ollama, Llama.cpp, Docker Desktop, WSL2/vmmem)
- Web / Next.js / Vercel / Python Development Environments
- AI Model Caches (%USERPROFILE%\.ollama, %USERPROFILE%\.cache\huggingface) & Games (D:\jogos ps4)
- Native Win32 API via ctypes & pywin32 (EmptyWorkingSet, SHEmptyRecycleBinW, EnumWindows, DwmGetWindowAttribute)
- Ultra-Fast Multi-Threaded Storage Scanner (os.scandir, NTFS Reparse-Point Safe, Full Tree Cache)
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
import threading
import time
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Set, Tuple

import psutil
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.advisor import (
    _detect_ai_migration_meta,
    advisor_engine,
    classify_move_to_d,
    is_gamer_saves_protected,
    migrate_ai_models_to_d,
    move_item_to_hd_d,
)
from backend.ai_diagnostics import (
    analyze_path_with_ai,
    diagnose_bottleneck_with_ai,
    duplicate_scanner,
    get_ai_status,
)
from backend.kernel_storage import (
    create_restore_point_safe,
    get_foreground_window_tree_pids,
    get_last_boot_info,
    get_notebook_health,
    get_weekly_schedule_status,
    inspect_advanced_clean_options,
    move_wsl_distro_native,
    revert_junction_move,
    run_advanced_system_cleanup,
    run_ssd_trim_only,
    set_weekly_schedule,
)
from backend.system_extras import (
    RamAutoPilotWatchdog,
    clean_orphan_dev_caches,
    inspect_orphan_dev_caches_dry_run,
    list_startup_items,
    toggle_startup_item,
)
from backend.security_gaming import (
    GameModeController,
    clean_directx_shader_cache_safe,
    defender_manager,
    find_mpcmdrun_exe,
    inspect_suspicious_high_usage_processes,
    list_recent_downloads,
    measure_directx_shader_cache,
    move_download_to_trash,
    terminate_process_manual,
)
from backend.total_optimizer import (
    collect_startup_diagnostics,
    total_opt_manager,
)
from backend.process_tools import (
    PeakHistoryRecorder,
    find_processes_by_port,
    find_processes_locking_path,
    list_top_processes_for_governor,
    pick_local_path_dialog,
    reduce_background_priorities,
    restore_background_priorities,
    set_process_priority_safe,
    terminate_target_process,
)

try:
    from send2trash import send2trash
except ImportError:  # pragma: no cover
    send2trash = None  # type: ignore

try:
    import win32con
    import win32gui
    import win32process

    HAS_PYWIN32 = True
except ImportError:
    HAS_PYWIN32 = False


# =============================================================================
# PATHS & CONFIGURATION
# =============================================================================


def get_bundle_dir() -> Path:
    """Returns the resource directory (supports both dev mode and PyInstaller --onefile)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def get_runtime_dir() -> Path:
    """Returns the writable installation directory (beside the .exe or project root)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_data_dir() -> Path:
    """Returns a writable directory for user config and history_log.json."""
    rt = get_runtime_dir()
    try:
        test_file = rt / ".write_probe"
        test_file.write_text("ok", encoding="utf-8")
        test_file.unlink(missing_ok=True)
        return rt
    except OSError:
        fallback = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AeroDiskRadar"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


BUNDLE_DIR = get_bundle_dir()
RUNTIME_DIR = get_runtime_dir()
DATA_DIR = get_data_dir()
FRONTEND_DIR = BUNDLE_DIR / "frontend"
CONFIG_PATH = DATA_DIR / "aerodisk_config.json"
HISTORY_LOG_PATH = DATA_DIR / "history_log.json"
LEGACY_CONFIG_PATH = RUNTIME_DIR / "nexus_config.json"
if not CONFIG_PATH.exists() and LEGACY_CONFIG_PATH.exists():
    try:
        shutil.copy2(LEGACY_CONFIG_PATH, CONFIG_PATH)
    except OSError:
        pass

WINDOW_SHOW_CALLBACK: Optional[Any] = None
_APP_IN_BACKGROUND: bool = False
_TELEMETRY_HISTORY: Deque[Dict[str, Any]] = deque(maxlen=60)
_TURBO_STATUS_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}
_DRIVES_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}
_DOWNLOADS_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}


def set_app_background_mode(is_background: bool) -> Dict[str, Any]:
    """
    Adaptive Windows process priority:
    - Background / minimized / tray: BELOW_NORMAL_PRIORITY_CLASS (never competes with games/VS Code)
    - Foreground / focused: NORMAL_PRIORITY_CLASS
    """
    global _APP_IN_BACKGROUND
    _APP_IN_BACKGROUND = bool(is_background)
    priority_label = "NORMAL_PRIORITY_CLASS"
    try:
        proc = psutil.Process(os.getpid())
        target_prio = (
            psutil.BELOW_NORMAL_PRIORITY_CLASS
            if _APP_IN_BACKGROUND
            else psutil.NORMAL_PRIORITY_CLASS
        )
        proc.nice(target_prio)
        priority_label = "BELOW_NORMAL_PRIORITY_CLASS" if _APP_IN_BACKGROUND else "NORMAL_PRIORITY_CLASS"
    except Exception:
        pass
    return {"background": _APP_IN_BACKGROUND, "priority": priority_label}


def _invalidate_telemetry_caches(*, turbo: bool = False, disks: bool = False, downloads: bool = False) -> None:
    if turbo:
        _TURBO_STATUS_CACHE["ts"] = 0.0
    if disks:
        _DRIVES_CACHE["ts"] = 0.0
    if downloads:
        _DOWNLOADS_CACHE["ts"] = 0.0


def register_window_show_callback(cb: Any) -> None:
    global WINDOW_SHOW_CALLBACK
    WINDOW_SHOW_CALLBACK = cb


# =============================================================================
# PERMANENT WHITELISTS (NEVER TERMINATED — EVEN IN BACKGROUND WITHOUT WINDOW)
# =============================================================================

PERMANENT_AI_DOCKER_PROTECTED: Set[str] = {
    "ollama.exe",
    "ollama app.exe",
    "ollama_llama_server.exe",
    "llama-server.exe",
    "docker desktop.exe",
    "com.docker.backend.exe",
    "com.docker.service",
    "com.docker.build.exe",
    "com.docker.dev-envs.exe",
    "dockerd.exe",
    "vmmem",
    "vmmemwsl",
    "wsl.exe",
    "wslhost.exe",
    "wslservice.exe",
    "lm studio.exe",
}

PERMANENT_DEV_WEB_PROTECTED: Set[str] = {
    "code.exe",
    "code - insiders.exe",
    "antigravity.exe",
    "node.exe",
    "npm.cmd",
    "npx.cmd",
    "npm.exe",
    "npx.exe",
    "pnpm.exe",
    "bun.exe",
    "deno.exe",
    "vercel.exe",
    "python.exe",
    "pythonw.exe",
    "py.exe",
    "uvicorn.exe",
    "git.exe",
    "git-remote-https.exe",
    "ssh.exe",
    "ssh-agent.exe",
    "windowsterminal.exe",
    "openconsole.exe",
    "powershell.exe",
    "pwsh.exe",
    "cmd.exe",
    "cursor.exe",
    "windsurf.exe",
}

CORE_WINDOWS_PROTECTED: Set[str] = {
    "system",
    "system idle process",
    "registry",
    "memory compression",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "services.exe",
    "lsass.exe",
    "lsm.exe",
    "svchost.exe",
    "winlogon.exe",
    "fontdrvhost.exe",
    "dwm.exe",
    "explorer.exe",
    "sihost.exe",
    "taskhostw.exe",
    "runtimebroker.exe",
    "ctfmon.exe",
    "conhost.exe",
    "dllhost.exe",
    "audiodg.exe",
    "spoolsv.exe",
    "searchhost.exe",
    "searchindexer.exe",
    "startmenuexperiencehost.exe",
    "shellexperiencehost.exe",
    "textinputhost.exe",
    "securityhealthservice.exe",
    "securityhealthsystray.exe",
    "msmpeng.exe",
    "nissrv.exe",
    "mpdefendercoreservice.exe",
    "dashost.exe",
    "wudfhost.exe",
    "wlanext.exe",
    "wmiprvse.exe",
    "nvcontainer.exe",
    "nvdisplay.container.exe",
    "nvtelemetrycontainer.exe",
    "amdrsserv.exe",
    "radeonsoftware.exe",
    "igfxem.exe",
    "igfxtray.exe",
    "applicationframehost.exe",
    "systemsettings.exe",
    "lockapp.exe",
    "msedgewebview2.exe",
    "webviewhost.exe",
    "aerodiskradar.exe",
}

PERMANENT_GAMING_PROTECTED: Set[str] = {
    "gta5.exe",
    "gtavlauncher.exe",
    "playgtav.exe",
    "plutonium-bootstrapper-win32.exe",
    "t6mp.exe",
    "t6zm.exe",
    "farcry3.exe",
    "farcry3_d3d11.exe",
    "speed.exe",
    "pcsx2-qt.exe",
    "pcsx2.exe",
}

ALL_PERMANENT_PROTECTED: Set[str] = (
    CORE_WINDOWS_PROTECTED
    | PERMANENT_AI_DOCKER_PROTECTED
    | PERMANENT_DEV_WEB_PROTECTED
    | PERMANENT_GAMING_PROTECTED
)

# Keep hot in RAM during EmptyWorkingSet so local LLM inference, containers & active games stay at peak speed
KEEP_HOT_IN_RAM_EXES: Set[str] = {
    "ollama.exe",
    "ollama_llama_server.exe",
    "llama-server.exe",
    "vmmem",
    "vmmemwsl",
} | PERMANENT_GAMING_PROTECTED

DEFAULT_USER_WHITELIST: Set[str] = {
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
    "arc.exe",
}

BROWSER_EXES: Set[str] = {
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
    "arc.exe",
}

KNOWN_BACKGROUND_IDLE_TARGETS: Set[str] = {
    "steam.exe",
    "steamwebhelper.exe",
    "steamservice.exe",
    "epicgameslauncher.exe",
    "epicwebhelper.exe",
    "eadesktop.exe",
    "eabackgroundservice.exe",
    "ealauncher.exe",
    "battle.net.exe",
    "agent.exe",
    "upc.exe",
    "ubisoftconnect.exe",
    "ubisoftgamelauncher.exe",
    "riotclientservices.exe",
    "riotclientux.exe",
    "riotclientuxrender.exe",
    "galaxyclient.exe",
    "galaxyclient helper.exe",
    "overwolf.exe",
    "overwolfbrowser.exe",
    "xboxpcapp.exe",
    "xboxgamebar.exe",
    "gamebar.exe",
    "gamebarftserver.exe",
    "yourphone.exe",
    "phoneexperiencehost.exe",
    "widgets.exe",
    "widgetservice.exe",
    "cortana.exe",
    "skype.exe",
    "skypeapp.exe",
    "teams.exe",
    "ms-teams.exe",
    "discord.exe",
    "spotify.exe",
    "zoom.exe",
    "slack.exe",
    "telegram.exe",
    "adobeupdater.exe",
    "adobeipcbroker.exe",
    "adobenotificationclient.exe",
    "adobe desktop service.exe",
    "ccxprocess.exe",
    "cclibrary.exe",
    "creative cloud.exe",
    "creative cloud helper.exe",
    "coresync.exe",
    "googleupdate.exe",
    "googlecrashhandler.exe",
    "googlecrashhandler64.exe",
    "microsoftedgeupdate.exe",
    "jucheck.exe",
    "jusched.exe",
    "onedrivesetup.exe",
    "dropboxupdate.exe",
    "razercentral.exe",
    "razer synapse 3.exe",
    "lghub.exe",
    "lghub_agent.exe",
    "icue.exe",
    "armourycrate.exe",
    "armourycrate.usersessionhelper.exe",
    "medal.exe",
    "medalencoder.exe",
    "twitch.exe",
    "curseforge.exe",
}

# Exact & prefix markers for Protected Dev/Vercel/Next.js/Python/Docker Projects
DEV_PROJECT_EXACT_MARKERS: Set[str] = {
    ".git",
    "package.json",
    ".vercel",
    "requirements.txt",
    "venv",
    ".venv",
    "docker-compose.yml",
    "docker-compose.yaml",
    "dockerfile",
    "pyproject.toml",
    "cargo.toml",
    "go.mod",
    ".vscode",
    ".antigravity",
    "tsconfig.json",
    "vercel.json",
}

DEV_PROJECT_PREFIX_MARKERS: Tuple[str, ...] = (
    "next.config.",
    "vite.config.",
    "docker-compose.",
)


def _is_dev_project_marker(entry_name: str) -> bool:
    nl = entry_name.lower()
    if nl in DEV_PROJECT_EXACT_MARKERS:
        return True
    return any(nl.startswith(prefix) for prefix in DEV_PROJECT_PREFIX_MARKERS)


# Explicitly Protected AI Model, PC/PS4 Games, Saves & Mods Directories
def _get_protected_ai_game_roots() -> List[Tuple[str, str]]:
    user_profile = os.environ.get("USERPROFILE", str(Path.home()))
    local_app = os.environ.get("LOCALAPPDATA", os.path.join(user_profile, "AppData", "Local"))
    docs_dir = os.path.join(user_profile, "Documents")
    roots = [
        (os.path.normpath(os.path.join(user_profile, ".ollama")).lower(), "Modelos IA Local (.ollama)"),
        (os.path.normpath(os.path.join(user_profile, ".cache", "huggingface")).lower(), "Modelos IA (HuggingFace)"),
        (os.path.normpath(r"D:\jogos ps4").lower(), "Biblioteca Jogos PS4 (D:\\jogos ps4)"),
        (os.path.normpath(r"D:\Jogos").lower(), "Biblioteca Jogos PC (D:\\Jogos)"),
        (os.path.normpath(r"D:\steam").lower(), "Biblioteca Steam (D:\\steam)"),
        (os.path.normpath(r"E:\jogos ps4").lower(), "Biblioteca Jogos PS4 (E:\\jogos ps4)"),
        (os.path.normpath(r"E:\Jogos").lower(), "Biblioteca Jogos PC (E:\\Jogos)"),
        (os.path.normpath(r"E:\steam").lower(), "Biblioteca Steam (E:\\steam)"),
        (os.path.normpath(r"E:\IA_Portatil").lower(), "Modelos IA Portátil (E:\\IA_Portatil)"),
        (os.path.normpath(os.path.join(docs_dir, "Rockstar Games")).lower(), "Saves & Mods (Rockstar Games / GTA V)"),
        (os.path.normpath(os.path.join(docs_dir, "My Games")).lower(), "Saves & Configs (My Games)"),
        (os.path.normpath(os.path.join(docs_dir, "NFS Most Wanted")).lower(), "Saves (NFS Most Wanted 2005)"),
        (os.path.normpath(os.path.join(docs_dir, "PCSX2")).lower(), "Saves & Memcards (PCSX2 / PS2)"),
        (os.path.normpath(os.path.join(local_app, "Plutonium")).lower(), "Plutonium / BO2 Dados & Mods"),
        (os.path.normpath(os.path.join(local_app, "Rockstar Games")).lower(), "Rockstar Games Local Data"),
        (os.path.normpath(os.path.join(local_app, "PCSX2")).lower(), "PCSX2 Emulador & Saves"),
    ]
    return roots


PROTECTED_AI_GAME_ROOTS: List[Tuple[str, str]] = _get_protected_ai_game_roots()

PROTECTED_GAME_D_KEYWORDS: Tuple[str, ...] = (
    "jogos ps4",
    "\\jogos\\",
    "gta v",
    "gtav",
    "grand theft auto",
    "black ops",
    "plutonium",
    "far cry 3",
    "farcry3",
    "need for speed",
    "most wanted",
    "nfsmw",
    "pcsx2",
    "god of war",
    "steamlibrary",
    "epic games",
)

PROTECTED_SAVES_MODS_KEYWORDS: Tuple[str, ...] = (
    "rockstar games",
    "my games",
    "\\plutonium",
    "\\pcsx2",
    "\\memcards",
    "\\sstates",
    "script hook v",
    "scripthookv",
    "menyoo",
    "nfs most wanted",
    "saved games",
    "goldberg socialclub emu saves",
    "\\socialclub",
)


def _match_ai_game_protection(norm_path: str) -> Optional[str]:
    low = norm_path.lower().rstrip("\\")
    for root, label in PROTECTED_AI_GAME_ROOTS:
        r = root.rstrip("\\")
        if low == r or low.startswith(r + "\\"):
            return label

    # Protect saves & mods anywhere under Documents, LocalAppData, AppData or D:\
    if any(kw in low for kw in PROTECTED_SAVES_MODS_KEYWORDS):
        return "Blindagem Gamer (Saves / Mods / Emulador)"

    # Protect any PC/PS4 game or local AI folder on drive D:\ or external drive E:\
    if low.startswith("d:\\") or low.startswith("e:\\"):
        low_padded = low + "\\"
        if any(kw in low_padded for kw in PROTECTED_GAME_D_KEYWORDS):
            drive_lbl = "D:" if low.startswith("d:\\") else "E:"
            return f"Blindagem Gamer (Jogos PC/PS4 no Disco {drive_lbl})"
        if any(kw in low_padded for kw in ("ollamamodels", ".ollama", "huggingface", "ia_portatil")):
            return "Blindagem Modelos IA Locais (Disco D:/E:)"

    return None


CRITICAL_NO_DELETE_PATHS: Set[str] = {
    "c:\\",
    "d:\\",
    "e:\\",
    "f:\\",
    "c:\\windows",
    "c:\\windows\\system32",
    "c:\\windows\\syswow64",
    "c:\\windows\\winsxs",
    "c:\\program files",
    "c:\\program files (x86)",
    "c:\\users",
    "c:\\programdata",
    "c:\\boot",
    "c:\\recovery",
}

SYSTEM_PROTECTED_NAMES: Set[str] = {
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "$recycle.bin",
    "system volume information",
    "recovery",
    "perflogs",
    "msocache",
}

MEDIA_EXTENSIONS: Set[str] = {
    ".mp4", ".mkv", ".mov", ".avi", ".wmv", ".flv", ".webm", ".m4v",
    ".wav", ".flac", ".mp3", ".aac", ".psd", ".prproj", ".aep", ".raw", ".cr2", ".nef", ".dng",
}

INSTALLER_ARCHIVE_EXTENSIONS: Set[str] = {
    ".iso", ".img", ".exe", ".msi", ".msix", ".pkg", ".dmg",
    ".zip", ".rar", ".7z", ".tar", ".gz", ".xz", ".vhdx", ".vmdk", ".ova",
}

AI_MODEL_EXTENSIONS: Set[str] = {
    ".gguf", ".safetensors", ".bin", ".pt", ".pth", ".onnx", ".ckpt", ".h5", ".pb",
}

ACTIVE_DOWNLOAD_EXTENSIONS: Tuple[str, ...] = (
    ".crdownload",
    ".part",
    ".opdownload",
    ".download",
    ".tmp",
    ".!qb",
    ".bc!",
)

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400


# =============================================================================
# WIN32 NATIVE API BINDINGS (64-BIT SAFE CTYPES)
# =============================================================================

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll", use_last_error=True)
try:
    dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
except OSError:
    dwmapi = None

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_SET_QUOTA = 0x0100
TOKEN_ADJUST_PRIVILEGES = 0x0020
TOKEN_QUERY = 0x0008
SE_PRIVILEGE_ENABLED = 0x00000002
SYSTEM_MEMORY_LIST_INFORMATION = 80  # 0x50
MEMORY_PURGE_STANDBY_LIST = 4


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]


class TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [("PrivilegeCount", wintypes.DWORD), ("Privileges", LUID_AND_ATTRIBUTES * 1)]


kernel32.GetCurrentProcess.argtypes = []
kernel32.GetCurrentProcess.restype = wintypes.HANDLE

advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
advapi32.OpenProcessToken.restype = wintypes.BOOL

advapi32.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(LUID)]
advapi32.LookupPrivilegeValueW.restype = wintypes.BOOL

advapi32.AdjustTokenPrivileges.argtypes = [
    wintypes.HANDLE,
    wintypes.BOOL,
    ctypes.POINTER(TOKEN_PRIVILEGES),
    wintypes.DWORD,
    ctypes.c_void_p,
    ctypes.c_void_p,
]
advapi32.AdjustTokenPrivileges.restype = wintypes.BOOL

ntdll.NtSetSystemInformation.argtypes = [wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG]
ntdll.NtSetSystemInformation.restype = ctypes.c_long

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE

kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

kernel32.SetProcessWorkingSetSize.argtypes = [wintypes.HANDLE, ctypes.c_size_t, ctypes.c_size_t]
kernel32.SetProcessWorkingSetSize.restype = wintypes.BOOL

psapi.EmptyWorkingSet.argtypes = [wintypes.HANDLE]
psapi.EmptyWorkingSet.restype = wintypes.BOOL

shell32.IsUserAnAdmin.argtypes = []
shell32.IsUserAnAdmin.restype = wintypes.BOOL


class SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("i64Size", ctypes.c_int64),
        ("i64NumItems", ctypes.c_int64),
    ]


shell32.SHQueryRecycleBinW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(SHQUERYRBINFO)]
shell32.SHQueryRecycleBinW.restype = ctypes.c_long

shell32.SHEmptyRecycleBinW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.DWORD]
shell32.SHEmptyRecycleBinW.restype = ctypes.c_long

SHERB_NOCONFIRMATION = 0x00000001
SHERB_NOPROGRESSUI = 0x00000002
SHERB_NOSOUND = 0x00000004
DWMWA_CLOAKED = 14

if dwmapi is not None:
    dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long


def is_admin() -> bool:
    try:
        return bool(shell32.IsUserAnAdmin())
    except Exception:
        return False


def is_window_cloaked(hwnd: int) -> bool:
    if dwmapi is None:
        return False
    cloaked = wintypes.DWORD(0)
    res = dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd),
        DWMWA_CLOAKED,
        ctypes.byref(cloaked),
        ctypes.sizeof(cloaked),
    )
    return res == 0 and cloaked.value != 0


def get_visible_window_pids() -> Set[int]:
    """Returns PIDs of all processes owning visible taskbar windows + their process trees."""
    visible_pids: Set[int] = set()

    if HAS_PYWIN32:
        def _enum_cb(hwnd: int, _extra: Any) -> bool:
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    return True
                title = win32gui.GetWindowText(hwnd)
                if not title or not title.strip():
                    return True
                if is_window_cloaked(hwnd):
                    return True
                ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
                if (ex_style & win32con.WS_EX_TOOLWINDOW) and not (ex_style & win32con.WS_EX_APPWINDOW):
                    return True
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if pid > 0:
                    visible_pids.add(pid)
            except Exception:
                pass
            return True

        try:
            win32gui.EnumWindows(_enum_cb, None)
        except Exception:
            pass
    else:
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _enum_ctypes(hwnd: int, _lparam: int) -> bool:
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True
                if user32.GetWindowTextLengthW(hwnd) <= 0:
                    return True
                if is_window_cloaked(hwnd):
                    return True
                pid = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value > 0:
                    visible_pids.add(int(pid.value))
            except Exception:
                pass
            return True

        try:
            user32.EnumWindows(WNDENUMPROC(_enum_ctypes), 0)
        except Exception:
            pass

    expanded_pids = set(visible_pids)
    for pid in list(visible_pids):
        try:
            proc = psutil.Process(pid)
            for parent in proc.parents():
                expanded_pids.add(parent.pid)
            for child in proc.children(recursive=True):
                expanded_pids.add(child.pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    try:
        me = psutil.Process(os.getpid())
        expanded_pids.add(me.pid)
        for p in me.parents():
            expanded_pids.add(p.pid)
        for c in me.children(recursive=True):
            expanded_pids.add(c.pid)
    except Exception:
        pass

    return expanded_pids


def query_recycle_bin_size() -> Tuple[int, int]:
    info = SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(SHQUERYRBINFO)
    hr = shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
    if hr == 0:
        return max(0, int(info.i64Size)), max(0, int(info.i64NumItems))
    return 0, 0


def empty_recycle_bin_native() -> Tuple[int, int, bool]:
    bytes_before, items_before = query_recycle_bin_size()
    if items_before == 0 and bytes_before == 0:
        return 0, 0, True
    flags = SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND
    hr = shell32.SHEmptyRecycleBinW(None, None, flags)
    success = hr in (0, -2147418113)
    bytes_after, items_after = query_recycle_bin_size()
    freed_bytes = max(0, bytes_before - bytes_after)
    removed_items = max(0, items_before - items_after)
    return freed_bytes, removed_items, success


def _enable_win32_privilege(privilege_name: str) -> bool:
    """Enables a Windows token privilege (e.g. SeProfileSingleProcessPrivilege) on the current process."""
    token_handle = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(
        kernel32.GetCurrentProcess(),
        TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
        ctypes.byref(token_handle),
    ):
        return False
    try:
        luid = LUID()
        if not advapi32.LookupPrivilegeValueW(None, privilege_name, ctypes.byref(luid)):
            return False
        tp = TOKEN_PRIVILEGES()
        tp.PrivilegeCount = 1
        tp.Privileges[0].Luid = luid
        tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
        ctypes.set_last_error(0)
        ok = advapi32.AdjustTokenPrivileges(token_handle, False, ctypes.byref(tp), 0, None, None)
        err = ctypes.get_last_error()
        # ERROR_NOT_ALL_ASSIGNED = 1300
        return bool(ok) and err == 0
    finally:
        kernel32.CloseHandle(token_handle)


def purge_standby_list_native() -> Dict[str, Any]:
    """
    Flushes the Windows Standby Memory List via native ntdll.NtSetSystemInformation
    (SystemMemoryListInformation = 80, MemoryPurgeStandbyList = 4).
    Requires Administrator + SeProfileSingleProcessPrivilege.
    """
    mem_before = psutil.virtual_memory()
    avail_before_gb = round(mem_before.available / (1024 ** 3), 2)

    if not is_admin():
        return {
            "executed": False,
            "privilege_enabled": False,
            "status_nt": -1,
            "ram_available_before_gb": avail_before_gb,
            "ram_available_after_gb": avail_before_gb,
            "ram_freed_bytes": 0,
            "ram_freed_mb": 0.0,
            "message": "Standby List ignorada: execute o AeroDisk Radar como Administrador.",
        }

    priv_ok = _enable_win32_privilege("SeProfileSingleProcessPrivilege")
    if not priv_ok:
        return {
            "executed": False,
            "privilege_enabled": False,
            "status_nt": -1,
            "ram_available_before_gb": avail_before_gb,
            "ram_available_after_gb": avail_before_gb,
            "ram_freed_bytes": 0,
            "ram_freed_mb": 0.0,
            "message": "Não foi possível habilitar SeProfileSingleProcessPrivilege para limpar Standby List.",
        }

    command = ctypes.c_int(MEMORY_PURGE_STANDBY_LIST)
    nt_status = int(
        ntdll.NtSetSystemInformation(
            wintypes.ULONG(SYSTEM_MEMORY_LIST_INFORMATION),
            ctypes.byref(command),
            wintypes.ULONG(ctypes.sizeof(command)),
        )
    )
    time.sleep(0.12)
    mem_after = psutil.virtual_memory()
    avail_after_gb = round(mem_after.available / (1024 ** 3), 2)
    freed_bytes = max(0, mem_after.available - mem_before.available)
    success = nt_status == 0

    return {
        "executed": success,
        "privilege_enabled": True,
        "status_nt": nt_status,
        "ram_available_before_gb": avail_before_gb,
        "ram_available_after_gb": avail_after_gb,
        "ram_freed_bytes": freed_bytes,
        "ram_freed_mb": round(freed_bytes / (1024 ** 2), 1),
        "message": (
            f"Standby List purgada via NtSetSystemInformation (+{round(freed_bytes / (1024 ** 2), 1)} MB reais livres)."
            if success
            else f"NtSetSystemInformation retornou status 0x{nt_status & 0xFFFFFFFF:08X}."
        ),
    }


def empty_working_sets_native(exclude_pids: Optional[Set[int]] = None) -> Dict[str, Any]:
    """
    Trims inactive Working Sets via psapi.dll -> EmptyWorkingSet without
    closing any open application or local dev/AI server.
    NEVER trims:
    - The active foreground window & its process tree (GetForegroundWindow)
    - Permanent AI / Docker / Dev / Windows Core whitelists (ollama.exe, Docker Desktop.exe,
      vmmem, Code.exe, Antigravity.exe, node.exe, python.exe, etc.)
    - User-whitelisted applications
    Reports exact real available RAM delta + secondary estimated Working Set delta
    and Top 5 processes with largest Working Set reduction.
    """
    fg_pids = get_foreground_window_tree_pids()
    exclude = (exclude_pids or set()) | fg_pids
    protected_exes = ALL_PERMANENT_PROTECTED | KEEP_HOT_IN_RAM_EXES
    try:
        protected_exes = protected_exes | config_mgr.get_all_protected_exes()
    except Exception:
        pass

    mem_before = psutil.virtual_memory()
    avail_before_gb = round(mem_before.available / (1024 ** 3), 2)
    trimmed_count = 0
    skipped_protected = 0
    estimated_rss_delta = 0
    proc_reductions: Dict[str, Dict[str, Any]] = {}

    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            pid = proc.info["pid"]
            raw_name = (proc.info.get("name") or "").strip()
            pname_l = raw_name.lower()
            if pid <= 4 or pid in exclude or pname_l in protected_exes:
                skipped_protected += 1
                continue
            mem_info = proc.info.get("memory_info")
            rss_before = mem_info.rss if mem_info else 0
            if rss_before < 8 * 1024 * 1024:
                continue

            handle = kernel32.OpenProcess(
                PROCESS_QUERY_INFORMATION | PROCESS_SET_QUOTA,
                False,
                pid,
            )
            if not handle:
                handle = kernel32.OpenProcess(
                    PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SET_QUOTA,
                    False,
                    pid,
                )
            if not handle:
                continue

            try:
                ok = psapi.EmptyWorkingSet(handle)
                if not ok:
                    ok = kernel32.SetProcessWorkingSetSize(handle, ctypes.c_size_t(-1), ctypes.c_size_t(-1))
                if ok:
                    trimmed_count += 1
                    try:
                        rss_after = proc.memory_info().rss
                        if rss_before > rss_after:
                            delta = rss_before - rss_after
                            estimated_rss_delta += delta
                            entry = proc_reductions.get(pname_l)
                            if entry is None:
                                proc_reductions[pname_l] = {
                                    "name": raw_name or pname_l,
                                    "instances": 1,
                                    "reduced_bytes": delta,
                                }
                            else:
                                entry["instances"] += 1
                                entry["reduced_bytes"] += delta
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
            finally:
                kernel32.CloseHandle(handle)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    time.sleep(0.15)
    mem_after = psutil.virtual_memory()
    avail_after_gb = round(mem_after.available / (1024 ** 3), 2)
    real_avail_delta = max(0, mem_after.available - mem_before.available)

    top_trimmed = sorted(
        proc_reductions.values(),
        key=lambda x: x["reduced_bytes"],
        reverse=True,
    )[:5]
    for item in top_trimmed:
        item["reduced_mb"] = round(item["reduced_bytes"] / (1024 * 1024), 1)

    return {
        "trimmed_processes": trimmed_count,
        "skipped_protected_processes": skipped_protected,
        "foreground_pids_protected": len(fg_pids),
        "system_ram_freed_bytes": real_avail_delta,
        "working_set_reduced_bytes": estimated_rss_delta,
        "working_set_freed_bytes": estimated_rss_delta,
        "effective_freed_bytes": real_avail_delta,
        "top_trimmed_processes": top_trimmed,
        "ram_before_percent": round(mem_before.percent, 1),
        "ram_after_percent": round(mem_after.percent, 1),
        "ram_available_before_gb": avail_before_gb,
        "ram_available_after_gb": avail_after_gb,
        "ram_available_delta_gb": round((mem_after.available - mem_before.available) / (1024 ** 3), 2),
    }


# =============================================================================
# PERSISTENT CONFIG MANAGER
# =============================================================================


class ConfigManager:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.data: Dict[str, Any] = self._load()

    def _default_config(self) -> Dict[str, Any]:
        return {
            "user_whitelist": sorted(DEFAULT_USER_WHITELIST),
            "turbo_mode": {
                "active": False,
                "previous_power_guid": None,
                "previous_power_name": None,
                "services_stopped": [],
            },
            "last_clean": None,
        }

    def _load(self) -> Dict[str, Any]:
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                default = self._default_config()
                default.update(loaded)
                if "turbo_mode" not in default or not isinstance(default["turbo_mode"], dict):
                    default["turbo_mode"] = self._default_config()["turbo_mode"]
                if "user_whitelist" not in default or not isinstance(default["user_whitelist"], list):
                    default["user_whitelist"] = sorted(DEFAULT_USER_WHITELIST)
                # Strip any items that are now in ALL_PERMANENT_PROTECTED so they aren't duplicated in user list
                default["user_whitelist"] = sorted(
                    {x.strip().lower() for x in default["user_whitelist"] if x.strip().lower() not in ALL_PERMANENT_PROTECTED}
                )
                return default
            except Exception:
                pass
        cfg = self._default_config()
        self._save_unlocked(cfg)
        return cfg

    def _save_unlocked(self, data: Dict[str, Any]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def save(self) -> None:
        with self._lock:
            self._save_unlocked(self.data)

    def get_all_protected_exes(self) -> Set[str]:
        with self._lock:
            user_set = {x.strip().lower() for x in self.data.get("user_whitelist", []) if x.strip()}
        return ALL_PERMANENT_PROTECTED | user_set

    def get_user_whitelist(self) -> List[str]:
        with self._lock:
            return sorted(
                {x.strip().lower() for x in self.data.get("user_whitelist", []) if x.strip() and x.strip().lower() not in ALL_PERMANENT_PROTECTED}
            )

    def add_whitelist(self, exe_name: str) -> List[str]:
        cleaned = exe_name.strip().lower()
        if not cleaned:
            raise ValueError("Nome do executável inválido.")
        if not any(cleaned.endswith(ext) for ext in (".exe", ".cmd", ".bat", ".service")) and cleaned not in ("system", "vmmem", "vmmemwsl"):
            cleaned = f"{cleaned}.exe"
        if cleaned in ALL_PERMANENT_PROTECTED:
            return self.get_user_whitelist()
        with self._lock:
            current = {x.strip().lower() for x in self.data.get("user_whitelist", [])}
            current.add(cleaned)
            self.data["user_whitelist"] = sorted(current)
            self._save_unlocked(self.data)
            return list(self.data["user_whitelist"])

    def remove_whitelist(self, exe_name: str) -> List[str]:
        cleaned = exe_name.strip().lower()
        if cleaned in ALL_PERMANENT_PROTECTED:
            raise ValueError(f"'{cleaned}' faz parte do Escudo Permanente (Windows / IA / Docker / Dev) e não pode ser removido.")
        with self._lock:
            current = {x.strip().lower() for x in self.data.get("user_whitelist", [])}
            current.discard(cleaned)
            self.data["user_whitelist"] = sorted(current)
            self._save_unlocked(self.data)
            return list(self.data["user_whitelist"])


config_mgr = ConfigManager(CONFIG_PATH)


def _persist_ram_autopilot(enabled: bool, threshold: float) -> None:
    config_mgr.data["ram_autopilot"] = {
        "enabled": enabled,
        "threshold_percent": threshold,
    }
    config_mgr.save()


peak_history_recorder = PeakHistoryRecorder(data_dir=RUNTIME_DIR / "data")

_saved_ap = config_mgr.data.get("ram_autopilot", {})
ram_watchdog = RamAutoPilotWatchdog(
    trim_fn=lambda: empty_working_sets_native(exclude_pids={os.getpid()}),
    initial_enabled=bool(_saved_ap.get("enabled", False)),
    threshold_percent=float(_saved_ap.get("threshold_percent", 85.0)),
    on_state_change=_persist_ram_autopilot,
    on_tick=peak_history_recorder.sample,
)


# =============================================================================
# ACTIVE DOWNLOADS & SMART PROCESS CLEANER
# =============================================================================


def detect_active_downloads() -> List[Dict[str, Any]]:
    now = time.time()
    active_files: List[Dict[str, Any]] = []
    user_profile = Path(os.environ.get("USERPROFILE", str(Path.home())))
    candidate_dirs = [
        user_profile / "Downloads",
        user_profile / "Desktop",
        Path("D:/Downloads"),
    ]

    for folder in candidate_dirs:
        if not folder.exists() or not folder.is_dir():
            continue
        try:
            with os.scandir(folder) as it:
                for entry in it:
                    try:
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        lower_name = entry.name.lower()
                        if lower_name.endswith(ACTIVE_DOWNLOAD_EXTENSIONS):
                            st = entry.stat(follow_symlinks=False)
                            age_sec = now - max(st.st_mtime, st.st_ctime)
                            if age_sec <= 900:
                                active_files.append(
                                    {
                                        "name": entry.name,
                                        "path": entry.path,
                                        "size_mb": round(st.st_size / (1024 * 1024), 2),
                                        "age_seconds": round(age_sec, 1),
                                    }
                                )
                    except OSError:
                        continue
        except OSError:
            continue

    return active_files


def get_current_username_short() -> str:
    try:
        return (os.environ.get("USERNAME") or psutil.Process(os.getpid()).username().split("\\")[-1]).lower()
    except Exception:
        return ""


def get_idle_background_process_candidates() -> Dict[str, Any]:
    """
    Identifies idle user background processes outside Permanent + User Whitelists
    that have NO visible window (IsWindowVisible) and are NOT the foreground window
    (GetForegroundWindow). Does NOT terminate anything — used for Dry-Run preview
    and mandatory user confirmation before closing background processes.
    """
    visible_pids = get_visible_window_pids() | get_foreground_window_tree_pids()
    protected_exes = config_mgr.get_all_protected_exes()
    active_downloads = detect_active_downloads()
    current_user = get_current_username_short()

    if active_downloads:
        protected_exes = protected_exes | BROWSER_EXES

    protected_tree_pids: Set[int] = set(visible_pids)
    all_procs: List[psutil.Process] = []
    for proc in psutil.process_iter(["pid", "ppid", "name", "username", "memory_info"]):
        all_procs.append(proc)
        try:
            pname = (proc.info.get("name") or "").lower()
            if pname in protected_exes:
                protected_tree_pids.add(proc.info["pid"])
                for child in proc.children(recursive=True):
                    protected_tree_pids.add(child.pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    candidates: List[Dict[str, Any]] = []
    for proc in all_procs:
        try:
            pid = proc.info["pid"]
            pname = (proc.info.get("name") or "").strip()
            pname_l = pname.lower()
            if pid <= 4 or pid in protected_tree_pids or pname_l in protected_exes:
                continue

            username = (proc.info.get("username") or "").lower()
            if current_user and current_user not in username:
                continue

            mem_info = proc.info.get("memory_info")
            rss = mem_info.rss if mem_info else 0

            is_known_target = pname_l in KNOWN_BACKGROUND_IDLE_TARGETS
            is_heavy_idle = rss >= 150 * 1024 * 1024

            if is_known_target or is_heavy_idle:
                candidates.append(
                    {
                        "pid": pid,
                        "name": pname,
                        "ram_bytes": rss,
                        "ram_mb": round(rss / (1024 * 1024), 1),
                        "reason": (
                            "App conhecido em segundo plano (sem janela visível)"
                            if is_known_target
                            else "Processo em segundo plano consumindo > 150 MB (sem janela visível)"
                        ),
                    }
                )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    candidates.sort(key=lambda x: x["ram_bytes"], reverse=True)
    return {
        "candidates": candidates,
        "estimated_ram_bytes": sum(c["ram_bytes"] for c in candidates),
        "active_downloads_detected": active_downloads,
        "visible_windows_protected": len(visible_pids),
    }


def terminate_idle_background_processes(allowed_pids: Optional[Set[int]] = None) -> Dict[str, Any]:
    """
    Safely terminates ONLY idle user background processes outside Permanent + User Whitelists
    that have no visible taskbar window (IsWindowVisible) and are not in the foreground
    (GetForegroundWindow). If `allowed_pids` is provided, only terminates user-confirmed PIDs
    (still re-verifying against live foreground/visible/whitelist protection).
    """
    scan = get_idle_background_process_candidates()
    live_protected_pids = get_visible_window_pids() | get_foreground_window_tree_pids()
    protected_exes = config_mgr.get_all_protected_exes()
    if scan["active_downloads_detected"]:
        protected_exes = protected_exes | BROWSER_EXES

    closed_list: List[Dict[str, Any]] = []
    freed_bytes = 0

    for item in scan["candidates"]:
        pid = item["pid"]
        if allowed_pids is not None and pid not in allowed_pids:
            continue
        if pid <= 4 or pid in live_protected_pids:
            continue
        try:
            proc = psutil.Process(pid)
            pname = proc.name()
            if pname.lower() in protected_exes:
                continue
            rss = item["ram_bytes"]
            proc.terminate()
            try:
                proc.wait(timeout=1.2)
            except psutil.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=0.5)
            freed_bytes += rss
            closed_list.append(
                {
                    "pid": pid,
                    "name": pname,
                    "ram_mb": round(rss / (1024 * 1024), 1),
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.TimeoutExpired, OSError):
            continue

    return {
        "closed_count": len(closed_list),
        "closed_processes": closed_list,
        "freed_ram_bytes": freed_bytes,
        "active_downloads_detected": scan["active_downloads_detected"],
        "visible_windows_protected": scan["visible_windows_protected"],
    }


# =============================================================================
# SAFE SYSTEM JUNK CLEANER (NEVER TOUCHES PROJECTS, AI MODELS OR GAMES)
# =============================================================================


def _clean_directory_contents(
    directory: Path,
    pattern_prefix: Optional[str] = None,
    extension_filter: Optional[Tuple[str, ...]] = None,
    min_age_seconds: int = 0,
    protect_recent_seconds: int = 300,
) -> Tuple[int, int]:
    if not directory.exists() or not directory.is_dir():
        return 0, 0
    # Hard safety guard: never clean inside protected AI model / game roots
    if _match_ai_game_protection(str(directory)):
        return 0, 0

    freed = 0
    removed = 0
    now = time.time()

    try:
        entries = list(os.scandir(directory))
    except OSError:
        return 0, 0

    for entry in entries:
        try:
            if entry.is_symlink():
                continue
            name_l = entry.name.lower()
            if pattern_prefix and not name_l.startswith(pattern_prefix):
                continue

            if entry.is_file(follow_symlinks=False):
                if extension_filter and not name_l.endswith(extension_filter):
                    continue
                st = entry.stat(follow_symlinks=False)
                age = now - st.st_mtime
                if min_age_seconds > 0 and age < min_age_seconds:
                    continue
                if name_l.endswith(ACTIVE_DOWNLOAD_EXTENSIONS) and age < protect_recent_seconds:
                    continue
                size = st.st_size
                try:
                    os.unlink(entry.path)
                    freed += size
                    removed += 1
                except OSError:
                    continue
            elif entry.is_dir(follow_symlinks=False) and not pattern_prefix:
                st = entry.stat(follow_symlinks=False)
                if getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                    continue
                sub_freed, sub_removed = _clean_directory_contents(
                    Path(entry.path),
                    pattern_prefix=None,
                    extension_filter=extension_filter,
                    min_age_seconds=min_age_seconds,
                    protect_recent_seconds=protect_recent_seconds,
                )
                freed += sub_freed
                removed += sub_removed
                if not extension_filter and min_age_seconds == 0:
                    try:
                        os.rmdir(entry.path)
                    except OSError:
                        pass
        except OSError:
            continue

    return freed, removed


def _preview_directory_contents(
    directory: Path,
    pattern_prefix: Optional[str] = None,
    extension_filter: Optional[Tuple[str, ...]] = None,
    min_age_seconds: int = 0,
    protect_recent_seconds: int = 300,
    max_entries: int = 25000,
) -> Tuple[int, int]:
    """Non-destructive mirror of _clean_directory_contents for Dry-Run simulation."""
    if not directory.exists() or not directory.is_dir():
        return 0, 0
    if _match_ai_game_protection(str(directory)):
        return 0, 0

    total_bytes = 0
    total_files = 0
    visited = 0
    now = time.time()
    stack = [directory]

    while stack and visited < max_entries:
        cur = stack.pop()
        try:
            entries = list(os.scandir(cur))
        except OSError:
            continue
        for entry in entries:
            visited += 1
            if visited > max_entries:
                break
            try:
                if entry.is_symlink():
                    continue
                name_l = entry.name.lower()
                if pattern_prefix and cur == directory and not name_l.startswith(pattern_prefix):
                    continue
                if entry.is_file(follow_symlinks=False):
                    if extension_filter and not name_l.endswith(extension_filter):
                        continue
                    st = entry.stat(follow_symlinks=False)
                    age = now - st.st_mtime
                    if min_age_seconds > 0 and age < min_age_seconds:
                        continue
                    if name_l.endswith(ACTIVE_DOWNLOAD_EXTENSIONS) and age < protect_recent_seconds:
                        continue
                    total_bytes += st.st_size
                    total_files += 1
                elif entry.is_dir(follow_symlinks=False) and not pattern_prefix:
                    st = entry.stat(follow_symlinks=False)
                    if not (getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT):
                        stack.append(Path(entry.path))
            except OSError:
                continue
    return total_bytes, total_files


def preview_system_junk_dry_run() -> Dict[str, Any]:
    """Simulates clean_system_junk() without deleting a single file or emptying Recycle Bin."""
    local_app_data = Path(os.environ.get("LOCALAPPDATA", ""))
    user_temp = Path(os.environ.get("TEMP", ""))
    win_dir = Path(os.environ.get("SystemRoot", "C:\\Windows"))

    breakdown: List[Dict[str, Any]] = []
    total_bytes = 0
    total_files = 0

    def _rec(label: str, b: int, count: int) -> None:
        nonlocal total_bytes, total_files
        total_bytes += b
        total_files += count
        breakdown.append(
            {
                "category": label,
                "bytes_freed": b,
                "mb_freed": round(b / (1024 * 1024), 2),
                "files_removed": count,
            }
        )

    b, c = _preview_directory_contents(user_temp)
    _rec("Temporários do Usuário (%TEMP%)", b, c)

    b, c = _preview_directory_contents(win_dir / "Temp")
    _rec("Windows Temp", b, c)

    explorer_cache = local_app_data / "Microsoft" / "Windows" / "Explorer"
    tb1, tc1 = _preview_directory_contents(explorer_cache, pattern_prefix="thumbcache_")
    tb2, tc2 = _preview_directory_contents(explorer_cache, pattern_prefix="iconcache_")
    _rec("Cache de Miniaturas (Thumbnails)", tb1 + tb2, tc1 + tc2)

    lb1, lc1 = _preview_directory_contents(
        win_dir / "Logs",
        extension_filter=(".log", ".etl", ".old", ".bak"),
        min_age_seconds=7 * 86400,
    )
    lb2, lc2 = _preview_directory_contents(
        local_app_data / "CrashDumps",
        extension_filter=(".dmp", ".log"),
        min_age_seconds=3 * 86400,
    )
    _rec("Logs Antigos & Crash Dumps", lb1 + lb2, lc1 + lc2)

    shader_dirs = [
        local_app_data / "D3DSCache",
        local_app_data / "NVIDIA" / "DXCache",
        local_app_data / "NVIDIA" / "GLCache",
        local_app_data / "NVIDIA Corporation" / "NV_Cache",
        local_app_data / "AMD" / "DxCache",
        local_app_data / "AMD" / "GLCache",
        local_app_data / "AMD" / "VkCache",
        local_app_data / "Intel" / "ShaderCache",
    ]
    sb, sc = 0, 0
    for sdir in shader_dirs:
        if sdir.exists():
            db, dc = _preview_directory_contents(sdir, protect_recent_seconds=60)
            sb += db
            sc += dc
    _rec("Cache de Shaders GPU (DirectX/NVIDIA/AMD)", sb, sc)

    rb_bytes, rb_items = query_recycle_bin_size()
    _rec("Lixeira do Windows", rb_bytes, rb_items)

    return {
        "total_bytes_freed": total_bytes,
        "total_gb_freed": round(total_bytes / (1024 ** 3), 3),
        "total_mb_freed": round(total_bytes / (1024 ** 2), 2),
        "total_files_removed": total_files,
        "breakdown": breakdown,
    }


def clean_system_junk() -> Dict[str, Any]:
    """
    Cleans ONLY safe system junk without touching projects, AI models, or games:
    - %TEMP%
    - C:\\Windows\\Temp
    - Thumbnails & Icon cache
    - Old system logs & crash dumps (> 7 days)
    - GPU Shader Caches (DirectX / NVIDIA / AMD / Intel)
    - Windows Recycle Bin (SHEmptyRecycleBinW)
    """
    local_app_data = Path(os.environ.get("LOCALAPPDATA", ""))
    user_temp = Path(os.environ.get("TEMP", ""))
    win_dir = Path(os.environ.get("SystemRoot", "C:\\Windows"))

    breakdown: List[Dict[str, Any]] = []
    total_bytes = 0
    total_files = 0

    def _record(label: str, b: int, count: int) -> None:
        nonlocal total_bytes, total_files
        total_bytes += b
        total_files += count
        breakdown.append(
            {
                "category": label,
                "bytes_freed": b,
                "mb_freed": round(b / (1024 * 1024), 2),
                "files_removed": count,
            }
        )

    # 1. %TEMP%
    b, c = _clean_directory_contents(user_temp)
    _record("Temporários do Usuário (%TEMP%)", b, c)

    # 2. C:\Windows\Temp
    b, c = _clean_directory_contents(win_dir / "Temp")
    _record("Windows Temp", b, c)

    # 3. Thumbnails & Icon Cache
    explorer_cache = local_app_data / "Microsoft" / "Windows" / "Explorer"
    tb1, tc1 = _clean_directory_contents(explorer_cache, pattern_prefix="thumbcache_")
    tb2, tc2 = _clean_directory_contents(explorer_cache, pattern_prefix="iconcache_")
    _record("Cache de Miniaturas (Thumbnails)", tb1 + tb2, tc1 + tc2)

    # 4. Old Logs & Crash Dumps (> 7 days)
    lb1, lc1 = _clean_directory_contents(
        win_dir / "Logs",
        extension_filter=(".log", ".etl", ".old", ".bak"),
        min_age_seconds=7 * 86400,
    )
    lb2, lc2 = _clean_directory_contents(
        local_app_data / "CrashDumps",
        extension_filter=(".dmp", ".log"),
        min_age_seconds=3 * 86400,
    )
    _record("Logs Antigos & Crash Dumps", lb1 + lb2, lc1 + lc2)

    # 5. Old GPU Shader Caches
    shader_dirs = [
        local_app_data / "D3DSCache",
        local_app_data / "NVIDIA" / "DXCache",
        local_app_data / "NVIDIA" / "GLCache",
        local_app_data / "NVIDIA Corporation" / "NV_Cache",
        local_app_data / "AMD" / "DxCache",
        local_app_data / "AMD" / "GLCache",
        local_app_data / "AMD" / "VkCache",
        local_app_data / "Intel" / "ShaderCache",
    ]
    sb, sc = 0, 0
    for sdir in shader_dirs:
        if sdir.exists():
            db, dc = _clean_directory_contents(sdir, protect_recent_seconds=60)
            sb += db
            sc += dc
    _record("Cache de Shaders GPU (DirectX/NVIDIA/AMD)", sb, sc)

    # 6. Windows Recycle Bin (SHEmptyRecycleBinW)
    rb_bytes, rb_items, _ = empty_recycle_bin_native()
    _record("Lixeira do Windows", rb_bytes, rb_items)

    return {
        "total_bytes_freed": total_bytes,
        "total_gb_freed": round(total_bytes / (1024 ** 3), 3),
        "total_mb_freed": round(total_bytes / (1024 ** 2), 2),
        "total_files_removed": total_files,
        "breakdown": breakdown,
    }


# =============================================================================
# TURBO MODE CONTROLLER (POWERCFG HIGH PERFORMANCE + WSEARCH & SYSMAIN)
# =============================================================================

HIGH_PERF_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
ULTIMATE_PERF_GUID = "e9a42b02-d5df-448d-aa00-03f14749eb61"
BALANCED_GUID = "381b4222-f694-41f0-9685-ff5bb260df2e"
TURBO_SERVICES = ("WSearch", "SysMain")


def _run_hidden(cmd: List[str], timeout: int = 10) -> Tuple[int, str, str]:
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


def get_active_power_scheme() -> Tuple[Optional[str], str]:
    code, out, _ = _run_hidden(["powercfg", "/getactivescheme"])
    if code != 0 or not out:
        return None, "Desconhecido"
    guid_match = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", out)
    name_match = re.search(r"\(([^)]+)\)", out)
    guid = guid_match.group(1).lower() if guid_match else None
    name = name_match.group(1).strip() if name_match else "Plano Ativo"
    return guid, name


def is_service_running(service_name: str) -> bool:
    try:
        svc = psutil.win_service_get(service_name)
        return svc.status().lower() == "running"
    except Exception:
        code, out, _ = _run_hidden(["sc", "query", service_name])
        return code == 0 and "RUNNING" in out.upper()


def get_turbo_status(cache_ttl: float = 0.0) -> Dict[str, Any]:
    now = time.time()
    cached = _TURBO_STATUS_CACHE.get("data")
    if cache_ttl > 0 and cached is not None and (now - float(_TURBO_STATUS_CACHE.get("ts", 0.0))) < cache_ttl:
        return cached
    guid, name = get_active_power_scheme()
    turbo_cfg = config_mgr.data.get("turbo_mode", {})
    services_state = {svc: ("running" if is_service_running(svc) else "stopped") for svc in TURBO_SERVICES}
    result = {
        "active": bool(turbo_cfg.get("active", False)),
        "power_plan_guid": guid,
        "power_plan_name": name,
        "previous_power_guid": turbo_cfg.get("previous_power_guid"),
        "previous_power_name": turbo_cfg.get("previous_power_name"),
        "services": services_state,
        "services_stopped_by_turbo": turbo_cfg.get("services_stopped", []),
        "is_admin": is_admin(),
    }
    _TURBO_STATUS_CACHE["ts"] = now
    _TURBO_STATUS_CACHE["data"] = result
    return result


def set_turbo_mode(enable: bool) -> Dict[str, Any]:
    turbo_cfg = config_mgr.data.setdefault("turbo_mode", {})
    actions: List[str] = []
    warnings: List[str] = []

    if enable:
        if not turbo_cfg.get("active"):
            prev_guid, prev_name = get_active_power_scheme()
            turbo_cfg["previous_power_guid"] = prev_guid
            turbo_cfg["previous_power_name"] = prev_name

        code, _, _ = _run_hidden(["powercfg", "/setactive", HIGH_PERF_GUID])
        if code != 0:
            d_code, d_out, _ = _run_hidden(["powercfg", "/duplicatescheme", HIGH_PERF_GUID])
            if d_code == 0:
                m = re.search(r"([0-9a-fA-F-]{36})", d_out)
                if m:
                    code, _, _ = _run_hidden(["powercfg", "/setactive", m.group(1)])
        if code != 0:
            code, _, _ = _run_hidden(["powercfg", "/setactive", ULTIMATE_PERF_GUID])

        if code == 0:
            actions.append("Plano de energia ajustado para Alto Desempenho")
        else:
            warnings.append("Plano de energia gerenciado pelo OEM/Modern Standby (perfil atual mantido)")

        stopped_now: List[str] = list(turbo_cfg.get("services_stopped", []))
        for svc in TURBO_SERVICES:
            if is_service_running(svc):
                sc_code, _, sc_err = _run_hidden(["net", "stop", svc], timeout=12)
                if sc_code == 0 or not is_service_running(svc):
                    if svc not in stopped_now:
                        stopped_now.append(svc)
                    actions.append(f"Serviço {svc} pausado temporariamente")
                else:
                    warnings.append(
                        f"Não foi possível pausar {svc} ({'requer Administrador' if not is_admin() else sc_err or 'ocupado'})"
                    )
        turbo_cfg["services_stopped"] = stopped_now
        turbo_cfg["active"] = True
        config_mgr.save()
    else:
        prev_guid = turbo_cfg.get("previous_power_guid") or BALANCED_GUID
        code, _, _ = _run_hidden(["powercfg", "/setactive", prev_guid])
        if code == 0:
            actions.append(f"Plano de energia restaurado ({turbo_cfg.get('previous_power_name') or 'Padrão'})")
        else:
            _run_hidden(["powercfg", "/setactive", BALANCED_GUID])

        for svc in list(turbo_cfg.get("services_stopped", [])):
            if not is_service_running(svc):
                sc_code, _, _ = _run_hidden(["net", "start", svc], timeout=12)
                if sc_code == 0 or is_service_running(svc):
                    actions.append(f"Serviço {svc} restaurado")
                else:
                    warnings.append(f"Serviço {svc} não pôde ser reiniciado automaticamente")

        turbo_cfg["services_stopped"] = []
        turbo_cfg["active"] = False
        config_mgr.save()

    _invalidate_telemetry_caches(turbo=True)
    status = get_turbo_status(cache_ttl=0.0)
    status["actions"] = actions
    status["warnings"] = warnings
    return status


# =============================================================================
# ULTRA-FAST ASYNC STORAGE RADAR ENGINE (os.scandir + FULL TREE CACHE)
# =============================================================================


@dataclass
class FSNode:
    name: str
    path: str
    is_dir: bool
    size_bytes: int = 0
    file_count: int = 0
    last_accessed: float = 0.0
    last_modified: float = 0.0
    dev_shield: bool = False
    dev_markers: List[str] = field(default_factory=list)
    ai_games_protected: bool = False
    ai_games_label: str = ""
    system_protected: bool = False
    category: str = "Outros"
    children: Dict[str, "FSNode"] = field(default_factory=dict)

    def to_bubble_dict(self, now_ts: Optional[float] = None) -> Dict[str, Any]:
        now = now_ts or time.time()
        effective_ts = max(self.last_accessed, self.last_modified)
        days_since = max(0, int((now - effective_ts) / 86400)) if effective_ts > 0 else 0
        iso_date = (
            datetime.fromtimestamp(effective_ts).strftime("%d/%m/%Y %H:%M")
            if effective_ts > 0
            else "Desconhecida"
        )
        return {
            "name": self.name,
            "path": self.path,
            "is_dir": self.is_dir,
            "size_bytes": self.size_bytes,
            "size_gb": round(self.size_bytes / (1024 ** 3), 2),
            "size_mb": round(self.size_bytes / (1024 ** 2), 1),
            "file_count": self.file_count,
            "last_accessed_ts": effective_ts,
            "last_accessed_str": iso_date,
            "days_since_access": days_since,
            "dev_shield": self.dev_shield,
            "dev_markers": self.dev_markers[:6],
            "ai_games_protected": self.ai_games_protected,
            "ai_games_label": self.ai_games_label,
            "system_protected": self.system_protected,
            "category": self.category,
            "has_children": bool(self.is_dir and (self.children or self.file_count > 0)),
            **(_detect_ai_migration_meta(self.path) if self.is_dir else {"can_migrate_to_d": False}),
            **classify_move_to_d(
                path=self.path,
                is_dir=self.is_dir,
                size_bytes=self.size_bytes,
                days_since_access=days_since,
                dev_shield=self.dev_shield,
                category=self.category,
            ),
        }


def _classify_item(
    name: str,
    full_path: str,
    is_dir: bool,
    dev_shield: bool,
    ai_games_protected: bool,
    system_protected: bool,
) -> str:
    if ai_games_protected:
        return "Modelos IA / Jogos"
    if dev_shield:
        return "Projeto Protegido"
    if system_protected:
        return "Sistema"
    lower = name.lower()
    if not is_dir:
        ext = os.path.splitext(lower)[1]
        if ext in AI_MODEL_EXTENSIONS:
            return "Modelos IA / Jogos"
        if ext in MEDIA_EXTENSIONS:
            return "Mídia/Vídeos"
        if ext in INSTALLER_ARCHIVE_EXTENSIONS:
            return "Instaladores/ISO"
        if ext in (".log", ".tmp", ".bak", ".dmp", ".cache"):
            return "Cache/Temp"
        return "Arquivos"
    if any(k in lower for k in (".ollama", "huggingface", "jogos ps4", "ps4", "steam", "epic", "games", "jogos")):
        return "Modelos IA / Jogos"
    if any(k in lower for k in ("cache", "temp", "tmp", "logs")):
        return "Cache/Temp"
    if any(k in lower for k in ("video", "movie", "music", "photo", "picture", "media", "render")):
        return "Mídia/Vídeos"
    if any(k in lower for k in ("download", "iso", "installer", "setup")):
        return "Instaladores/ISO"
    return "Pastas"


def _normalize_path(p: str) -> str:
    cleaned = os.path.normpath(p)
    if len(cleaned) == 2 and cleaned[1] == ":":
        cleaned += "\\"
    return cleaned


def _get_volume_label(drive_root: str) -> str:
    try:
        buf = ctypes.create_unicode_buffer(261)
        fs_buf = ctypes.create_unicode_buffer(261)
        ok = kernel32.GetVolumeInformationW(
            wintypes.LPCWSTR(drive_root),
            buf,
            len(buf),
            None,
            None,
            None,
            fs_buf,
            len(fs_buf),
        )
        if ok and buf.value:
            return buf.value
    except Exception:
        pass
    return "Disco Local"


def get_system_drives() -> List[Dict[str, Any]]:
    drives: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for part in psutil.disk_partitions(all=False):
        mount = _normalize_path(part.mountpoint)
        key = mount.upper()
        if key in seen:
            continue
        if "cdrom" in part.opts.lower() or not part.fstype:
            continue
        try:
            usage = psutil.disk_usage(mount)
        except OSError:
            continue
        seen.add(key)
        letter = mount[:2].upper()
        drives.append(
            {
                "drive": letter,
                "path": mount,
                "label": _get_volume_label(mount),
                "fstype": part.fstype,
                "total_bytes": usage.total,
                "used_bytes": usage.used,
                "free_bytes": usage.free,
                "total_gb": round(usage.total / (1024 ** 3), 2),
                "used_gb": round(usage.used / (1024 ** 3), 2),
                "free_gb": round(usage.free / (1024 ** 3), 2),
                "percent": round(usage.percent, 1),
            }
        )
    drives.sort(key=lambda d: (0 if d["drive"] == "C:" else 1 if d["drive"] == "D:" else 2, d["drive"]))
    return drives


class ScanJob:
    def __init__(self, scan_id: str, root_path: str) -> None:
        self.scan_id = scan_id
        self.root_path = root_path
        self.status: str = "running"
        self.started_at: float = time.time()
        self.finished_at: Optional[float] = None
        self.files_scanned: int = 0
        self.dirs_scanned: int = 0
        self.bytes_scanned: int = 0
        self.current_folder: str = root_path
        self.error: Optional[str] = None
        self._lock = threading.Lock()

    def add_progress(self, files: int, dirs: int, size_bytes: int, folder: str = "") -> None:
        with self._lock:
            self.files_scanned += files
            self.dirs_scanned += dirs
            self.bytes_scanned += size_bytes
            if folder:
                self.current_folder = folder

    def to_status_dict(self) -> Dict[str, Any]:
        with self._lock:
            elapsed = (self.finished_at or time.time()) - self.started_at
            return {
                "scan_id": self.scan_id,
                "root_path": self.root_path,
                "status": self.status,
                "files_scanned": self.files_scanned,
                "dirs_scanned": self.dirs_scanned,
                "bytes_scanned": self.bytes_scanned,
                "gb_scanned": round(self.bytes_scanned / (1024 ** 3), 2),
                "current_folder": self.current_folder,
                "elapsed_seconds": round(elapsed, 2),
                "error": self.error,
            }


class StorageRadarEngine:
    MAX_TREE_DEPTH = 5
    GIANT_THRESHOLD_BYTES = 1024 ** 3  # 1 GB
    FORGOTTEN_MIN_BYTES = 500 * 1024 * 1024  # 500 MB

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._root_caches: Dict[str, FSNode] = {}
        self._node_index: Dict[str, FSNode] = {}
        self._giant_files: Dict[str, List[FSNode]] = {}
        self._jobs: Dict[str, ScanJob] = {}
        self._executor = ThreadPoolExecutor(max_workers=max(4, min(12, (os.cpu_count() or 4) * 2)))

    def get_job(self, scan_id: str) -> Optional[ScanJob]:
        with self._lock:
            return self._jobs.get(scan_id)

    def has_cached_node(self, path: str) -> bool:
        key = _normalize_path(path).lower()
        with self._lock:
            return key in self._node_index

    def start_scan(self, target_path: str, force_rescan: bool = False) -> Tuple[ScanJob, bool]:
        norm = _normalize_path(target_path)
        key = norm.lower()
        if not os.path.exists(norm):
            raise FileNotFoundError(f"Caminho não encontrado: {norm}")

        with self._lock:
            existing = self._node_index.get(key)
            if (
                not force_rescan
                and existing is not None
                and not (existing.is_dir and not existing.children and existing.file_count > 0)
            ):
                job = ScanJob(scan_id=f"cached-{uuid.uuid4().hex[:8]}", root_path=norm)
                job.status = "done"
                job.finished_at = job.started_at
                job.files_scanned = existing.file_count
                job.bytes_scanned = existing.size_bytes
                self._jobs[job.scan_id] = job
                return job, True

            scan_id = uuid.uuid4().hex[:12]
            job = ScanJob(scan_id=scan_id, root_path=norm)
            self._jobs[scan_id] = job

        thread = threading.Thread(target=self._run_scan_job, args=(job,), daemon=True)
        thread.start()
        return job, False

    def _scan_subtree(
        self,
        dir_path: str,
        name: str,
        depth: int,
        job: ScanJob,
        giants_out: List[FSNode],
        local_index: Dict[str, FSNode],
    ) -> FSNode:
        is_sys = depth <= 1 and name.lower() in SYSTEM_PROTECTED_NAMES
        ai_game_label = _match_ai_game_protection(dir_path) or ""
        is_ai_game = bool(ai_game_label)

        node = FSNode(
            name=name,
            path=dir_path,
            is_dir=True,
            ai_games_protected=is_ai_game,
            ai_games_label=ai_game_label,
            system_protected=is_sys,
        )

        total_size = 0
        total_files = 0
        max_atime = 0.0
        max_mtime = 0.0
        dev_markers: List[str] = []
        local_file_batch = 0
        local_byte_batch = 0

        try:
            with os.scandir(dir_path) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        st = entry.stat(follow_symlinks=False)
                        if getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                            continue

                        ename = entry.name
                        if _is_dev_project_marker(ename) and ename not in dev_markers:
                            dev_markers.append(ename)

                        if entry.is_file(follow_symlinks=False):
                            fsize = st.st_size
                            total_size += fsize
                            total_files += 1
                            local_file_batch += 1
                            local_byte_batch += fsize
                            if st.st_atime > max_atime:
                                max_atime = st.st_atime
                            if st.st_mtime > max_mtime:
                                max_mtime = st.st_mtime

                            is_giant = fsize >= self.GIANT_THRESHOLD_BYTES
                            if depth < self.MAX_TREE_DEPTH or is_giant:
                                f_ai_label = ai_game_label or (_match_ai_game_protection(entry.path) or "")
                                fnode = FSNode(
                                    name=ename,
                                    path=entry.path,
                                    is_dir=False,
                                    size_bytes=fsize,
                                    file_count=1,
                                    last_accessed=st.st_atime,
                                    last_modified=st.st_mtime,
                                    ai_games_protected=bool(f_ai_label),
                                    ai_games_label=f_ai_label,
                                    system_protected=is_sys,
                                    category=_classify_item(ename, entry.path, False, False, bool(f_ai_label), is_sys),
                                )
                                if depth < self.MAX_TREE_DEPTH:
                                    node.children[ename] = fnode
                                    local_index[_normalize_path(entry.path).lower()] = fnode
                                if is_giant:
                                    giants_out.append(fnode)

                        elif entry.is_dir(follow_symlinks=False):
                            if depth < self.MAX_TREE_DEPTH:
                                child = self._scan_subtree(
                                    entry.path, ename, depth + 1, job, giants_out, local_index
                                )
                                node.children[ename] = child
                                total_size += child.size_bytes
                                total_files += child.file_count
                                if child.last_accessed > max_atime:
                                    max_atime = child.last_accessed
                                if child.last_modified > max_mtime:
                                    max_mtime = child.last_modified
                            else:
                                sub_sz, sub_fc, sub_at, sub_mt, sub_dev = self._fast_deep_sum(
                                    entry.path, job, giants_out, is_sys, ai_game_label
                                )
                                total_size += sub_sz
                                total_files += sub_fc
                                if sub_at > max_atime:
                                    max_atime = sub_at
                                if sub_mt > max_mtime:
                                    max_mtime = sub_mt
                                if sub_dev and not dev_markers:
                                    dev_markers.extend(sub_dev[:2])
                    except OSError:
                        continue
        except OSError:
            pass

        if local_file_batch > 0 or local_byte_batch > 0:
            job.add_progress(local_file_batch, 1, local_byte_batch, dir_path if depth <= 2 else "")
        else:
            job.add_progress(0, 1, 0)

        node.size_bytes = total_size
        node.file_count = total_files
        node.last_accessed = max_atime
        node.last_modified = max_mtime
        node.dev_markers = dev_markers
        node.dev_shield = bool(dev_markers)
        node.category = _classify_item(name, dir_path, True, node.dev_shield, node.ai_games_protected, is_sys)
        local_index[_normalize_path(dir_path).lower()] = node
        return node

    def _fast_deep_sum(
        self,
        start_dir: str,
        job: ScanJob,
        giants_out: List[FSNode],
        parent_sys: bool,
        parent_ai_label: str,
    ) -> Tuple[int, int, float, float, List[str]]:
        total_size = 0
        total_files = 0
        max_atime = 0.0
        max_mtime = 0.0
        dev_markers: List[str] = []
        stack = [start_dir]
        batch_files = 0
        batch_dirs = 0
        batch_bytes = 0

        while stack:
            cur = stack.pop()
            batch_dirs += 1
            cur_ai_label = parent_ai_label or (_match_ai_game_protection(cur) or "")
            try:
                with os.scandir(cur) as it:
                    for entry in it:
                        try:
                            if entry.is_symlink():
                                continue
                            st = entry.stat(follow_symlinks=False)
                            if getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                                continue
                            ename = entry.name
                            if _is_dev_project_marker(ename) and len(dev_markers) < 3 and ename not in dev_markers:
                                dev_markers.append(ename)
                            if entry.is_file(follow_symlinks=False):
                                fsize = st.st_size
                                total_size += fsize
                                total_files += 1
                                batch_files += 1
                                batch_bytes += fsize
                                if st.st_atime > max_atime:
                                    max_atime = st.st_atime
                                if st.st_mtime > max_mtime:
                                    max_mtime = st.st_mtime
                                if fsize >= self.GIANT_THRESHOLD_BYTES:
                                    giants_out.append(
                                        FSNode(
                                            name=ename,
                                            path=entry.path,
                                            is_dir=False,
                                            size_bytes=fsize,
                                            file_count=1,
                                            last_accessed=st.st_atime,
                                            last_modified=st.st_mtime,
                                            ai_games_protected=bool(cur_ai_label),
                                            ai_games_label=cur_ai_label,
                                            system_protected=parent_sys,
                                            category=_classify_item(ename, entry.path, False, False, bool(cur_ai_label), parent_sys),
                                        )
                                    )
                            elif entry.is_dir(follow_symlinks=False):
                                stack.append(entry.path)
                        except OSError:
                            continue
            except OSError:
                continue

            if batch_files >= 800 or batch_dirs >= 150:
                job.add_progress(batch_files, batch_dirs, batch_bytes)
                batch_files = 0
                batch_dirs = 0
                batch_bytes = 0

        if batch_files or batch_dirs or batch_bytes:
            job.add_progress(batch_files, batch_dirs, batch_bytes)

        return total_size, total_files, max_atime, max_mtime, dev_markers

    def _run_scan_job(self, job: ScanJob) -> None:
        try:
            root_path = job.root_path
            root_name = os.path.basename(root_path.rstrip("\\")) or root_path
            root_ai_label = _match_ai_game_protection(root_path) or ""
            root_node = FSNode(
                name=root_name,
                path=root_path,
                is_dir=True,
                ai_games_protected=bool(root_ai_label),
                ai_games_label=root_ai_label,
            )
            all_giants: List[FSNode] = []
            local_index: Dict[str, FSNode] = {}
            dev_markers: List[str] = []

            top_dirs: List[Tuple[str, str]] = []
            try:
                with os.scandir(root_path) as it:
                    for entry in it:
                        try:
                            if entry.is_symlink():
                                continue
                            st = entry.stat(follow_symlinks=False)
                            if getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                                continue
                            ename = entry.name
                            if _is_dev_project_marker(ename):
                                dev_markers.append(ename)
                            if entry.is_file(follow_symlinks=False):
                                f_ai_label = root_ai_label or (_match_ai_game_protection(entry.path) or "")
                                fnode = FSNode(
                                    name=ename,
                                    path=entry.path,
                                    is_dir=False,
                                    size_bytes=st.st_size,
                                    file_count=1,
                                    last_accessed=st.st_atime,
                                    last_modified=st.st_mtime,
                                    ai_games_protected=bool(f_ai_label),
                                    ai_games_label=f_ai_label,
                                    category=_classify_item(ename, entry.path, False, False, bool(f_ai_label), False),
                                )
                                root_node.children[ename] = fnode
                                root_node.size_bytes += st.st_size
                                root_node.file_count += 1
                                root_node.last_accessed = max(root_node.last_accessed, st.st_atime)
                                root_node.last_modified = max(root_node.last_modified, st.st_mtime)
                                local_index[_normalize_path(entry.path).lower()] = fnode
                                if st.st_size >= self.GIANT_THRESHOLD_BYTES:
                                    all_giants.append(fnode)
                                job.add_progress(1, 0, st.st_size)
                            elif entry.is_dir(follow_symlinks=False):
                                top_dirs.append((entry.path, ename))
                        except OSError:
                            continue
            except OSError as exc:
                raise RuntimeError(f"Sem permissão para ler {root_path}: {exc}") from exc

            futures = []
            for dpath, dname in top_dirs:
                sub_giants: List[FSNode] = []
                sub_index: Dict[str, FSNode] = {}
                fut = self._executor.submit(
                    self._scan_subtree, dpath, dname, 1, job, sub_giants, sub_index
                )
                futures.append((fut, sub_giants, sub_index))

            for fut, sub_giants, sub_index in futures:
                try:
                    child = fut.result()
                    root_node.children[child.name] = child
                    root_node.size_bytes += child.size_bytes
                    root_node.file_count += child.file_count
                    root_node.last_accessed = max(root_node.last_accessed, child.last_accessed)
                    root_node.last_modified = max(root_node.last_modified, child.last_modified)
                    all_giants.extend(sub_giants)
                    local_index.update(sub_index)
                except Exception:
                    continue

            root_node.dev_markers = dev_markers
            root_node.dev_shield = bool(dev_markers)
            root_node.category = _classify_item(
                root_name, root_path, True, root_node.dev_shield, root_node.ai_games_protected, False
            )

            root_key = root_path.lower()
            local_index[root_key] = root_node
            all_giants.sort(key=lambda n: n.size_bytes, reverse=True)

            with self._lock:
                self._root_caches[root_key] = root_node
                self._node_index.update(local_index)
                self._giant_files[root_key] = all_giants

            job.status = "done"
            job.finished_at = time.time()
        except Exception as exc:
            job.status = "error"
            job.error = str(exc)
            job.finished_at = time.time()

    def _collect_forgotten(self, root_node: FSNode, days: int, min_bytes: int, now_ts: float) -> List[FSNode]:
        cutoff_sec = days * 86400
        results: List[FSNode] = []

        def _walk(node: FSNode, depth: int) -> None:
            if node.size_bytes < min_bytes:
                return
            eff_ts = max(node.last_accessed, node.last_modified)
            age = (now_ts - eff_ts) if eff_ts > 0 else 0
            if depth >= 1 and age >= cutoff_sec:
                results.append(node)
                return
            if node.is_dir:
                for child in node.children.values():
                    _walk(child, depth + 1)

        _walk(root_node, 0)
        results.sort(key=lambda n: n.size_bytes, reverse=True)
        return results[:60]

    def _collect_dev_projects(self, root_node: FSNode) -> List[FSNode]:
        results: List[FSNode] = []

        def _walk(node: FSNode, depth: int) -> None:
            if depth >= 1 and node.dev_shield:
                results.append(node)
                return
            if node.is_dir:
                for child in node.children.values():
                    _walk(child, depth + 1)

        _walk(root_node, 0)
        results.sort(key=lambda n: n.size_bytes, reverse=True)
        return results[:60]

    def _collect_ai_games(self, root_node: FSNode) -> List[FSNode]:
        results: List[FSNode] = []

        def _walk(node: FSNode, depth: int) -> None:
            if depth >= 1 and (node.ai_games_protected or node.category == "Modelos IA / Jogos"):
                results.append(node)
                return
            if node.is_dir:
                for child in node.children.values():
                    _walk(child, depth + 1)

        _walk(root_node, 0)
        results.sort(key=lambda n: n.size_bytes, reverse=True)
        return results[:60]

    def get_bubbles_for_path(
        self,
        target_path: str,
        filter_mode: str = "all",
        forgotten_days: int = 30,
        min_giant_gb: float = 1.0,
        max_bubbles: int = 55,
    ) -> Dict[str, Any]:
        norm = _normalize_path(target_path)
        key = norm.lower()
        now_ts = time.time()

        with self._lock:
            node = self._node_index.get(key)
            if node is None or (node.is_dir and not node.children and node.file_count > 0):
                return {"cached": False, "path": norm, "items": []}

            giants_source: List[FSNode] = []
            for rkey, glist in self._giant_files.items():
                if key.startswith(rkey.rstrip("\\")) or key == rkey:
                    giants_source = [
                        g for g in glist if _normalize_path(g.path).lower().startswith(key.rstrip("\\"))
                    ]
                    break

            if filter_mode == "giants":
                min_b = int(min_giant_gb * (1024 ** 3))
                filtered = [g for g in giants_source if g.size_bytes >= min_b][:max_bubbles]
                items = [n.to_bubble_dict(now_ts) for n in filtered]
            elif filter_mode == "forgotten":
                forgotten_nodes = self._collect_forgotten(
                    node, days=forgotten_days, min_bytes=self.FORGOTTEN_MIN_BYTES, now_ts=now_ts
                )
                items = []
                for n in forgotten_nodes[:max_bubbles]:
                    d = n.to_bubble_dict(now_ts)
                    d["is_forgotten"] = True
                    items.append(d)
            elif filter_mode == "dev":
                dev_nodes = self._collect_dev_projects(node)
                items = [n.to_bubble_dict(now_ts) for n in dev_nodes[:max_bubbles]]
            elif filter_mode == "ai_games":
                ag_nodes = self._collect_ai_games(node)
                items = [n.to_bubble_dict(now_ts) for n in ag_nodes[:max_bubbles]]
            else:
                children = sorted(node.children.values(), key=lambda c: c.size_bytes, reverse=True)
                non_empty = [c for c in children if c.size_bytes > 0]
                visible = non_empty[:max_bubbles]
                items = []
                cutoff_sec = forgotten_days * 86400
                for c in visible:
                    d = c.to_bubble_dict(now_ts)
                    eff_ts = max(c.last_accessed, c.last_modified)
                    d["is_forgotten"] = bool(
                        c.size_bytes >= self.FORGOTTEN_MIN_BYTES
                        and eff_ts > 0
                        and (now_ts - eff_ts) >= cutoff_sec
                        and not c.ai_games_protected
                        and not c.dev_shield
                    )
                    items.append(d)

                if len(non_empty) > max_bubbles:
                    rem = non_empty[max_bubbles:]
                    rem_size = sum(r.size_bytes for r in rem)
                    rem_files = sum(r.file_count for r in rem)
                    if rem_size > 0:
                        items.append(
                            {
                                "name": f"Outros ({len(rem)} itens)",
                                "path": norm,
                                "is_dir": False,
                                "is_aggregate": True,
                                "size_bytes": rem_size,
                                "size_gb": round(rem_size / (1024 ** 3), 2),
                                "size_mb": round(rem_size / (1024 ** 2), 1),
                                "file_count": rem_files,
                                "last_accessed_ts": node.last_accessed,
                                "last_accessed_str": "Agregado",
                                "days_since_access": 0,
                                "dev_shield": False,
                                "dev_markers": [],
                                "ai_games_protected": False,
                                "ai_games_label": "",
                                "system_protected": False,
                                "category": "Outros",
                                "has_children": False,
                                "is_forgotten": False,
                            }
                        )

            return {
                "cached": True,
                "path": node.path,
                "name": node.name,
                "total_bytes": node.size_bytes,
                "total_gb": round(node.size_bytes / (1024 ** 3), 2),
                "total_files": node.file_count,
                "filter_mode": filter_mode,
                "forgotten_days": forgotten_days,
                "giants_count": len(giants_source),
                "items": items,
            }

    def remove_from_cache_after_delete(self, deleted_path: str) -> int:
        norm = _normalize_path(deleted_path)
        key = norm.lower()
        freed_bytes = 0
        removed_files = 0

        with self._lock:
            target_node = self._node_index.pop(key, None)
            if target_node is not None:
                freed_bytes = target_node.size_bytes
                removed_files = target_node.file_count

            prefix = key.rstrip("\\") + "\\"
            stale_keys = [k for k in self._node_index if k.startswith(prefix)]
            for sk in stale_keys:
                self._node_index.pop(sk, None)

            for rkey, glist in self._giant_files.items():
                self._giant_files[rkey] = [
                    g for g in glist
                    if _normalize_path(g.path).lower() != key
                    and not _normalize_path(g.path).lower().startswith(prefix)
                ]

            parent_path = _normalize_path(os.path.dirname(norm.rstrip("\\")))
            child_name = os.path.basename(norm.rstrip("\\"))
            parent_node = self._node_index.get(parent_path.lower())
            if parent_node is not None:
                popped = parent_node.children.pop(child_name, None)
                if popped is not None and freed_bytes == 0:
                    freed_bytes = popped.size_bytes
                    removed_files = popped.file_count

            cur = parent_path
            visited: Set[str] = set()
            while cur and cur.lower() not in visited:
                cur_key = cur.lower()
                visited.add(cur_key)
                anc = self._node_index.get(cur_key)
                if anc is not None:
                    anc.size_bytes = max(0, anc.size_bytes - freed_bytes)
                    anc.file_count = max(0, anc.file_count - removed_files)
                nxt = _normalize_path(os.path.dirname(cur.rstrip("\\")))
                if nxt.lower() == cur_key:
                    break
                cur = nxt

        return freed_bytes


radar_engine = StorageRadarEngine()


class DeletionHistoryManager:
    """Persists recent deletions in history_log.json using fixed-size deque(maxlen=60)."""

    MAX_ENTRIES = 60

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self.items: Deque[Dict[str, Any]] = deque(self._load(), maxlen=self.MAX_ENTRIES)

    def _load(self) -> List[Dict[str, Any]]:
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    return raw[: self.MAX_ENTRIES]
            except Exception:
                pass
        return []

    def _save_unlocked(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(list(self.items), indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def record(
        self,
        *,
        path: str,
        is_dir: bool,
        size_bytes: int,
        method: str,
        source: str,
    ) -> Dict[str, Any]:
        norm = _normalize_path(path)
        name = os.path.basename(norm.rstrip("\\")) or norm
        parent = _normalize_path(os.path.dirname(norm.rstrip("\\")))
        gb = size_bytes / (1024 ** 3)
        size_str = f"{gb:.2f} GB" if gb >= 1 else f"{(size_bytes / (1024 ** 2)):.1f} MB"
        entry = {
            "id": uuid.uuid4().hex[:10],
            "timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            "name": name,
            "path": norm,
            "parent_path": parent,
            "is_dir": is_dir,
            "size_bytes": size_bytes,
            "size_str": size_str,
            "method": method,  # "recycle_bin" | "permanent"
            "source": source,
            "restored": False,
        }
        with self._lock:
            self.items.appendleft(entry)
            self._save_unlocked()
        return entry

    def record_move(
        self,
        *,
        original_path: str,
        dest_path: str,
        size_bytes: int,
        is_junction: bool,
        kind: str = "junction_move",
        source: str = "advisor",
    ) -> Dict[str, Any]:
        norm_orig = _normalize_path(original_path)
        norm_dest = _normalize_path(dest_path)
        name = os.path.basename(norm_orig.rstrip("\\")) or norm_orig
        parent = _normalize_path(os.path.dirname(norm_orig.rstrip("\\")))
        gb = size_bytes / (1024 ** 3)
        size_str = f"{gb:.2f} GB" if gb >= 1 else f"{(size_bytes / (1024 ** 2)):.1f} MB"
        entry = {
            "id": uuid.uuid4().hex[:10],
            "timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            "name": name,
            "path": norm_orig,
            "dest_path": norm_dest,
            "parent_path": parent,
            "is_dir": os.path.isdir(norm_dest),
            "is_junction": bool(is_junction),
            "size_bytes": size_bytes,
            "size_str": size_str,
            "method": "move_junction" if is_junction else "move_standard",
            "kind": kind,
            "source": source,
            "restored": False,
        }
        with self._lock:
            self.items.appendleft(entry)
            self._save_unlocked()
        return entry

    def get_entry(self, entry_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            for item in self.items:
                if item.get("id") == entry_id:
                    return dict(item)
        return None

    def get_summary(self) -> Dict[str, Any]:
        rb_bytes, rb_items = query_recycle_bin_size()
        with self._lock:
            items_list = list(self.items)
            restorable = [
                i for i in items_list
                if i.get("method") in ("recycle_bin", "move_junction") and not i.get("restored")
            ]
            junction_moves = [
                i for i in items_list
                if i.get("method") == "move_junction" and not i.get("restored")
            ]
            return {
                "items": items_list[:40],
                "latest_restorable": restorable[0] if restorable else None,
                "latest_junction_move": junction_moves[0] if junction_moves else None,
                "restorable_count": len(restorable),
                "junction_count": len(junction_moves),
                "recycle_bin_bytes": rb_bytes,
                "recycle_bin_gb": round(rb_bytes / (1024 ** 3), 2),
                "recycle_bin_items": rb_items,
            }

    def mark_restored(self, entry_id: str) -> None:
        with self._lock:
            for item in self.items:
                if item.get("id") == entry_id:
                    item["restored"] = True
                    break
            self._save_unlocked()


history_mgr = DeletionHistoryManager(HISTORY_LOG_PATH)


def open_windows_recycle_bin() -> None:
    subprocess.Popen(["explorer", "shell:RecycleBinFolder"])


def restore_last_deleted_from_recycle_bin(entry_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Reverts the most recent undoable action in history_log.json:
    - If it is a Directory Junction move (method == "move_junction"), reverts the Junction back to C:
      if enough space exists.
    - If it is a Recycle Bin deletion, restores directly via Shell.Application COM (NameSpace(10)),
      or opens the Windows Recycle Bin for manual restore.
    """
    if entry_id:
        latest = history_mgr.get_entry(entry_id)
    else:
        summary = history_mgr.get_summary()
        latest = summary.get("latest_restorable")

    if not latest:
        open_windows_recycle_bin()
        return {
            "ok": True,
            "restored": False,
            "opened_recycle_bin": True,
            "message": "Lixeira do Windows aberta para restauração manual.",
            "history": history_mgr.get_summary(),
        }

    # Handle NTFS Directory Junction revert back to SSD C:
    if latest.get("method") == "move_junction" and latest.get("dest_path"):
        jres = revert_junction_move(latest["path"], latest["dest_path"])
        history_mgr.mark_restored(latest["id"])
        jres["opened_recycle_bin"] = False
        jres["name"] = latest["name"]
        jres["history"] = history_mgr.get_summary()
        return jres

    orig_path = latest["path"]
    orig_parent = latest["parent_path"].rstrip("\\")
    orig_name = latest["name"]

    orig_stem = os.path.splitext(orig_name)[0]
    ps_script = (
        "$ErrorActionPreference = 'SilentlyContinue'; "
        "$shell = New-Object -ComObject Shell.Application; "
        "$rb = $shell.NameSpace(10); "
        f"$targetName = '{orig_name.replace(chr(39), chr(39)*2)}'; "
        f"$targetStem = '{orig_stem.replace(chr(39), chr(39)*2)}'; "
        f"$targetParent = '{orig_parent.replace(chr(39), chr(39)*2)}'; "
        "$found = $false; "
        "foreach ($item in $rb.Items()) { "
        "  $itemName = $rb.GetDetailsOf($item, 0); "
        "  $itemOrigLoc = $rb.GetDetailsOf($item, 1).TrimEnd('\\'); "
        "  if (($itemName -ieq $targetName -or $itemName -ieq $targetStem -or $item.Name -ieq $targetName -or $item.Name -ieq $targetStem) -and ($itemOrigLoc -ieq $targetParent)) { "
        "    $item.InvokeVerb('undelete'); "
        "    $verb = $item.Verbs() | Where-Object { $_.Name -match 'Restaurar|Restore' } | Select-Object -First 1; "
        "    if ($verb) { $verb.DoIt() }; "
        "    $found = $true; break "
        "  } "
        "} "
        "if ($found) { Write-Output 'RESTORED' } else { Write-Output 'NOT_FOUND' }"
    )
    code, out, _ = _run_hidden(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        timeout=12,
    )
    time.sleep(0.45)

    if ("RESTORED" in out) or os.path.exists(orig_path):
        history_mgr.mark_restored(latest["id"])
        return {
            "ok": True,
            "restored": True,
            "opened_recycle_bin": False,
            "name": orig_name,
            "path": orig_path,
            "message": f"↩️ '{orig_name}' restaurado com sucesso para {orig_parent}!",
            "history": history_mgr.get_summary(),
        }

    open_windows_recycle_bin()
    return {
        "ok": True,
        "restored": False,
        "opened_recycle_bin": True,
        "name": orig_name,
        "path": orig_path,
        "message": f"Lixeira aberta — localize '{orig_name}' para restaurar manualmente.",
        "history": history_mgr.get_summary(),
    }


def _handle_remove_readonly(func: Any, path: str, _exc_info: Any) -> None:
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def delete_path_permanently(
    target_path: str,
    use_trash: bool = True,
    source: str = "radar",
) -> Dict[str, Any]:
    norm = _normalize_path(target_path)
    lower = norm.lower().rstrip("\\")

    if (norm.lower() in CRITICAL_NO_DELETE_PATHS) or (lower in CRITICAL_NO_DELETE_PATHS):
        raise PermissionError(f"Proteção Crítica: '{norm}' é uma raiz ou diretório essencial do sistema e não pode ser excluído.")

    gamer_shield = is_gamer_saves_protected(norm)
    if gamer_shield:
        raise PermissionError(f"BLOQUEADO pela Blindagem Gamer & Saves ({gamer_shield}): '{norm}' não pode ser excluído.")

    ai_game_shield = _match_ai_game_protection(norm)
    if ai_game_shield:
        raise PermissionError(f"BLOQUEADO pela Blindagem IA/Jogos ({ai_game_shield}): '{norm}' não pode ser excluído.")

    if not os.path.exists(norm):
        radar_engine.remove_from_cache_after_delete(norm)
        return {"deleted": True, "path": norm, "freed_bytes": 0, "method": "none", "message": "Item já não existia no disco."}

    was_dir = os.path.isdir(norm) and not os.path.islink(norm)
    size_before = 0
    if not was_dir:
        try:
            size_before = os.path.getsize(norm)
        except OSError:
            size_before = 0

    method_used = "permanent"
    if use_trash:
        if send2trash is None:
            return {
                "deleted": False,
                "partial": False,
                "path": norm,
                "method": "aborted",
                "freed_bytes": 0,
                "freed_gb": 0.0,
                "freed_mb": 0.0,
                "message": "Exclusão abortada por segurança: send2trash indisponível (nenhum arquivo foi apagado permanentemente).",
            }
        try:
            send2trash(norm)
            method_used = "recycle_bin"
        except Exception as exc:
            return {
                "deleted": False,
                "partial": False,
                "path": norm,
                "method": "aborted",
                "freed_bytes": 0,
                "freed_gb": 0.0,
                "freed_mb": 0.0,
                "message": f"Exclusão abortada por segurança: Lixeira rejeitou o item ({exc}). Nenhum arquivo foi apagado permanentemente.",
            }
    else:
        if was_dir:
            shutil.rmtree(norm, onerror=_handle_remove_readonly)
        else:
            try:
                os.chmod(norm, stat.S_IWRITE)
            except OSError:
                pass
            os.unlink(norm)

    cached_freed = radar_engine.remove_from_cache_after_delete(norm)
    duplicate_scanner.remove_deleted_file(norm)
    advisor_freed = advisor_engine.remove_deleted_path(norm)
    freed = max(cached_freed, advisor_freed, size_before)
    still_exists = os.path.exists(norm)

    if not still_exists:
        history_mgr.record(
            path=norm,
            is_dir=was_dir,
            size_bytes=freed,
            method=method_used,
            source=source,
        )

    return {
        "deleted": not still_exists,
        "partial": still_exists,
        "path": norm,
        "method": method_used,
        "freed_bytes": freed,
        "freed_gb": round(freed / (1024 ** 3), 3),
        "freed_mb": round(freed / (1024 ** 2), 2),
        "message": (
            "Enviado para a Lixeira com segurança (recuperável via Desfazer)."
            if (not still_exists and method_used == "recycle_bin")
            else "Excluído permanentemente com sucesso."
            if not still_exists
            else "Exclusão parcial: alguns arquivos estão bloqueados em uso pelo Windows."
        ),
    }


# =============================================================================
# FASTAPI APPLICATION & REST ENDPOINTS
# =============================================================================

app = FastAPI(title="AeroDisk Radar", version="3.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

psutil.cpu_percent(interval=None)
APP_BOOT_TIME = psutil.boot_time()


class DarGeralRequest(BaseModel):
    clean_processes: bool = True
    clean_ram: bool = True
    purge_standby_list: bool = True
    clean_junk: bool = True
    clean_dev_orphan_caches: bool = False
    enable_turbo: bool = False
    dry_run: bool = False
    confirmed_process_pids: Optional[List[int]] = None
    skip_process_confirmation: bool = False


class AdvancedCleanRunRequest(BaseModel):
    selected_ids: List[str] = Field(..., min_length=1)
    dry_run: bool = False


class MoveWslRequest(BaseModel):
    distro: str = Field(..., min_length=1, max_length=120)


class WeeklyScheduleRequest(BaseModel):
    enabled: bool


class RamAutoPilotRequest(BaseModel):
    enabled: bool
    threshold_percent: float = Field(85.0, ge=60.0, le=95.0)


class StartupToggleRequest(BaseModel):
    name: str
    scope: str = Field(..., pattern="^(HKCU|HKLM)$")
    enabled: bool


class TurboRequest(BaseModel):
    enabled: bool


class WhitelistAddRequest(BaseModel):
    exe_name: str = Field(..., min_length=1, max_length=128)


class ScanRequest(BaseModel):
    path: str
    force_rescan: bool = False


class PathActionRequest(BaseModel):
    path: str
    use_trash: bool = True


@app.get("/api/health")
def api_health() -> Dict[str, Any]:
    return {"status": "ok", "app": "AeroDisk Radar", "version": "3.0.0", "is_admin": is_admin()}


def _get_cached_drives(ttl: float = 60.0) -> List[Dict[str, Any]]:
    now = time.time()
    cached = _DRIVES_CACHE.get("data")
    if cached is not None and (now - float(_DRIVES_CACHE.get("ts", 0.0))) < ttl:
        return cached
    drives = get_system_drives()
    _DRIVES_CACHE["ts"] = now
    _DRIVES_CACHE["data"] = drives
    return drives


def _get_cached_active_downloads(ttl: float = 300.0) -> List[Dict[str, Any]]:
    now = time.time()
    cached = _DOWNLOADS_CACHE.get("data")
    if cached is not None and (now - float(_DOWNLOADS_CACHE.get("ts", 0.0))) < ttl:
        return cached
    dls = detect_active_downloads()
    _DOWNLOADS_CACHE["ts"] = now
    _DOWNLOADS_CACHE["data"] = dls
    return dls


@app.get("/api/telemetry")
def api_telemetry(mode: str = Query("full", pattern="^(full|light)$")) -> Dict[str, Any]:
    now = time.time()
    is_light = mode == "light" or _APP_IN_BACKGROUND
    cpu_pct = round(psutil.cpu_percent(interval=None), 1)
    vm = psutil.virtual_memory()
    freq = None if is_light else psutil.cpu_freq()

    # Zero idle subprocesses & zero fast disk/downloads scanning in background:
    drives = _get_cached_drives(ttl=300.0 if is_light else 60.0)
    turbo = get_turbo_status(cache_ttl=120.0 if is_light else 30.0)
    active_downloads = _get_cached_active_downloads(ttl=600.0 if is_light else 300.0)

    # Lightweight O(1) peak threshold check (internally throttled to >= 5s; zero disk write unless sustained peak)
    try:
        peak_history_recorder.sample(cpu_pct=cpu_pct, ram_pct=round(vm.percent, 1))
    except Exception:
        pass

    _TELEMETRY_HISTORY.append(
        {
            "ts": int(now),
            "cpu": cpu_pct,
            "ram_pct": round(vm.percent, 1),
            "ram_avail_gb": round(vm.available / (1024 ** 3), 2),
        }
    )

    return {
        "mode": "light" if is_light else "full",
        "background": _APP_IN_BACKGROUND,
        "cpu": {
            "percent": cpu_pct,
            "cores_physical": psutil.cpu_count(logical=False) or 1,
            "cores_logical": psutil.cpu_count(logical=True) or 1,
            "freq_ghz": round((freq.current / 1000.0), 2) if freq and freq.current else 0.0,
        },
        "ram": {
            "percent": round(vm.percent, 1),
            "used_gb": round(vm.used / (1024 ** 3), 2),
            "total_gb": round(vm.total / (1024 ** 3), 2),
            "available_gb": round(vm.available / (1024 ** 3), 2),
        },
        "disks": drives,
        "process_count": len(psutil.pids()),
        "uptime_seconds": int(now - APP_BOOT_TIME),
        "is_admin": is_admin(),
        "turbo": turbo,
        "ram_autopilot": ram_watchdog.get_status(),
        "active_downloads": active_downloads,
    }


def capture_system_metrics_snapshot(vm_override: Optional[Any] = None) -> Dict[str, Any]:
    """Captures persistent Before/After telemetry: SSD C: free, Available RAM, Boot Time, Enabled Startup Apps."""
    c_usage = psutil.disk_usage("C:\\")
    vm = vm_override if vm_override is not None else psutil.virtual_memory()
    boot_info = get_last_boot_info()
    startup_info = list_startup_items()
    return {
        "timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "ssd_c_free_gb": round(c_usage.free / (1024 ** 3), 2),
        "ssd_c_free_percent": round((c_usage.free / c_usage.total) * 100.0, 1) if c_usage.total else 0.0,
        "ram_available_gb": round(vm.available / (1024 ** 3), 2),
        "ram_percent": round(vm.percent, 1),
        "last_boot_str": boot_info.get("last_boot_str", "--"),
        "uptime_minutes": boot_info.get("uptime_minutes", 0.0),
        "startup_enabled_count": int(startup_info.get("enabled_count", 0)),
    }


def get_before_after_metrics(
    update_current: bool = True,
    vm_override: Optional[Any] = None,
) -> Dict[str, Any]:
    mc = config_mgr.data.setdefault("metrics_comparison", {})
    current = capture_system_metrics_snapshot(vm_override=vm_override)
    if not mc.get("baseline"):
        mc["baseline"] = dict(current)
        mc["latest"] = dict(current)
        config_mgr.save()
    elif update_current:
        mc["latest"] = dict(current)
        config_mgr.save()

    baseline = mc["baseline"]
    last_clean = config_mgr.data.get("last_clean") or {}
    return {
        "baseline": baseline,
        "current": current,
        "deltas": {
            "ssd_c_free_gb": round(current["ssd_c_free_gb"] - float(baseline.get("ssd_c_free_gb", current["ssd_c_free_gb"])), 2),
            "ram_available_gb": round(current["ram_available_gb"] - float(baseline.get("ram_available_gb", current["ram_available_gb"])), 2),
            "startup_enabled_count": current["startup_enabled_count"] - int(baseline.get("startup_enabled_count", current["startup_enabled_count"])),
        },
        "last_restore_point": {
            "created": bool(last_clean.get("restore_point_created", False)),
            "name": last_clean.get("restore_point_name") or "AeroDisk Radar Backup",
            "timestamp": last_clean.get("timestamp"),
        },
        "weekly_schedule": get_weekly_schedule_status(),
    }


@app.post("/api/clean/dar-geral")
def api_dar_geral(req: DarGeralRequest) -> Dict[str, Any]:
    started = time.time()
    ram_before = psutil.virtual_memory()
    ram_avail_before_gb = round(ram_before.available / (1024 ** 3), 2)

    # -------------------------------------------------------------------------
    # MODE A: DRY-RUN SIMULATION (Zero changes to disk, processes, or power plan)
    # -------------------------------------------------------------------------
    if req.dry_run:
        proc_scan = (
            get_idle_background_process_candidates()
            if req.clean_processes
            else {"candidates": [], "estimated_ram_bytes": 0, "active_downloads_detected": detect_active_downloads(), "visible_windows_protected": len(get_visible_window_pids())}
        )
        junk_preview = (
            preview_system_junk_dry_run()
            if req.clean_junk
            else {"total_bytes_freed": 0, "total_gb_freed": 0.0, "total_mb_freed": 0.0, "total_files_removed": 0, "breakdown": []}
        )
        if req.clean_dev_orphan_caches:
            dev_preview = inspect_orphan_dev_caches_dry_run()
            junk_preview["total_bytes_freed"] += dev_preview["total_bytes_freed"]
            junk_preview["total_gb_freed"] = round(junk_preview["total_bytes_freed"] / (1024 ** 3), 3)
            junk_preview["total_mb_freed"] = round(junk_preview["total_bytes_freed"] / (1024 ** 2), 2)
            junk_preview["breakdown"].extend(dev_preview["breakdown"])

        est_ram_bytes = proc_scan["estimated_ram_bytes"]
        junk_preview["breakdown"].sort(key=lambda x: x.get("bytes_freed", 0), reverse=True)
        elapsed = round(time.time() - started, 2)
        return {
            "dry_run": True,
            "needs_process_confirmation": False,
            "timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            "elapsed_seconds": elapsed,
            "candidate_processes": proc_scan["candidates"],
            "processes_closed_count": len(proc_scan["candidates"]),
            "processes_closed": proc_scan["candidates"],
            "visible_windows_protected": proc_scan["visible_windows_protected"],
            "active_downloads_detected": proc_scan["active_downloads_detected"],
            "ram_trimmed_processes": 0,
            "top_trimmed_processes": [],
            "standby_list": {
                "executed": False,
                "message": (
                    "Simulação (Dry-Run): Standby List seria purgada via NtSetSystemInformation."
                    if req.purge_standby_list
                    else "Limpeza da Standby List desativada."
                ),
            },
            "ram_freed_bytes": est_ram_bytes,
            "ram_freed_gb": round(est_ram_bytes / (1024 ** 3), 2),
            "ram_freed_mb": round(est_ram_bytes / (1024 ** 2), 1),
            "ram_available_delta_gb": round(est_ram_bytes / (1024 ** 3), 2),
            "working_set_reduced_bytes": 0,
            "working_set_reduced_mb": 0.0,
            "working_set_reduced_gb": 0.0,
            "ram_before_percent": round(ram_before.percent, 1),
            "ram_after_percent": round(ram_before.percent, 1),
            "ram_available_before_gb": ram_avail_before_gb,
            "ram_available_after_gb": ram_avail_before_gb,
            "junk_removed_bytes": junk_preview["total_bytes_freed"],
            "junk_removed_gb": round(junk_preview["total_bytes_freed"] / (1024 ** 3), 2),
            "junk_removed_mb": round(junk_preview["total_bytes_freed"] / (1024 ** 2), 1),
            "junk_files_removed": junk_preview["total_files_removed"],
            "junk_breakdown": junk_preview["breakdown"],
            "restore_point": {
                "created": False,
                "status": "simulated",
                "message": "Simulação (Dry-Run): Ponto de Restauração seria criado antes da limpeza real.",
            },
            "turbo": get_turbo_status(),
        }

    # -------------------------------------------------------------------------
    # MODE B: USER CONFIRMATION FOR NON-WHITELISTED BACKGROUND PROCESSES
    # -------------------------------------------------------------------------
    if req.clean_processes and req.confirmed_process_pids is None and not req.skip_process_confirmation:
        proc_scan = get_idle_background_process_candidates()
        if proc_scan["candidates"]:
            return {
                "dry_run": False,
                "needs_process_confirmation": True,
                "candidate_processes": proc_scan["candidates"],
                "visible_windows_protected": proc_scan["visible_windows_protected"],
                "active_downloads_detected": proc_scan["active_downloads_detected"],
                "message": f"{len(proc_scan['candidates'])} processo(s) em segundo plano fora da whitelist detectado(s). Confirme quais encerrar.",
            }

    # -------------------------------------------------------------------------
    # MODE C: REAL EXECUTION (WITH AUTOMATIC NON-BLOCKING RESTORE POINT)
    # -------------------------------------------------------------------------
    # Ensure baseline exists before cleaning
    if not config_mgr.data.get("metrics_comparison", {}).get("baseline"):
        get_before_after_metrics(update_current=False)

    restore_point = create_restore_point_safe("AeroDisk Radar Backup")

    # Unified single real system memory snapshot immediately BEFORE cleanup actions
    ram_before = psutil.virtual_memory()
    ram_avail_before_gb = round(ram_before.available / (1024 ** 3), 2)

    proc_report: Dict[str, Any] = {
        "closed_count": 0,
        "closed_processes": [],
        "freed_ram_bytes": 0,
        "active_downloads_detected": detect_active_downloads(),
        "visible_windows_protected": len(get_visible_window_pids()),
    }
    ram_report: Dict[str, Any] = {
        "trimmed_processes": 0,
        "working_set_reduced_bytes": 0,
        "top_trimmed_processes": [],
        "ram_available_before_gb": ram_avail_before_gb,
        "ram_available_after_gb": ram_avail_before_gb,
    }
    standby_report: Dict[str, Any] = {
        "executed": False,
        "privilege_enabled": False,
        "ram_freed_bytes": 0,
        "ram_freed_mb": 0.0,
        "message": "Limpeza da Standby List desativada.",
    }
    junk_report: Dict[str, Any] = {
        "total_bytes_freed": 0,
        "total_gb_freed": 0.0,
        "total_mb_freed": 0.0,
        "total_files_removed": 0,
        "breakdown": [],
    }
    turbo_report: Optional[Dict[str, Any]] = None

    if req.clean_processes:
        allowed_set = set(req.confirmed_process_pids) if req.confirmed_process_pids is not None else None
        if allowed_set is None or len(allowed_set) > 0:
            proc_report = terminate_idle_background_processes(allowed_pids=allowed_set)

    if req.clean_ram:
        ram_report = empty_working_sets_native(exclude_pids={os.getpid()})

    if req.purge_standby_list:
        standby_report = purge_standby_list_native()

    if req.clean_junk:
        junk_report = clean_system_junk()

    if req.clean_dev_orphan_caches:
        dev_cache_report = clean_orphan_dev_caches()
        junk_report["total_bytes_freed"] += dev_cache_report["total_bytes_freed"]
        junk_report["total_gb_freed"] = round(junk_report["total_bytes_freed"] / (1024 ** 3), 3)
        junk_report["total_mb_freed"] = round(junk_report["total_bytes_freed"] / (1024 ** 2), 2)
        junk_report["breakdown"].extend(dev_cache_report["breakdown"])

    if req.enable_turbo:
        turbo_report = set_turbo_mode(True)

    # Sort junk breakdown descending by bytes freed so Recycle Bin & largest items are immediately visible
    junk_report["breakdown"].sort(key=lambda x: x.get("bytes_freed", 0), reverse=True)

    # Unified single real system memory snapshot immediately AFTER cleanup actions
    time.sleep(0.15)
    ram_after = psutil.virtual_memory()
    ram_avail_after_gb = round(ram_after.available / (1024 ** 3), 2)
    real_avail_delta_bytes = ram_after.available - ram_before.available
    real_ram_freed_bytes = max(0, real_avail_delta_bytes)
    working_set_reduced_bytes = int(ram_report.get("working_set_reduced_bytes", 0))
    elapsed = round(time.time() - started, 2)

    summary = {
        "dry_run": False,
        "needs_process_confirmation": False,
        "timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "elapsed_seconds": elapsed,
        "restore_point": restore_point,
        "processes_closed_count": proc_report["closed_count"],
        "processes_closed": proc_report["closed_processes"],
        "visible_windows_protected": proc_report["visible_windows_protected"],
        "active_downloads_detected": proc_report["active_downloads_detected"],
        "ram_trimmed_processes": ram_report["trimmed_processes"],
        "top_trimmed_processes": ram_report.get("top_trimmed_processes", []),
        "standby_list": standby_report,
        "ram_freed_bytes": real_ram_freed_bytes,
        "ram_freed_gb": round(real_ram_freed_bytes / (1024 ** 3), 2),
        "ram_freed_mb": round(real_ram_freed_bytes / (1024 ** 2), 1),
        "ram_available_delta_gb": round(real_avail_delta_bytes / (1024 ** 3), 2),
        "working_set_reduced_bytes": working_set_reduced_bytes,
        "working_set_reduced_mb": round(working_set_reduced_bytes / (1024 ** 2), 1),
        "working_set_reduced_gb": round(working_set_reduced_bytes / (1024 ** 3), 2),
        "ram_before_percent": round(ram_before.percent, 1),
        "ram_after_percent": round(ram_after.percent, 1),
        "ram_available_before_gb": ram_avail_before_gb,
        "ram_available_after_gb": ram_avail_after_gb,
        "junk_removed_bytes": junk_report["total_bytes_freed"],
        "junk_removed_gb": round(junk_report["total_bytes_freed"] / (1024 ** 3), 2),
        "junk_removed_mb": round(junk_report["total_bytes_freed"] / (1024 ** 2), 1),
        "junk_files_removed": junk_report["total_files_removed"],
        "junk_breakdown": junk_report["breakdown"],
        "turbo": turbo_report or get_turbo_status(),
    }

    config_mgr.data["last_clean"] = {
        "timestamp": summary["timestamp"],
        "processes_closed_count": summary["processes_closed_count"],
        "ram_freed_gb": summary["ram_freed_gb"],
        "junk_removed_gb": summary["junk_removed_gb"],
        "restore_point_created": bool(restore_point.get("created", False)),
        "restore_point_name": "AeroDisk Radar Backup",
    }
    config_mgr.save()
    _invalidate_telemetry_caches(disks=True, downloads=True)
    summary["before_after"] = get_before_after_metrics(update_current=True, vm_override=ram_after)
    return summary


@app.get("/api/turbo")
def api_get_turbo() -> Dict[str, Any]:
    return get_turbo_status()


@app.post("/api/turbo")
def api_set_turbo(req: TurboRequest) -> Dict[str, Any]:
    return set_turbo_mode(req.enabled)


@app.get("/api/ram-autopilot")
def api_get_ram_autopilot() -> Dict[str, Any]:
    return ram_watchdog.get_status()


@app.post("/api/ram-autopilot")
def api_set_ram_autopilot(req: RamAutoPilotRequest) -> Dict[str, Any]:
    return ram_watchdog.configure(enabled=req.enabled, threshold_percent=req.threshold_percent)


@app.get("/api/startup")
def api_list_startup() -> Dict[str, Any]:
    data = list_startup_items()
    data["is_admin"] = is_admin()
    return data


@app.post("/api/startup/toggle")
def api_toggle_startup(req: StartupToggleRequest) -> Dict[str, Any]:
    try:
        return toggle_startup_item(name=req.name, scope=req.scope, enable=req.enabled)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao alterar inicialização: {exc}") from exc


@app.get("/api/whitelist")
def api_get_whitelist() -> Dict[str, Any]:
    user_list = config_mgr.get_user_whitelist()
    all_protected = config_mgr.get_all_protected_exes()
    visible_pids = get_visible_window_pids()

    proc_map: Dict[str, Dict[str, Any]] = {}
    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            name = (proc.info.get("name") or "").strip()
            if not name:
                continue
            key = name.lower()
            rss = proc.info["memory_info"].rss if proc.info.get("memory_info") else 0
            shield_type = (
                "ai_docker"
                if key in PERMANENT_AI_DOCKER_PROTECTED
                else "dev_web"
                if key in PERMANENT_DEV_WEB_PROTECTED
                else "gaming"
                if key in PERMANENT_GAMING_PROTECTED
                else "core"
                if key in CORE_WINDOWS_PROTECTED
                else "user"
                if key in all_protected
                else "none"
            )
            entry = proc_map.get(key)
            if entry is None:
                proc_map[key] = {
                    "exe_name": key,
                    "display_name": name,
                    "ram_mb": rss / (1024 * 1024),
                    "instances": 1,
                    "has_visible_window": proc.info["pid"] in visible_pids,
                    "is_permanent": key in ALL_PERMANENT_PROTECTED,
                    "shield_type": shield_type,
                    "is_protected": key in all_protected,
                }
            else:
                entry["ram_mb"] += rss / (1024 * 1024)
                entry["instances"] += 1
                if proc.info["pid"] in visible_pids:
                    entry["has_visible_window"] = True
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    running = []
    for item in proc_map.values():
        item["ram_mb"] = round(item["ram_mb"], 1)
        running.append(item)
    running.sort(key=lambda x: x["ram_mb"], reverse=True)

    return {
        "ai_docker_protected": sorted(PERMANENT_AI_DOCKER_PROTECTED),
        "dev_web_protected": sorted(PERMANENT_DEV_WEB_PROTECTED),
        "core_protected": sorted(CORE_WINDOWS_PROTECTED),
        "user_protected": user_list,
        "running_processes": running[:140],
    }


@app.post("/api/whitelist")
def api_add_whitelist(req: WhitelistAddRequest) -> Dict[str, Any]:
    try:
        updated = config_mgr.add_whitelist(req.exe_name)
        return {"ok": True, "user_protected": updated}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/whitelist/{exe_name}")
def api_remove_whitelist(exe_name: str) -> Dict[str, Any]:
    try:
        updated = config_mgr.remove_whitelist(exe_name)
        return {"ok": True, "user_protected": updated}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# =============================================================================
# STORAGE RADAR ENDPOINTS
# =============================================================================


@app.get("/api/storage/drives")
def api_storage_drives() -> Dict[str, Any]:
    drives = get_system_drives()
    for d in drives:
        d["cached"] = radar_engine.has_cached_node(d["path"])
    return {"drives": drives}


@app.post("/api/storage/scan")
def api_storage_scan(req: ScanRequest) -> Dict[str, Any]:
    try:
        job, was_cached = radar_engine.start_scan(req.path, force_rescan=req.force_rescan)
        data = job.to_status_dict()
        data["was_cached"] = was_cached
        return data
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/storage/scan/{scan_id}")
def api_storage_scan_status(scan_id: str) -> Dict[str, Any]:
    job = radar_engine.get_job(scan_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Scan ID não encontrado.")
    return job.to_status_dict()


@app.get("/api/storage/node")
def api_storage_node(
    path: str = Query(..., description="Absolute path to inspect"),
    filter_mode: str = Query("all", pattern="^(all|forgotten|giants|dev|ai_games)$"),
    forgotten_days: int = Query(30, ge=1, le=3650),
    min_giant_gb: float = Query(1.0, ge=0.1, le=500.0),
) -> Dict[str, Any]:
    return radar_engine.get_bubbles_for_path(
        target_path=path,
        filter_mode=filter_mode,
        forgotten_days=forgotten_days,
        min_giant_gb=min_giant_gb,
    )


@app.post("/api/storage/open-explorer")
def api_open_explorer(req: PathActionRequest) -> Dict[str, Any]:
    norm = _normalize_path(req.path)
    if not os.path.exists(norm):
        raise HTTPException(status_code=404, detail=f"Caminho não encontrado: {norm}")
    try:
        if os.path.isfile(norm):
            subprocess.Popen(f'explorer /select,"{norm}"')
        else:
            os.startfile(norm)  # type: ignore[attr-defined]
        return {"ok": True, "path": norm}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao abrir Explorer: {exc}") from exc


@app.post("/api/storage/delete")
def api_delete_storage_item(req: PathActionRequest) -> Dict[str, Any]:
    try:
        return delete_path_permanently(req.path, use_trash=req.use_trash)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Falha ao excluir item: {exc}") from exc


# =============================================================================
# LOCAL AI DIAGNOSTICS (OLLAMA keep_alive="2m" + HEURISTIC) & DUPLICATES
# =============================================================================


class AIPathAnalyzeRequest(BaseModel):
    path: str


class RelieveBottleneckRequest(BaseModel):
    target_pids: List[int] = Field(default_factory=list)
    pause_wsearch: bool = False


class DuplicateScanRequest(BaseModel):
    min_mb: int = Field(500, ge=50, le=50000)
    roots: Optional[List[str]] = None


class DuplicateBatchDeleteRequest(BaseModel):
    paths: List[str] = Field(..., min_length=1)


@app.get("/api/ai/status")
def api_ai_status() -> Dict[str, Any]:
    return get_ai_status()


@app.post("/api/ai/analyze-path")
def api_ai_analyze_path(req: AIPathAnalyzeRequest) -> Dict[str, Any]:
    norm = _normalize_path(req.path)
    if not os.path.exists(norm):
        raise HTTPException(status_code=404, detail=f"Caminho não encontrado: {norm}")

    cached_size = None
    cached_files = None
    with radar_engine._lock:
        cnode = radar_engine._node_index.get(norm.lower())
        if cnode is not None:
            cached_size = cnode.size_bytes
            cached_files = cnode.file_count

    try:
        return analyze_path_with_ai(
            target_path=norm,
            is_dev_marker_fn=_is_dev_project_marker,
            ai_game_match_fn=_match_ai_game_protection,
            system_names=SYSTEM_PROTECTED_NAMES,
            cached_size_bytes=cached_size,
            cached_file_count=cached_files,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Falha na auditoria IA: {exc}") from exc


@app.post("/api/ai/diagnose-bottleneck")
def api_ai_diagnose_bottleneck() -> Dict[str, Any]:
    try:
        visible_pids = get_visible_window_pids()
        protected_exes = config_mgr.get_all_protected_exes()
        if detect_active_downloads():
            protected_exes = protected_exes | BROWSER_EXES

        return diagnose_bottleneck_with_ai(
            protected_exes=protected_exes,
            ai_docker_exes=PERMANENT_AI_DOCKER_PROTECTED,
            dev_web_exes=PERMANENT_DEV_WEB_PROTECTED,
            core_win_exes=CORE_WINDOWS_PROTECTED,
            visible_pids=visible_pids,
            current_user=get_current_username_short(),
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Falha no Raio-X de Lentidão: {exc}") from exc


@app.post("/api/ai/relieve-bottleneck")
def api_ai_relieve_bottleneck(req: RelieveBottleneckRequest) -> Dict[str, Any]:
    """
    Executes fast bottleneck relief WITHOUT EVER touching protected IA/Docker/Dev/Windows
    or active visible-window processes. Re-verifies every PID against live protection rules.
    """
    ram_before = psutil.virtual_memory()
    visible_pids = get_visible_window_pids() | get_foreground_window_tree_pids()
    protected_exes = config_mgr.get_all_protected_exes()
    if detect_active_downloads():
        protected_exes = protected_exes | BROWSER_EXES
    current_user = get_current_username_short()

    closed: List[Dict[str, Any]] = []
    freed_proc_bytes = 0
    for pid in req.target_pids[:20]:
        if pid <= 4 or pid == os.getpid() or pid in visible_pids:
            continue
        try:
            proc = psutil.Process(pid)
            pname = proc.name()
            if pname.lower() in protected_exes:
                continue
            username = (proc.username() or "").lower()
            if current_user and current_user not in username:
                continue
            rss = proc.memory_info().rss
            proc.terminate()
            try:
                proc.wait(timeout=1.2)
            except psutil.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=0.5)
            freed_proc_bytes += rss
            closed.append({"pid": pid, "name": pname, "ram_mb": round(rss / (1024 * 1024), 1)})
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.TimeoutExpired, OSError):
            continue

    ram_trim = empty_working_sets_native(exclude_pids={os.getpid()})
    wsearch_paused = False
    if req.pause_wsearch and is_service_running("WSearch"):
        code, _, _ = _run_hidden(["net", "stop", "WSearch"], timeout=10)
        wsearch_paused = code == 0 or not is_service_running("WSearch")

    ram_after = psutil.virtual_memory()
    real_ram_freed = max(0, ram_after.available - ram_before.available)
    ws_reduced = int(ram_trim.get("working_set_reduced_bytes", 0))

    return {
        "ok": True,
        "closed_count": len(closed),
        "closed_processes": closed,
        "trimmed_processes": ram_trim["trimmed_processes"],
        "top_trimmed_processes": ram_trim.get("top_trimmed_processes", []),
        "wsearch_paused": wsearch_paused,
        "ram_freed_bytes": real_ram_freed,
        "ram_freed_mb": round(real_ram_freed / (1024 ** 2), 1),
        "ram_freed_gb": round(real_ram_freed / (1024 ** 3), 2),
        "working_set_reduced_bytes": ws_reduced,
        "working_set_reduced_mb": round(ws_reduced / (1024 ** 2), 1),
        "ram_available_before_gb": round(ram_before.available / (1024 ** 3), 2),
        "ram_available_after_gb": round(ram_after.available / (1024 ** 3), 2),
        "ram_before_percent": round(ram_before.percent, 1),
        "ram_after_percent": round(ram_after.percent, 1),
    }


@app.post("/api/duplicates/scan")
def api_duplicates_scan(req: DuplicateScanRequest) -> Dict[str, Any]:
    drives = get_system_drives()
    roots = req.roots if req.roots else [d["path"] for d in drives]
    job = duplicate_scanner.start_scan(
        min_mb=req.min_mb,
        roots=roots,
        ai_game_match_fn=_match_ai_game_protection,
    )
    return job.to_dict()


@app.get("/api/duplicates/scan/{scan_id}")
def api_duplicates_scan_status(scan_id: str) -> Dict[str, Any]:
    job = duplicate_scanner.get_job(scan_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Scan de duplicatas não encontrado.")
    return job.to_dict()


@app.get("/api/duplicates/latest")
def api_duplicates_latest() -> Dict[str, Any]:
    job = duplicate_scanner.get_latest_job()
    if job is None:
        return {"has_scan": False}
    data = job.to_dict()
    data["has_scan"] = True
    return data


@app.post("/api/duplicates/delete")
def api_duplicates_delete(req: DuplicateBatchDeleteRequest) -> Dict[str, Any]:
    deleted_items: List[str] = []
    errors: List[str] = []
    total_freed = 0

    for raw_path in req.paths:
        try:
            res = delete_path_permanently(raw_path, use_trash=True, source="duplicates")
            if res.get("deleted"):
                deleted_items.append(res["path"])
                total_freed += int(res.get("freed_bytes", 0))
            else:
                errors.append(f"{raw_path}: {res.get('message', 'arquivo em uso')}")
        except Exception as exc:
            errors.append(f"{raw_path}: {exc}")

    latest = duplicate_scanner.get_latest_job()
    return {
        "ok": len(deleted_items) > 0,
        "deleted_count": len(deleted_items),
        "deleted_paths": deleted_items,
        "errors": errors,
        "freed_bytes": total_freed,
        "freed_gb": round(total_freed / (1024 ** 3), 2),
        "freed_mb": round(total_freed / (1024 ** 2), 1),
        "latest_scan": latest.to_dict() if latest else None,
        "history": history_mgr.get_summary(),
    }


# =============================================================================
# SMART RECOMMENDATIONS FEED & GUIDED ASSISTANT (TRAFFIC LIGHT ADVISOR)
# =============================================================================


class AdvisorScanRequest(BaseModel):
    roots: Optional[List[str]] = None


class AdvisorDeleteRequest(BaseModel):
    paths: List[str] = Field(default_factory=list)
    clean_all_green: bool = False
    clean_best_options: bool = False
    use_trash: bool = True
    dry_run: bool = False


@app.post("/api/advisor/scan")
def api_advisor_scan(req: AdvisorScanRequest = AdvisorScanRequest()) -> Dict[str, Any]:
    drives = get_system_drives()
    roots = req.roots if req.roots else [d["path"] for d in drives]
    job = advisor_engine.start_scan(
        roots=roots,
        is_dev_marker_fn=_is_dev_project_marker,
        ai_game_match_fn=_match_ai_game_protection,
    )
    return job.to_dict()


@app.get("/api/advisor/scan/{scan_id}")
def api_advisor_scan_status(scan_id: str) -> Dict[str, Any]:
    job = advisor_engine.get_job(scan_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Scan de recomendações não encontrado.")
    return job.to_dict()


@app.get("/api/advisor/latest")
def api_advisor_latest() -> Dict[str, Any]:
    job = advisor_engine.get_latest_job()
    if job is None:
        return {"has_scan": False}
    data = job.to_dict()
    data["has_scan"] = True
    return data


@app.post("/api/advisor/delete")
def api_advisor_delete(req: AdvisorDeleteRequest) -> Dict[str, Any]:
    target_paths: List[str] = list(req.paths)
    if req.clean_all_green or req.clean_best_options:
        latest = advisor_engine.get_latest_job()
        if latest is not None:
            with latest._lock:
                if req.clean_best_options:
                    ssd_targets = [
                        c["path"]
                        for c in latest.cards
                        if c["priority"] == "green"
                        and c.get("drive") == "C:"
                        and c.get("recommended_action", "delete") == "delete"
                        and c.get("can_delete", True)
                    ]
                    target_paths = ssd_targets or [
                        c["path"]
                        for c in latest.cards
                        if c["priority"] == "green"
                        and c.get("recommended_action", "delete") == "delete"
                        and c.get("can_delete", True)
                    ]
                else:
                    target_paths = [
                        c["path"]
                        for c in latest.cards
                        if c["priority"] == "green"
                        and c.get("recommended_action", "delete") == "delete"
                        and c.get("can_delete", True)
                    ]

    if req.dry_run:
        latest_now = advisor_engine.get_latest_job()
        card_map = {}
        if latest_now is not None:
            with latest_now._lock:
                card_map = {c["path"].lower(): c for c in latest_now.cards}
        preview_items = []
        est_bytes = 0
        for raw_path in target_paths:
            norm_p = _normalize_path(raw_path)
            c = card_map.get(norm_p.lower())
            sz = int(c["size_bytes"]) if c else (os.path.getsize(norm_p) if os.path.isfile(norm_p) else 0)
            est_bytes += sz
            preview_items.append({"path": norm_p, "name": os.path.basename(norm_p.rstrip("\\")) or norm_p, "size_bytes": sz})
        return {
            "ok": True,
            "dry_run": True,
            "deleted_count": len(preview_items),
            "deleted_paths": [p["path"] for p in preview_items],
            "preview_items": preview_items,
            "errors": [],
            "freed_bytes": est_bytes,
            "freed_gb": round(est_bytes / (1024 ** 3), 2),
            "freed_mb": round(est_bytes / (1024 ** 2), 1),
            "latest_scan": latest_now.to_dict() if latest_now else None,
            "history": history_mgr.get_summary(),
        }

    deleted_paths: List[str] = []
    errors: List[str] = []
    total_freed = 0

    for raw_path in target_paths:
        try:
            res = delete_path_permanently(raw_path, use_trash=req.use_trash, source="advisor")
            if res.get("deleted"):
                deleted_paths.append(res["path"])
                total_freed += int(res.get("freed_bytes", 0))
            else:
                errors.append(f"{os.path.basename(raw_path)}: {res.get('message', 'em uso')}")
        except Exception as exc:
            errors.append(f"{os.path.basename(raw_path)}: {exc}")

    latest_after = advisor_engine.get_latest_job()
    return {
        "ok": len(deleted_paths) > 0,
        "deleted_count": len(deleted_paths),
        "deleted_paths": deleted_paths,
        "errors": errors,
        "freed_bytes": total_freed,
        "freed_gb": round(total_freed / (1024 ** 3), 2),
        "freed_mb": round(total_freed / (1024 ** 2), 1),
        "latest_scan": latest_after.to_dict() if latest_after else None,
        "history": history_mgr.get_summary(),
    }


class MigrateAIModelsRequest(BaseModel):
    path: str
    kind: Optional[str] = None


@app.post("/api/advisor/migrate-ai-models")
def api_advisor_migrate_ai_models(req: MigrateAIModelsRequest) -> Dict[str, Any]:
    try:
        res = migrate_ai_models_to_d(req.path, kind=req.kind)
        history_mgr.record_move(
            original_path=res["source_migrated"],
            dest_path=res["dest_path"],
            size_bytes=int(res.get("moved_bytes", 0)),
            is_junction=False,
            kind=str(res.get("kind", "ai_migration")),
            source="ai_migration",
        )
        # Update advisor & radar caches for the migrated source
        advisor_engine.remove_deleted_path(req.path)
        radar_engine.remove_from_cache_after_delete(res["source_migrated"])
        latest_after = advisor_engine.get_latest_job()
        res["latest_scan"] = latest_after.to_dict() if latest_after else None
        res["history"] = history_mgr.get_summary()
        return res
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BlockingIOError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Falha ao migrar modelos para D:\\: {exc}") from exc


class MoveToHDRequest(BaseModel):
    path: str
    force: bool = False


@app.post("/api/advisor/move-to-d")
def api_advisor_move_to_d(req: MoveToHDRequest) -> Dict[str, Any]:
    try:
        res = move_item_to_hd_d(req.path, force=req.force)
        history_mgr.record_move(
            original_path=res["original_path"],
            dest_path=res["dest_path"],
            size_bytes=int(res.get("moved_bytes", 0)),
            is_junction=bool(res.get("junction_created", False)),
            kind=str(res.get("kind", "standard_move")),
            source="move_to_d",
        )
        advisor_engine.remove_deleted_path(req.path)
        radar_engine.remove_from_cache_after_delete(res["source_migrated"])
        duplicate_scanner.remove_deleted_file(res["source_migrated"])
        latest_after = advisor_engine.get_latest_job()
        res["latest_scan"] = latest_after.to_dict() if latest_after else None
        res["history"] = history_mgr.get_summary()
        return res
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BlockingIOError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Falha ao mover item para HD D:\\: {exc}") from exc


# =============================================================================
# NOTEBOOK HEALTH, ADVANCED SYSTEM CLEANUP, BEFORE/AFTER METRICS & SCHEDULE
# =============================================================================


@app.get("/api/health-panel")
def api_health_panel() -> Dict[str, Any]:
    try:
        _, plan_name = get_active_power_scheme()
        data = get_notebook_health(plan_name)
        data["is_admin"] = is_admin()
        return data
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao ler saúde do notebook: {exc}") from exc


@app.post("/api/health-panel/trim")
def api_health_panel_trim() -> Dict[str, Any]:
    try:
        return run_ssd_trim_only("C")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/health-panel/move-wsl")
def api_health_panel_move_wsl(req: MoveWslRequest) -> Dict[str, Any]:
    try:
        return move_wsl_distro_native(req.distro)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/advanced-clean/inspect")
def api_advanced_clean_inspect() -> Dict[str, Any]:
    try:
        return inspect_advanced_clean_options()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao medir caches avançados: {exc}") from exc


@app.post("/api/advanced-clean/run")
def api_advanced_clean_run(req: AdvancedCleanRunRequest) -> Dict[str, Any]:
    try:
        rp = None
        if not req.dry_run:
            rp = create_restore_point_safe("AeroDisk Radar - Limpeza Avançada")
        res = run_advanced_system_cleanup(req.selected_ids, dry_run=req.dry_run)
        res["restore_point"] = rp
        if not req.dry_run:
            res["before_after"] = get_before_after_metrics(update_current=True)
        return res
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro na limpeza avançada: {exc}") from exc


@app.get("/api/metrics/before-after")
def api_metrics_before_after() -> Dict[str, Any]:
    try:
        return get_before_after_metrics(update_current=True)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao obter métricas Antes/Depois: {exc}") from exc


@app.post("/api/metrics/reset-baseline")
def api_metrics_reset_baseline() -> Dict[str, Any]:
    snap = capture_system_metrics_snapshot()
    config_mgr.data["metrics_comparison"] = {"baseline": snap, "latest": snap}
    config_mgr.save()
    return get_before_after_metrics(update_current=False)


@app.get("/api/schedule/weekly")
def api_get_weekly_schedule() -> Dict[str, Any]:
    return get_weekly_schedule_status()


@app.post("/api/schedule/weekly")
def api_set_weekly_schedule(req: WeeklyScheduleRequest) -> Dict[str, Any]:
    try:
        return set_weekly_schedule(req.enabled, RUNTIME_DIR)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# =============================================================================
# SECURITY LAYER (WINDOWS DEFENDER, DOWNLOADS INSPECTOR, PROCESS ALERTS) & GAMING/AI BOOST
# =============================================================================


class DefenderScanRequest(BaseModel):
    mode: str = Field("quick", pattern="^(quick|downloads|file)$")
    path: Optional[str] = None


class DownloadTrashRequest(BaseModel):
    path: str = Field(..., min_length=3)


class ManualProcessTerminateRequest(BaseModel):
    pid: int = Field(..., gt=4)


class GamingPrepareRequest(BaseModel):
    clean_dx_cache: bool = False


@app.get("/api/security/defender/status")
def api_defender_status() -> Dict[str, Any]:
    mp_path = find_mpcmdrun_exe()
    latest = defender_manager.get_latest_job()
    return {
        "available": True,
        "engine": "MpCmdRun.exe" if mp_path else "Start-MpScan (PowerShell)",
        "mpcmdrun_found": bool(mp_path),
        "latest": latest.to_dict() if latest else None,
    }


@app.post("/api/security/defender/scan")
def api_defender_start_scan(req: DefenderScanRequest) -> Dict[str, Any]:
    try:
        job = defender_manager.start_scan(mode=req.mode, target_path=req.path)
        return job.to_dict()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Falha ao iniciar Windows Defender: {exc}") from exc


@app.get("/api/security/defender/scan/{scan_id}")
def api_defender_scan_status(scan_id: str) -> Dict[str, Any]:
    job = defender_manager.get_job(scan_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Scan do Windows Defender não encontrado.")
    return job.to_dict()


@app.get("/api/security/downloads")
def api_security_recent_downloads(limit: int = Query(15, ge=1, le=50)) -> Dict[str, Any]:
    try:
        return list_recent_downloads(limit=limit)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao listar Downloads recentes: {exc}") from exc


@app.post("/api/security/downloads/trash")
def api_security_download_trash(req: DownloadTrashRequest) -> Dict[str, Any]:
    try:
        res = move_download_to_trash(req.path)
        history_mgr.record(
            path=res["path"],
            is_dir=False,
            size_bytes=int(res.get("size_bytes", 0)),
            method="recycle_bin",
            source="downloads_inspector",
        )
        res["downloads"] = list_recent_downloads(limit=15)
        res["history"] = history_mgr.get_summary()
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao mover para a Lixeira: {exc}") from exc


@app.get("/api/security/processes/alerts")
def api_security_process_alerts() -> Dict[str, Any]:
    try:
        protected = config_mgr.get_all_protected_exes()
        return inspect_suspicious_high_usage_processes(protected_exes=protected, limit=12)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao inspecionar processos: {exc}") from exc


@app.post("/api/security/processes/terminate")
def api_security_terminate_process(req: ManualProcessTerminateRequest) -> Dict[str, Any]:
    try:
        # Strictly enforce permanent AI/Dev/Windows Core shield
        protected = ALL_PERMANENT_PROTECTED
        res = terminate_process_manual(pid=req.pid, protected_exes=protected)
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao encerrar processo: {exc}") from exc


@app.get("/api/gaming/dx-cache")
def api_gaming_dx_cache() -> Dict[str, Any]:
    try:
        return measure_directx_shader_cache()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao medir DirectX Shader Cache: {exc}") from exc


@app.post("/api/gaming/prepare")
def api_gaming_prepare(req: GamingPrepareRequest) -> Dict[str, Any]:
    """
    Quick Boost for Gaming & Local AI:
    1. Single real RAM snapshot before
    2. EmptyWorkingSet (preserving AI/Dev & foreground window)
    3. Real Standby List purge (NtSetSystemInformation)
    4. Optional safe DirectX Shader Cache cleanup (never touches saves or D:\\jogos ps4)
    5. Single real RAM snapshot after
    """
    started = time.time()
    ram_before = psutil.virtual_memory()
    avail_before_gb = round(ram_before.available / (1024 ** 3), 2)

    ws_report = empty_working_sets_native(exclude_pids={os.getpid()})
    sb_report = purge_standby_list_native()

    dx_report: Dict[str, Any] = {
        "cleaned": False,
        "freed_bytes": 0,
        "freed_mb": 0.0,
        "freed_str": "0 MB",
        "files_removed": 0,
    }
    if req.clean_dx_cache:
        dx_clean = clean_directx_shader_cache_safe()
        dx_report = {"cleaned": True, **dx_clean}

    time.sleep(0.15)
    ram_after = psutil.virtual_memory()
    avail_after_gb = round(ram_after.available / (1024 ** 3), 2)
    real_freed_bytes = max(0, ram_after.available - ram_before.available)
    real_freed_gb = round(real_freed_bytes / (1024 ** 3), 2)
    real_freed_mb = round(real_freed_bytes / (1024 ** 2), 1)
    ws_est_bytes = int(ws_report.get("working_set_reduced_bytes", 0))

    gain_txt = f"+{real_freed_gb:.2f} GB" if real_freed_gb >= 1.0 else f"+{real_freed_mb:.0f} MB"
    dx_part = f" • DirectX Cache: {dx_report['freed_str']} limpos" if dx_report["cleaned"] else ""
    sb_part = " • Standby List OK" if sb_report.get("executed") else ""
    summary_line = f"🎮 RAM Livre pronta para Jogo/IA: {avail_after_gb:.2f} GB ({gain_txt} reais{sb_part}{dx_part})"

    before_after = get_before_after_metrics(update_current=True, vm_override=ram_after)
    return {
        "ok": True,
        "elapsed_seconds": round(time.time() - started, 2),
        "ram_available_before_gb": avail_before_gb,
        "ram_available_after_gb": avail_after_gb,
        "ram_freed_bytes": real_freed_bytes,
        "ram_freed_gb": real_freed_gb,
        "ram_freed_mb": real_freed_mb,
        "working_set_reduced_bytes": ws_est_bytes,
        "trimmed_processes": ws_report.get("trimmed_processes", 0),
        "standby_list": sb_report,
        "dx_cache": dx_report,
        "dx_cache_remaining": measure_directx_shader_cache(),
        "summary_line": summary_line,
        "before_after": before_after,
    }


# =============================================================================
# UNIFIED 1-CLICK TOTAL OPTIMIZATION & STARTUP DIAGNOSTICS
# =============================================================================


class TotalOptRunRequest(BaseModel):
    compact_vhdx: bool = False
    defender_mode: str = Field("quick", pattern="^(quick|downloads)$")


class RestartWindowsRequest(BaseModel):
    confirm: bool = Field(..., description="Deve ser true para confirmar reinício completo do Windows.")


class GameModeToggleRequest(BaseModel):
    enabled: bool


game_mode_controller = GameModeController(
    idle_targets=KNOWN_BACKGROUND_IDLE_TARGETS,
    protected_exes=ALL_PERMANENT_PROTECTED,
    gaming_exes=PERMANENT_GAMING_PROTECTED,
    get_visible_pids_fn=get_visible_window_pids,
    purge_standby_fn=purge_standby_list_native,
)


@app.get("/api/game-mode/status")
def api_game_mode_status() -> Dict[str, Any]:
    return game_mode_controller.get_status()


@app.post("/api/game-mode/toggle")
def api_game_mode_toggle(req: GameModeToggleRequest) -> Dict[str, Any]:
    try:
        res = game_mode_controller.toggle(req.enabled)
        _invalidate_telemetry_caches(turbo=True)
        return res
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao alternar Modo Jogo: {exc}") from exc


@app.get("/api/total-optimization/diagnostics")
def api_total_opt_diagnostics() -> Dict[str, Any]:
    try:
        def _advisor_latest() -> Optional[Dict[str, Any]]:
            job = advisor_engine.get_latest_job()
            return job.to_dict() if job else None

        return collect_startup_diagnostics(
            boot_time=APP_BOOT_TIME,
            preview_junk_fn=preview_system_junk_dry_run,
            preview_dev_caches_fn=inspect_orphan_dev_caches_dry_run,
            advisor_latest_fn=_advisor_latest,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro no diagnóstico inicial: {exc}") from exc


@app.post("/api/total-optimization/run")
def api_total_opt_run(req: TotalOptRunRequest) -> Dict[str, Any]:
    try:
        def _get_green_advisor_paths() -> List[str]:
            latest = advisor_engine.get_latest_job()
            if latest is None:
                return []
            with latest._lock:
                return [
                    c["path"]
                    for c in latest.cards
                    if c.get("priority") == "green"
                    and c.get("recommended_action", "delete") == "delete"
                    and c.get("can_delete", True)
                    and not c.get("os_locked", False)
                ]

        def _record_trash(path: str, size_bytes: int, source: str) -> None:
            history_mgr.record(
                path=path,
                is_dir=False,
                size_bytes=size_bytes,
                method="recycle_bin",
                source=source,
            )

        def _save_last_clean(info: Dict[str, Any]) -> None:
            config_mgr.data["last_clean"] = info
            config_mgr.save()

        job = total_opt_manager.start_run(
            compact_vhdx=req.compact_vhdx,
            defender_mode=req.defender_mode,
            boot_time=APP_BOOT_TIME,
            clean_junk_fn=clean_system_junk,
            clean_dev_caches_fn=clean_orphan_dev_caches,
            empty_ws_fn=lambda: empty_working_sets_native(exclude_pids={os.getpid()}),
            purge_standby_fn=purge_standby_list_native,
            get_green_advisor_paths_fn=_get_green_advisor_paths,
            safe_trash_path_fn=lambda p: delete_path_permanently(p, use_trash=True, source="total_opt_green"),
            record_trash_fn=_record_trash,
            get_before_after_fn=lambda vm: get_before_after_metrics(update_current=True, vm_override=vm),
            get_history_fn=history_mgr.get_summary,
            save_last_clean_fn=_save_last_clean,
        )
        return job.to_dict()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao iniciar Otimização Total: {exc}") from exc


@app.get("/api/total-optimization/status/{job_id}")
def api_total_opt_status(job_id: str) -> Dict[str, Any]:
    job = total_opt_manager.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job de Otimização Total não encontrado.")
    return job.to_dict()


@app.post("/api/system/restart-windows")
def api_restart_windows(req: RestartWindowsRequest) -> Dict[str, Any]:
    if not req.confirm:
        raise HTTPException(status_code=400, detail="Confirmação explícita obrigatória para reiniciar o Windows.")
    code, _, err = _run_hidden(
        [
            "shutdown",
            "/r",
            "/t",
            "5",
            "/c",
            "AeroDisk Radar: Reinício completo do Windows para limpar kernel e drivers.",
        ],
        timeout=8,
    )
    if code != 0:
        raise HTTPException(status_code=500, detail=f"Não foi possível agendar reinício do Windows: {err or 'erro desconhecido'}")
    return {
        "ok": True,
        "message": "Reinício completo do Windows agendado em 5 segundos (salve trabalhos abertos).",
    }


# =============================================================================
# SAFE QUARANTINE / DELETION HISTORY & WINDOW CONTROL HOOK
# =============================================================================


@app.get("/api/history")
def api_get_history() -> Dict[str, Any]:
    return history_mgr.get_summary()


@app.post("/api/history/undo-last")
def api_undo_last_delete() -> Dict[str, Any]:
    try:
        return restore_last_deleted_from_recycle_bin()
    except BlockingIOError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao desfazer última ação: {exc}") from exc


@app.post("/api/history/undo/{entry_id}")
def api_undo_history_entry(entry_id: str) -> Dict[str, Any]:
    try:
        return restore_last_deleted_from_recycle_bin(entry_id=entry_id)
    except BlockingIOError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao desfazer ação: {exc}") from exc


@app.post("/api/history/open-recycle-bin")
def api_open_recycle_bin() -> Dict[str, Any]:
    try:
        open_windows_recycle_bin()
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao abrir Lixeira: {exc}") from exc


class WindowStateRequest(BaseModel):
    visible: bool = True


@app.post("/api/window/state")
def api_window_state(req: WindowStateRequest) -> Dict[str, Any]:
    return set_app_background_mode(is_background=not req.visible)


@app.post("/api/window/show")
def api_window_show() -> Dict[str, Any]:
    set_app_background_mode(is_background=False)
    if callable(WINDOW_SHOW_CALLBACK):
        try:
            WINDOW_SHOW_CALLBACK()
            return {"ok": True}
        except Exception:
            pass
    return {"ok": False}


# =============================================================================
# PRO TOOLS: PORT/LOCK DETECTOR, PRIORITY GOVERNOR & 7-DAY PEAK HISTORY
# =============================================================================


class FileLockRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=1024)


class PickPathRequest(BaseModel):
    kind: str = Field("file", pattern="^(file|folder)$")


class ToolTerminateRequest(BaseModel):
    pid: int = Field(..., gt=0)
    confirm_protected: bool = False


class GovernorPriorityRequest(BaseModel):
    pid: int = Field(..., gt=0)
    level: str = Field(..., pattern="^(idle|below_normal|normal|above_normal|high)$")


class GovernorReduceBgRequest(BaseModel):
    level: str = Field("below_normal", pattern="^(idle|below_normal)$")


@app.get("/api/tools/port")
def api_tools_port(port: int = Query(..., ge=1, le=65535)) -> Dict[str, Any]:
    try:
        return find_processes_by_port(
            port=port,
            protected_exes=config_mgr.get_all_protected_exes(),
            core_win_exes=CORE_WINDOWS_PROTECTED,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao verificar porta {port}: {exc}") from exc


@app.post("/api/tools/file-lock")
def api_tools_file_lock(req: FileLockRequest) -> Dict[str, Any]:
    try:
        return find_processes_locking_path(
            target_path=req.path,
            protected_exes=config_mgr.get_all_protected_exes(),
            core_win_exes=CORE_WINDOWS_PROTECTED,
        )
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao verificar travamento: {exc}") from exc


@app.post("/api/tools/pick-path")
def api_tools_pick_path(req: PickPathRequest) -> Dict[str, Any]:
    try:
        return pick_local_path_dialog(kind=req.kind)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/tools/terminate")
def api_tools_terminate(req: ToolTerminateRequest) -> Dict[str, Any]:
    try:
        return terminate_target_process(
            pid=req.pid,
            protected_exes=config_mgr.get_all_protected_exes(),
            core_win_exes=CORE_WINDOWS_PROTECTED,
            confirm_protected=req.confirm_protected,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao encerrar processo: {exc}") from exc


@app.get("/api/tools/governor/processes")
def api_tools_governor_processes(
    sort: str = Query("cpu", pattern="^(cpu|ram)$"),
    limit: int = Query(25, ge=5, le=60),
) -> Dict[str, Any]:
    try:
        fg_pids = get_foreground_window_tree_pids()
        return list_top_processes_for_governor(
            sort_by=sort,
            limit=limit,
            protected_exes=config_mgr.get_all_protected_exes(),
            core_win_exes=CORE_WINDOWS_PROTECTED,
            ai_exes=PERMANENT_AI_DOCKER_PROTECTED,
            dev_exes=PERMANENT_DEV_WEB_PROTECTED,
            gaming_exes=PERMANENT_GAMING_PROTECTED,
            foreground_pids=fg_pids,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao listar processos: {exc}") from exc


@app.post("/api/tools/governor/priority")
def api_tools_governor_priority(req: GovernorPriorityRequest) -> Dict[str, Any]:
    try:
        return set_process_priority_safe(
            pid=req.pid,
            level=req.level,
            protected_exes=config_mgr.get_all_protected_exes(),
            core_win_exes=CORE_WINDOWS_PROTECTED,
        )
    except (ValueError,) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao alterar prioridade: {exc}") from exc


@app.post("/api/tools/governor/reduce-background")
def api_tools_governor_reduce_bg(req: GovernorReduceBgRequest) -> Dict[str, Any]:
    try:
        fg_pids = get_foreground_window_tree_pids()
        return reduce_background_priorities(
            level=req.level,
            protected_exes=config_mgr.get_all_protected_exes(),
            core_win_exes=CORE_WINDOWS_PROTECTED,
            foreground_pids=fg_pids,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao reduzir processos de fundo: {exc}") from exc


@app.post("/api/tools/governor/restore-background")
def api_tools_governor_restore_bg() -> Dict[str, Any]:
    try:
        return restore_background_priorities()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao restaurar prioridades: {exc}") from exc


@app.get("/api/tools/peaks")
def api_tools_peaks() -> Dict[str, Any]:
    return peak_history_recorder.get_history()


@app.post("/api/tools/peaks/snapshot")
def api_tools_peaks_snapshot() -> Dict[str, Any]:
    try:
        entry = peak_history_recorder.record_manual_snapshot()
        return {"ok": True, "entry": entry, "history": peak_history_recorder.get_history()}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erro ao registrar snapshot de pico: {exc}") from exc


@app.delete("/api/tools/peaks")
def api_tools_peaks_clear() -> Dict[str, Any]:
    return peak_history_recorder.clear_history()


# =============================================================================
# STATIC FRONTEND SERVING
# =============================================================================

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index() -> FileResponse:
    index_file = FRONTEND_DIR / "index.html"
    if not index_file.exists():
        return JSONResponse({"error": "Frontend não encontrado."}, status_code=404)  # type: ignore[return-value]
    return FileResponse(str(index_file))
