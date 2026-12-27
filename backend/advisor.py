r"""
AeroDisk Radar — Smart Recommendations Engine (backend/advisor.py)
Traffic-Light Advisor (Green / Yellow / Red) scanning C: and D: for real space recovery:
- Green (SEGURO EXCLUIR / MELHOR OPÇÃO SSD C:): BLAKE2b hash duplicates, old Downloads installers (> 15d),
  browser & package caches, large temp files, and redundant .pkg copies.
- Yellow (ATENÇÃO • +60 DIAS SEM USO / CACHE RECONSTRUÍVEL): Folders/files > 500 MB untouched > 60d
  AND inactive project build caches (node_modules, .next, venv, .venv in projects untouched > 30d).
- Red (RISCO CRÍTICO): Dev projects, local AI models (.ollama, OllamaModels, huggingface) with
  1-click "Migrar para HD D:" (sets OLLAMA_MODELS / HF_HOME), games (D:\jogos ps4), and Windows OS folders.
- Hierarchy Deduplication: hides internal subfolders when parent folder is already listed.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import stat
import subprocess
import threading
import time
import uuid
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import psutil

from backend.ai_diagnostics import (
    DUP_SKIP_DIR_NAMES,
    DUP_SKIP_FILE_NAMES,
    FILE_ATTRIBUTE_REPARSE_POINT,
    OLLAMA_KEEP_ALIVE,
    compute_fast_edge_blake2b,
    query_nvidia_json,
)
from backend.kernel_storage import (
    create_restore_point_safe,
    move_folder_with_junction_atomic,
)

OLLAMA_HDD_SPEED_NOTE = (
    "Carregar o modelo na RAM ficará um pouco mais lento por estar no HD D:, "
    "mas a velocidade de resposta depois de carregado continua igual."
)

REBUILDABLE_BUILD_CACHE_NAMES: Set[str] = {
    "node_modules",
    ".next",
    "venv",
    ".venv",
}

INACTIVE_PROJECT_BUILD_CACHE_DAYS = 30
INACTIVE_BUILD_CACHE_MIN_BYTES = 50 * 1024 * 1024  # 50 MB

INSTALLER_ARCHIVE_EXTS: Set[str] = {
    ".exe",
    ".msi",
    ".msix",
    ".iso",
    ".rar",
    ".zip",
    ".7z",
    ".pkg",
    ".dmg",
}

OS_LOCKED_PREFIXES: Tuple[str, ...] = (
    "c:\\windows",
    "c:\\program files",
    "c:\\program files (x86)",
    "c:\\programdata",
    "c:\\boot",
    "c:\\recovery",
)

OS_LOCKED_EXACT: Set[str] = {
    "c:\\",
    "d:\\",
    "e:\\",
    "f:\\",
    "c:\\users",
}

AI_FOLDER_KEYWORDS: Tuple[str, ...] = (
    "ollamamodels",
    ".ollama",
    "huggingface",
    "lm-studio",
    "lmstudio",
)

GAMER_PROTECTED_D_KEYWORDS: Tuple[str, ...] = (
    "jogos ps4",
    "\\jogos\\",
    "\\steam\\",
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

GAMER_SAVES_MODS_KEYWORDS: Tuple[str, ...] = (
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


def is_gamer_saves_protected(path: str) -> Optional[str]:
    """
    Hard shield for PC/PS4 games, saves, memcards and mods.
    Matches D:\\jogos ps4, D:\\Jogos, D:\\steam, Documents\\Rockstar Games, My Games,
    Plutonium, PCSX2, memcards, sstates, Script Hook V, Menyoo, NFS Most Wanted, etc.
    These folders must NEVER be suggested for move or deletion in Storage Engineer.
    """
    low = _norm(path).lower().rstrip("\\")
    user_profile = os.environ.get("USERPROFILE", str(Path.home())).lower().rstrip("\\")
    local_app = os.environ.get("LOCALAPPDATA", os.path.join(user_profile, "appdata", "local")).lower().rstrip("\\")
    docs_dir = os.path.join(user_profile, "documents")

    exact_roots = (
        (r"d:\jogos ps4", "Biblioteca Jogos PS4 (D:\\jogos ps4)"),
        (r"d:\jogos", "Biblioteca Jogos PC (D:\\Jogos)"),
        (r"d:\steam", "Biblioteca Steam (D:\\steam)"),
        (r"e:\jogos ps4", "Biblioteca Jogos PS4 (E:\\jogos ps4)"),
        (r"e:\jogos", "Biblioteca Jogos PC (E:\\Jogos)"),
        (r"e:\steam", "Biblioteca Steam (E:\\steam)"),
        (r"e:\ia_portatil", "Modelos IA Portátil (E:\\IA_Portatil)"),
        (os.path.join(docs_dir, "rockstar games"), "Saves & Mods (Rockstar Games / GTA V)"),
        (os.path.join(docs_dir, "my games"), "Saves & Configs (My Games)"),
        (os.path.join(docs_dir, "nfs most wanted"), "Saves (NFS Most Wanted 2005)"),
        (os.path.join(docs_dir, "pcsx2"), "Saves & Memcards (PCSX2 / PS2)"),
        (os.path.join(local_app, "plutonium"), "Plutonium / BO2 Dados & Mods"),
        (os.path.join(local_app, "rockstar games"), "Rockstar Games Local Data"),
        (os.path.join(local_app, "pcsx2"), "PCSX2 Emulador & Saves"),
    )
    for root, label in exact_roots:
        r = root.rstrip("\\")
        if low == r or low.startswith(r + "\\"):
            return label

    if any(kw in low for kw in GAMER_SAVES_MODS_KEYWORDS):
        return "Blindagem Gamer & Saves"

    if low.startswith("d:\\") or low.startswith("e:\\"):
        low_padded = low + "\\"
        if any(kw in low_padded for kw in GAMER_PROTECTED_D_KEYWORDS):
            drive_lbl = "D:" if low.startswith("d:\\") else "E:"
            return f"Blindagem Gamer (Jogos PC/PS4 no Disco {drive_lbl})"
        if any(kw in low_padded for kw in AI_FOLDER_KEYWORDS) or "ia_portatil" in low_padded:
            return "Blindagem Modelos IA Locais (Disco D:/E:)"

    return None


def _norm(p: str) -> str:
    c = os.path.normpath(p)
    if len(c) == 2 and c[1] == ":":
        c += "\\"
    return c


def _fmt_size(size_bytes: int) -> str:
    gb = size_bytes / (1024 ** 3)
    if gb >= 1.0:
        return f"{gb:.2f} GB"
    mb = size_bytes / (1024 ** 2)
    return f"{mb:.1f} MB"


def is_os_hard_locked(path: str) -> bool:
    low = _norm(path).lower()
    low_strip = low.rstrip("\\")
    if low in OS_LOCKED_EXACT or low_strip in OS_LOCKED_EXACT:
        return True
    for pref in OS_LOCKED_PREFIXES:
        if low_strip == pref or low_strip.startswith(pref + "\\"):
            # Allow C:\Windows\Temp and C:\Windows\Prefetch cleanup items
            if low_strip.startswith("c:\\windows\\temp\\") or low_strip.startswith("c:\\windows\\prefetch\\"):
                return False
            return True
    return False


def _quick_dir_size_and_age(dir_path: str, max_entries: int = 8000) -> Tuple[int, int, float]:
    """Fast bounded size + latest timestamp calculation for candidate directories."""
    total = 0
    files = 0
    latest_ts = 0.0
    visited = 0
    stack = [dir_path]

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
                        st = entry.stat(follow_symlinks=False)
                        if getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                            continue
                        if entry.is_file(follow_symlinks=False):
                            total += st.st_size
                            files += 1
                            ts = max(st.st_atime, st.st_mtime)
                            if ts > latest_ts:
                                latest_ts = ts
                        elif entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                    except OSError:
                        continue
        except OSError:
            continue
    return total, files, latest_ts


def _project_source_last_modified(project_dir: str, max_entries: int = 1500) -> float:
    """
    Computes the latest modification timestamp of source/config files inside a project,
    ignoring heavy build caches (node_modules, .next, venv, .venv, .git) so we accurately
    detect projects untouched for > 30 days.
    """
    latest_mtime = 0.0
    try:
        latest_mtime = os.path.getmtime(project_dir)
    except OSError:
        pass
    visited = 0
    stack = [(project_dir, 0)]
    skip_dirs = REBUILDABLE_BUILD_CACHE_NAMES | {".git", "__pycache__", "dist", "build", ".turbo"}

    while stack and visited < max_entries:
        cur, depth = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    visited += 1
                    if visited > max_entries:
                        break
                    try:
                        if entry.is_symlink():
                            continue
                        el = entry.name.lower()
                        if entry.is_dir(follow_symlinks=False):
                            if el in skip_dirs:
                                continue
                            if depth < 3:
                                stack.append((entry.path, depth + 1))
                        elif entry.is_file(follow_symlinks=False):
                            mt = entry.stat(follow_symlinks=False).st_mtime
                            if mt > latest_mtime:
                                latest_mtime = mt
                    except OSError:
                        continue
        except OSError:
            continue
    return latest_mtime


def _detect_ai_migration_meta(norm_path: str) -> Dict[str, Any]:
    """
    Checks if a path is an Ollama or HuggingFace model cache located on SSD C:
    eligible for 1-click migration to HD D: (D:\\OllamaModels or D:\\HuggingFaceCache).
    """
    low = norm_path.lower().rstrip("\\")
    drive = os.path.splitdrive(norm_path)[0].upper()
    if drive != "C:" or not os.path.exists("D:\\"):
        return {
            "can_migrate_to_d": False,
            "migrate_kind": None,
            "migrate_dest": None,
            "migrate_env_var": None,
        }

    if low.endswith("\\.ollama") or low.endswith("\\.ollama\\models"):
        return {
            "can_migrate_to_d": True,
            "migrate_kind": "ollama",
            "migrate_dest": r"D:\OllamaModels",
            "migrate_env_var": "OLLAMA_MODELS",
        }
    if low.endswith("\\.cache\\huggingface") or low.endswith("\\huggingface"):
        return {
            "can_migrate_to_d": True,
            "migrate_kind": "huggingface",
            "migrate_dest": r"D:\HuggingFaceCache",
            "migrate_env_var": "HF_HOME",
        }
    return {
        "can_migrate_to_d": False,
        "migrate_kind": None,
        "migrate_dest": None,
        "migrate_env_var": None,
    }


def _deduplicate_hierarchy(cards: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Hierarchy Deduplication:
    If a parent folder (e.g. .ollama) is already listed in the recommendations feed,
    hide its internal subfolders/files (e.g. models, blobs) so the same GB are never
    counted or shown twice.
    Preserves rebuildable build caches (node_modules, .next, venv) inside inactive
    projects and confirmed BLAKE2b duplicate files so users can clean those surgically.
    """
    dir_cards_lower = [
        c["path"].lower().rstrip("\\")
        for c in cards
        if c.get("is_dir")
    ]
    dir_prefixes = [p + "\\" for p in dir_cards_lower]

    deduped: List[Dict[str, Any]] = []
    for card in cards:
        p_low = card["path"].lower().rstrip("\\")
        rc = card.get("reason_code", "")
        # Allow surgical build caches & confirmed duplicates to appear independently
        if rc in ("rebuildable_build_cache", "duplicate_file"):
            deduped.append(card)
            continue

        is_descendant = any(p_low.startswith(pref) and p_low != pref.rstrip("\\") for pref in dir_prefixes)
        if not is_descendant:
            deduped.append(card)
    return deduped


def _rm_readonly(func: Any, path: str, _exc: Any) -> None:
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def _stop_ollama_processes_for_migration() -> List[str]:
    """Gracefully stops ollama.exe / ollama_llama_server.exe before migrating models so files are not locked."""
    stopped: List[str] = []
    targets = {"ollama.exe", "ollama app.exe", "ollama_llama_server.exe"}
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            pname = (proc.info.get("name") or "").strip()
            if pname.lower() in targets:
                proc.terminate()
                try:
                    proc.wait(timeout=3.0)
                except psutil.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1.5)
                stopped.append(pname)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.TimeoutExpired, OSError):
            continue
    if stopped:
        time.sleep(0.5)
    return stopped


def migrate_ai_models_to_d(source_path: str, kind: Optional[str] = None) -> Dict[str, Any]:
    """
    Safely migrates local AI models (.ollama/models or .cache/huggingface) from SSD C:
    to HD D: (D:\\OllamaModels or D:\\HuggingFaceCache) and configures the persistent
    Windows User environment variable (OLLAMA_MODELS / HF_HOME) via PowerShell + WM_SETTINGCHANGE.
    Stops Ollama cleanly before moving so blobs are never locked.
    """
    norm_src = _norm(source_path)
    if not os.path.exists(norm_src):
        raise FileNotFoundError(f"Diretório de origem não encontrado: {norm_src}")
    if not os.path.exists("D:\\"):
        raise RuntimeError("Disco D:\\ não encontrado neste computador.")

    low = norm_src.lower().rstrip("\\")
    resolved_kind = kind
    if not resolved_kind:
        if "ollama" in low:
            resolved_kind = "ollama"
        elif "huggingface" in low:
            resolved_kind = "huggingface"
        else:
            raise ValueError("Pasta não reconhecida como cache Ollama ou HuggingFace.")

    stopped_ollama: List[str] = []
    if resolved_kind == "ollama":
        stopped_ollama = _stop_ollama_processes_for_migration()
        # Prefer migrating the actual 'models' subfolder so ~/.ollama keys/history stay intact
        models_sub = os.path.join(norm_src, "models")
        actual_src = models_sub if low.endswith("\\.ollama") and os.path.isdir(models_sub) else norm_src
        dest_dir = r"D:\OllamaModels"
        env_var = "OLLAMA_MODELS"
    else:
        actual_src = norm_src
        dest_dir = r"D:\HuggingFaceCache"
        env_var = "HF_HOME"

    # Calculate size and verify D:\ has enough free space
    src_bytes, src_files, _ = _quick_dir_size_and_age(actual_src, max_entries=100000)
    d_usage = psutil.disk_usage("D:\\")
    if d_usage.free < src_bytes + (256 * 1024 * 1024):
        raise RuntimeError(
            f"Espaço insuficiente no Disco D:\\ (Livre: {_fmt_size(d_usage.free)}, Necessário: {_fmt_size(src_bytes)})."
        )

    restore_point = create_restore_point_safe("AeroDisk Radar - Migração IA")

    os.makedirs(dest_dir, exist_ok=True)

    # Copy safely first (never lose models if interrupted)
    shutil.copytree(actual_src, dest_dir, dirs_exist_ok=True)

    # Verify destination now holds at least the expected data before cleaning C:
    dst_bytes, _dst_files, _ = _quick_dir_size_and_age(dest_dir, max_entries=100000)
    if src_bytes > 0 and dst_bytes < int(src_bytes * 0.92):
        raise RuntimeError("Verificação pós-cópia detectou discrepância de tamanho; origem no C: foi mantida intacta.")

    # Remove migrated files from SSD C: (silently skipping any file currently locked by Ollama)
    locked_warnings = False
    if os.path.isdir(actual_src):
        try:
            shutil.rmtree(actual_src, onerror=_rm_readonly)
        except OSError:
            locked_warnings = True
        if os.path.exists(actual_src):
            locked_warnings = True

    # Set persistent User Environment Variable via PowerShell
    ps_cmd = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        f"[Environment]::SetEnvironmentVariable('{env_var}', '{dest_dir}', 'User')",
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    res = subprocess.run(ps_cmd, capture_output=True, text=True, timeout=15, creationflags=creationflags)
    env_ok = res.returncode == 0
    os.environ[env_var] = dest_dir

    # Broadcast WM_SETTINGCHANGE so Explorer & new shells pick up the env var immediately
    try:
        HWND_BROADCAST = 0xFFFF
        WM_SETTINGCHANGE = 0x001A
        SMTO_ABORTIFHUNG = 0x0002
        ctypes.windll.user32.SendMessageTimeoutW(
            HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment", SMTO_ABORTIFHUNG, 3000, None
        )
    except Exception:
        pass

    note_suffix = f" {OLLAMA_HDD_SPEED_NOTE}" if resolved_kind == "ollama" else ""
    return {
        "ok": True,
        "kind": resolved_kind,
        "junction_created": False,
        "source_migrated": actual_src,
        "original_path": norm_src,
        "dest_path": dest_dir,
        "env_var": env_var,
        "env_value": dest_dir,
        "env_set_ok": env_ok,
        "ollama_stopped": stopped_ollama,
        "restore_point": restore_point,
        "moved_bytes": src_bytes,
        "moved_gb": round(src_bytes / (1024 ** 3), 2),
        "moved_mb": round(src_bytes / (1024 ** 2), 1),
        "moved_str": _fmt_size(src_bytes),
        "files_moved": src_files,
        "partial_lock_warning": locked_warnings,
        "message": (
            f"Modelos migrados ({_fmt_size(src_bytes)}) para {dest_dir} e variável {env_var}={dest_dir} configurada!"
            + note_suffix
            + (" Reinicie o Ollama para concluir." if (locked_warnings or stopped_ollama) else "")
        ),
    }


MOVE_GREEN_EXTS: Set[str] = {
    ".mp4", ".mkv", ".mov", ".avi", ".wmv", ".webm", ".m4v", ".flv",
    ".jpg", ".jpeg", ".png", ".raw", ".cr2", ".nef", ".dng", ".psd", ".tiff",
    ".iso", ".img", ".pkg", ".exe", ".msi", ".msix", ".dmg",
    ".gguf", ".safetensors", ".ckpt",
}

MOVE_YELLOW_ARCHIVE_EXTS: Set[str] = {
    ".zip", ".rar", ".7z", ".tar", ".gz", ".xz", ".bak", ".vmdk",
}

MOVE_GREEN_FOLDER_NAMES: Set[str] = {
    "videos", "vídeos", "movies", "filmes", "pictures", "imagens", "photos", "fotos",
    "music", "músicas", "downloads", "isos", "renders", "gravacoes", "gravações", "capturas",
}

MOVE_RED_KEYWORDS: Tuple[str, ...] = (
    "\\windows",
    "\\program files",
    "\\program files (x86)",
    "\\programdata",
    "\\docker",
    "\\wsl",
    "\\canonicalgrouplimited",
    "\\windowsapps",
    "\\system32",
    "\\syswow64",
)


def classify_move_to_d(
    path: str,
    is_dir: bool,
    size_bytes: int,
    days_since_access: int = 0,
    dev_shield: bool = False,
    category: str = "",
) -> Dict[str, Any]:
    """
    Smart Move Advisor (SSD C: -> HD D:) Traffic-Light Classifier:
    - green:  Videos, images, ISOs, installers, .pkg, old Downloads, local AI models (.ollama, huggingface).
    - yellow: Old projects unmodified > 30 days, compressed backup archives, or general user data folders.
    - red:    System folders (Windows, Program Files, ProgramData), active AppData, Docker/WSL, recent active projects.
    """
    norm = _norm(path)
    drive = os.path.splitdrive(norm)[0].upper()
    if drive != "C:" or not os.path.exists("D:\\"):
        return {
            "move_applicable": False,
            "move_safety": None,
            "move_badge": "",
            "move_btn_label": "",
            "move_reason": "",
            "move_dest": "",
            "move_os_hard_blocked": False,
            "move_env_var": None,
        }

    low = norm.lower().rstrip("\\")
    name = os.path.basename(norm.rstrip("\\")) or norm
    name_l = name.lower()
    ext = os.path.splitext(name_l)[1] if not is_dir else ""
    sz_s = _fmt_size(size_bytes)

    # 0. HARD-BLOCK pagefile.sys and manual .vhdx moves (Kernel/WSL safety)
    if name_l == "pagefile.sys":
        return {
            "move_applicable": True,
            "move_safety": "red",
            "move_badge": "BLOQUEADO • MANTER NO SSD",
            "move_btn_label": "🚫 Bloqueado (Manter no SSD)",
            "move_reason": "BLOQUEADO: O arquivo de paginação (pagefile.sys) deve permanecer no SSD C: para evitar travamentos graves e quedas de desempenho no Windows.",
            "move_dest": "",
            "move_os_hard_blocked": True,
            "move_env_var": None,
        }
    if ext == ".vhdx":
        return {
            "move_applicable": True,
            "move_safety": "red",
            "move_badge": "BLOQUEADO • USAR WSL NATIVO",
            "move_btn_label": "🚫 Não Mover Manualmente (.vhdx)",
            "move_reason": "Nunca copie ou mova arquivos .vhdx manualmente — use a migração nativa WSL/Docker (wsl --manage --move) na aba Saúde do Notebook.",
            "move_dest": r"D:\WSL_Storage",
            "move_os_hard_blocked": True,
            "move_env_var": None,
        }

    # 0B. HARD-BLOCK Gamer & Saves folders (NEVER suggest moving games, saves or mods!)
    gamer_shield = is_gamer_saves_protected(norm)
    if gamer_shield:
        return {
            "move_applicable": False,
            "move_safety": "red",
            "move_badge": "BLINDAGEM GAMER & SAVES",
            "move_btn_label": "🔒 Protegido (Jogos / Saves)",
            "move_reason": f"BLOQUEADO pela Blindagem Gamer & Saves ({gamer_shield}): jogos, salvamentos e mods nunca são movidos ou excluídos.",
            "move_dest": "",
            "move_os_hard_blocked": True,
            "move_env_var": None,
        }

    # 1. Check local AI models first (.ollama / .cache\huggingface) -> GREEN (with env var migration!)
    ai_mig = _detect_ai_migration_meta(norm)
    if ai_mig["can_migrate_to_d"]:
        extra_note = f" {OLLAMA_HDD_SPEED_NOTE}" if ai_mig["migrate_kind"] == "ollama" else ""
        return {
            "move_applicable": True,
            "move_safety": "green",
            "move_badge": "MOVER COM SEGURANÇA PARA HD D:",
            "move_btn_label": "📦 Mover com Segurança para HD D:",
            "move_reason": f"É melhor mover isso para o HD D:: libera {sz_s} no SSD com segurança total (define {ai_mig['migrate_env_var']} automaticamente).{extra_note}",
            "move_dest": ai_mig["migrate_dest"],
            "move_os_hard_blocked": False,
            "move_env_var": ai_mig["migrate_env_var"],
        }

    # 1B. Installers / Setups inside Downloads (even if named e.g. "Docker Desktop Installer.exe") -> ALWAYS GREEN
    in_downloads = "\\downloads\\" in low or low.endswith("\\downloads")
    if not is_dir and in_downloads and ("installer" in name_l or "setup" in name_l):
        return {
            "move_applicable": True,
            "move_safety": "green",
            "move_badge": "MOVER COM SEGURANÇA PARA HD D:",
            "move_btn_label": "📦 Mover com Segurança para HD D:",
            "move_reason": f"É melhor mover isso para o HD D:: instalador em Downloads ({sz_s}) — seguro para mover ou excluir sem afetar o programa já instalado.",
            "move_dest": os.path.join(r"D:\AeroDisk_Movidos", name),
            "move_os_hard_blocked": False,
            "move_env_var": None,
        }

    # 2. RED — Critical Windows OS / Program Files / ProgramData / .local\bin (CLI PATH) / Docker / WSL / Active AppData / Recent Dev Projects
    os_hard = is_os_hard_locked(norm) or low in ("c:", "c:\\users")
    is_local_bin = "\\.local\\bin\\" in low or low.endswith("\\.local\\bin")
    is_docker_wsl = any(k in low for k in ("\\docker", "\\wsl", "canonicalgrouplimited", "ext4.vhdx"))
    is_appdata = "\\appdata\\" in low or low.endswith("\\appdata")
    is_recent_dev = dev_shield and days_since_access < 30

    if os_hard or is_local_bin or is_docker_wsl or is_appdata or is_recent_dev or any(low.startswith("c:" + kw) for kw in MOVE_RED_KEYWORDS):
        reason = (
            "Melhor NÃO mover para o HD D:: ferramenta CLI instalada em .local\\bin (configurada no PATH do Windows)."
            if is_local_bin
            else "Melhor NÃO mover para o HD D:: pode quebrar programas ou causar lentidão no sistema."
        )
        return {
            "move_applicable": True,
            "move_safety": "red",
            "move_badge": "NÃO MOVER • MANTER NO SSD",
            "move_btn_label": "🚫 Não Mover (Manter no SSD)",
            "move_reason": reason,
            "move_dest": os.path.join(r"D:\AeroDisk_Movidos", name),
            "move_os_hard_blocked": os_hard,
            "move_env_var": None,
        }

    # 3. GREEN — Videos, Images, ISOs, Installers, .pkg, Old Downloads (NEVER Gamer/Saves!)
    if (
        (not is_dir and ext in MOVE_GREEN_EXTS)
        or (is_dir and name_l in MOVE_GREEN_FOLDER_NAMES)
        or (in_downloads and days_since_access >= 15)
        or category in ("Mídia/Vídeos", "Instaladores/ISO", "Instaladores Antigos")
    ):
        return {
            "move_applicable": True,
            "move_safety": "green",
            "move_badge": "MOVER COM SEGURANÇA PARA HD D:",
            "move_btn_label": "📦 Mover com Segurança para HD D:",
            "move_reason": f"É melhor mover isso para o HD D:: libera {sz_s} no SSD com segurança total.",
            "move_dest": os.path.join(r"D:\AeroDisk_Movidos", name),
            "move_os_hard_blocked": False,
            "move_env_var": None,
        }

    # 4. YELLOW — Old projects (+30 days unmodified), compressed backups, or large general user folders
    if (dev_shield and days_since_access >= 30) or (ext in MOVE_YELLOW_ARCHIVE_EXTS) or ("backup" in name_l) or True:
        return {
            "move_applicable": True,
            "move_safety": "yellow",
            "move_badge": "MOVER COM ATENÇÃO",
            "move_btn_label": "📦 Mover para HD D: (Mais Lento)",
            "move_reason": "Pode mover para o HD D: para ganhar espaço, mas abrir este projeto/arquivo ficará um pouco mais lento.",
            "move_dest": os.path.join(r"D:\AeroDisk_Movidos", name),
            "move_os_hard_blocked": False,
            "move_env_var": None,
        }


def move_item_to_hd_d(source_path: str, force: bool = False) -> Dict[str, Any]:
    """
    Safely transfers a file or directory from SSD C: to HD D:
    - Local AI models (.ollama / .cache\\huggingface) -> D:\\OllamaModels / D:\\HuggingFaceCache + Env Var
    - Standard files/folders -> D:\\AeroDisk_Movidos\\<name> (collision-safe)
    Verifies integrity after copy before removing from C:, protecting OS roots even when force=True.
    """
    norm_src = _norm(source_path)
    if not os.path.exists(norm_src):
        raise FileNotFoundError(f"Item não encontrado: {norm_src}")
    if not os.path.exists("D:\\"):
        raise RuntimeError("Disco D:\\ não está disponível neste computador.")

    drive = os.path.splitdrive(norm_src)[0].upper()
    if drive != "C:":
        raise ValueError(f"Este item já está no Disco {drive} (não precisa ser movido do SSD C:).")

    if is_os_hard_locked(norm_src):
        raise PermissionError(f"Bloqueio Crítico do SO: '{norm_src}' não pode ser movido do SSD C:.")

    gamer_shield = is_gamer_saves_protected(norm_src)
    if gamer_shield:
        raise PermissionError(
            f"BLOQUEADO pela Blindagem Gamer & Saves ({gamer_shield}): pastas de jogos, saves e mods não podem ser movidas."
        )

    base_low = os.path.basename(norm_src.rstrip("\\")).lower()
    if base_low == "pagefile.sys":
        raise PermissionError(
            "BLOQUEADO: O arquivo de paginação (pagefile.sys) deve permanecer no SSD C: para evitar travamentos graves no Windows."
        )
    if base_low.endswith(".vhdx"):
        raise PermissionError(
            "BLOQUEADO: Nunca mova discos virtuais WSL/Docker (.vhdx) manualmente. Use a migração nativa (wsl --manage --move) na aba Saúde do Notebook."
        )

    # Delegate local AI model caches to the dedicated env-var-aware migrator
    ai_mig = _detect_ai_migration_meta(norm_src)
    if ai_mig["can_migrate_to_d"]:
        return migrate_ai_models_to_d(norm_src, kind=ai_mig["migrate_kind"])

    is_dir = os.path.isdir(norm_src)
    if is_dir:
        src_bytes, src_files, lts = _quick_dir_size_and_age(norm_src, max_entries=100000)
    else:
        st = os.stat(norm_src)
        src_bytes, src_files, lts = st.st_size, 1, max(st.st_mtime, st.st_atime)

    days = max(0, int((time.time() - lts) / 86400)) if lts > 0 else 0
    verdict = classify_move_to_d(norm_src, is_dir=is_dir, size_bytes=src_bytes, days_since_access=days)
    if verdict["move_safety"] == "red" and not force:
        raise PermissionError("Item classificado como Vermelho (Manter no SSD). Confirme 'Forçar movimentação' se desejar prosseguir.")

    d_usage = psutil.disk_usage("D:\\")
    if d_usage.free < src_bytes + (256 * 1024 * 1024):
        raise RuntimeError(
            f"Espaço insuficiente no Disco D:\\ (Livre: {_fmt_size(d_usage.free)}, Necessário: {_fmt_size(src_bytes)})."
        )

    restore_point = None
    if src_bytes >= 500 * 1024 * 1024:
        restore_point = create_restore_point_safe("AeroDisk Radar - Movimentação")

    dest_root = r"D:\AeroDisk_Movidos"
    os.makedirs(dest_root, exist_ok=True)

    base_name = os.path.basename(norm_src.rstrip("\\"))
    dest_path = os.path.join(dest_root, base_name)

    # For directories: Atomic Copy + 100% file count & exact byte sum check + Directory Junction (mklink /J)
    if is_dir:
        jres = move_folder_with_junction_atomic(norm_src, dest_path)
        jres["env_var"] = None
        jres["restore_point"] = restore_point
        return jres

    if os.path.exists(dest_path):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        stem, ext = os.path.splitext(base_name)
        dest_path = os.path.join(dest_root, f"{stem}_{stamp}{ext}")

    # Single file: Copy & exact byte verification BEFORE deleting source from SSD C:
    locked_warning = False
    shutil.copy2(norm_src, dest_path)
    if os.path.getsize(dest_path) != src_bytes:
        try:
            os.unlink(dest_path)
        except OSError:
            pass
        raise RuntimeError("Tamanho do arquivo copiado não confere; origem no SSD C: mantida intacta.")
    try:
        os.chmod(norm_src, stat.S_IWRITE)
        os.unlink(norm_src)
    except OSError:
        locked_warning = True

    return {
        "ok": True,
        "kind": "standard_move",
        "junction_created": False,
        "source_migrated": norm_src,
        "original_path": norm_src,
        "dest_path": dest_path,
        "env_var": None,
        "restore_point": restore_point,
        "moved_bytes": src_bytes,
        "moved_gb": round(src_bytes / (1024 ** 3), 2),
        "moved_mb": round(src_bytes / (1024 ** 2), 1),
        "moved_str": _fmt_size(src_bytes),
        "files_moved": src_files,
        "partial_lock_warning": locked_warning,
        "message": (
            f"Movido com sucesso ({_fmt_size(src_bytes)}) para {dest_path}! Espaço no SSD C: liberado."
            + (" Alguns arquivos bloqueados em uso permaneceram na origem." if locked_warning else "")
        ),
    }


def _enrich_cards_with_nvidia(cards: List[Dict[str, Any]]) -> Tuple[str, Optional[str]]:
    """
    Polishes the top advisor cards in a single fast NVIDIA API call (/v1/chat/completions).
    Falls back cleanly to local Python heuristic templates if offline or API fails.
    """
    if not cards:
        return "heuristic", None

    top_sample = cards[:10]
    lines = []
    for c in top_sample:
        lines.append(
            f'- id="{c["id"]}" | cor="{c["priority"]}" | nome="{c["name"]}" | tamanho="{c["size_str"]}" | tipo="{c["reason_code"]}" | detalhe="{c["raw_detail"]}"'
        )

    system_prompt = (
        "Você é o Engenheiro de Armazenamento do AeroDisk Radar. "
        "Reescreva dicas curtíssimas, diretas e amigáveis em português do Brasil para cada item. "
        "Retorne EXCLUSIVAMENTE um JSON no formato: {\"tips\": {\"<id>\": \"<frase curta de até 130 caracteres explicando o porquê e quantos GB libera>\"}}."
    )
    user_prompt = (
        "Escreva 1 frase curta e prática para cada card abaixo:\n"
        + "\n".join(lines)
        + "\nRetorne somente o JSON."
    )

    ai_json, model_used = query_nvidia_json(user_prompt, system_prompt, timeout=14.0)
    if ai_json and isinstance(ai_json.get("tips"), dict):
        tips_map = ai_json["tips"]
        for card in top_sample:
            tip = tips_map.get(card["id"])
            if isinstance(tip, str) and len(tip.strip()) >= 12:
                card["ai_tip"] = tip.strip()
                card["ai_source"] = "nvidia"
        return "nvidia", model_used

    return "heuristic", None


class AdvisorScanJob:
    def __init__(self, scan_id: str, roots: List[str]) -> None:
        self.scan_id = scan_id
        self.roots = roots
        self.status: str = "running"  # running | done | error
        self.phase: str = "Analisando oportunidades de espaço em C: e D:..."
        self.started_at: float = time.time()
        self.finished_at: Optional[float] = None
        self.files_inspected: int = 0
        self.cards: List[Dict[str, Any]] = []
        self.ai_source: str = "heuristic"
        self.ai_model: Optional[str] = None
        self.error: Optional[str] = None
        self._lock = threading.RLock()

    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            elapsed = (self.finished_at or time.time()) - self.started_at
            green_cards = [c for c in self.cards if c["priority"] == "green"]
            yellow_cards = [c for c in self.cards if c["priority"] == "yellow"]
            red_cards = [c for c in self.cards if c["priority"] == "red"]
            green_bytes = sum(c["size_bytes"] for c in green_cards)
            yellow_bytes = sum(c["size_bytes"] for c in yellow_cards)
            red_bytes = sum(c["size_bytes"] for c in red_cards)

            ssd_c_green = [c for c in green_cards if c.get("drive") == "C:" and c.get("recommended_action", "delete") == "delete"]
            hd_d_green = [c for c in green_cards if c.get("drive") != "C:" and c.get("recommended_action", "delete") == "delete"]
            ssd_c_movable = [c for c in self.cards if c.get("drive") == "C:" and c.get("move_safety") == "green" and c.get("size_bytes", 0) >= 300 * 1024 * 1024]

            ssd_c_junk_bytes = sum(c["size_bytes"] for c in ssd_c_green)
            hd_d_junk_bytes = sum(c["size_bytes"] for c in hd_d_green)
            ssd_c_movable_bytes = sum(c["size_bytes"] for c in ssd_c_movable)
            ssd_c_junk_gb = round(ssd_c_junk_bytes / (1024 ** 3), 2)
            hd_d_junk_gb = round(hd_d_junk_bytes / (1024 ** 3), 2)
            ssd_c_movable_gb = round(ssd_c_movable_bytes / (1024 ** 3), 2)

            parts_summary: List[str] = []
            if ssd_c_green:
                parts_summary.append(f"SSD C: {_fmt_size(ssd_c_junk_bytes)} para limpar ({len(ssd_c_green)} itens)")
            if ssd_c_movable:
                parts_summary.append(f"{_fmt_size(ssd_c_movable_bytes)} seguros p/ mover ao HD D: ({len(ssd_c_movable)} itens)")
            if hd_d_green:
                parts_summary.append(f"HD D: {_fmt_size(hd_d_junk_bytes)} para limpar")

            if parts_summary:
                footer_summary = " • ".join(parts_summary)
            elif yellow_cards:
                footer_summary = f"SSD C: e D: sem lixo óbvio • {len(yellow_cards)} item(ns) (+30d/+60d) somando {_fmt_size(yellow_bytes)} para revisar"
            else:
                footer_summary = "SSD C: e Disco D: otimizados pelo Engenheiro de Armazenamento"

            return {
                "scan_id": self.scan_id,
                "status": self.status,
                "phase": self.phase,
                "files_inspected": self.files_inspected,
                "elapsed_seconds": round(elapsed, 2),
                "ai_source": self.ai_source,
                "ai_model": self.ai_model,
                "keep_alive": OLLAMA_KEEP_ALIVE,
                "counts": {
                    "total": len(self.cards),
                    "green": len(green_cards),
                    "yellow": len(yellow_cards),
                    "red": len(red_cards),
                    "ssd_c_green": len(ssd_c_green),
                    "hd_d_green": len(hd_d_green),
                    "ssd_c_movable": len(ssd_c_movable),
                },
                "ssd_c_junk_bytes": ssd_c_junk_bytes,
                "ssd_c_junk_gb": ssd_c_junk_gb,
                "ssd_c_junk_str": _fmt_size(ssd_c_junk_bytes),
                "ssd_c_movable_bytes": ssd_c_movable_bytes,
                "ssd_c_movable_gb": ssd_c_movable_gb,
                "ssd_c_movable_str": _fmt_size(ssd_c_movable_bytes),
                "hd_d_junk_bytes": hd_d_junk_bytes,
                "hd_d_junk_gb": hd_d_junk_gb,
                "hd_d_junk_str": _fmt_size(hd_d_junk_bytes),
                "footer_summary": footer_summary,
                "green_reclaimable_bytes": green_bytes,
                "green_reclaimable_gb": round(green_bytes / (1024 ** 3), 2),
                "yellow_reclaimable_bytes": yellow_bytes,
                "yellow_reclaimable_gb": round(yellow_bytes / (1024 ** 3), 2),
                "red_total_bytes": red_bytes,
                "red_total_gb": round(red_bytes / (1024 ** 3), 2),
                "total_reclaimable_bytes": green_bytes + yellow_bytes,
                "total_reclaimable_gb": round((green_bytes + yellow_bytes) / (1024 ** 3), 2),
                "cards": self.cards,
                "error": self.error,
            }


class SmartAdvisorEngine:
    """
    Generates prioritized Green / Yellow / Red recommendation cards across C: and D:,
    sorted by largest recoverable size (GB).
    """

    DOWNLOAD_INSTALLER_MIN_BYTES = 20 * 1024 * 1024  # 20 MB
    DOWNLOAD_INSTALLER_MIN_DAYS = 15
    TEMP_LARGE_MIN_BYTES = 35 * 1024 * 1024  # 35 MB
    DUP_MIN_BYTES = 250 * 1024 * 1024  # 250 MB (catches .pkg / ISOs / giant copies fast)
    STALE_YELLOW_MIN_BYTES = 500 * 1024 * 1024  # 500 MB
    STALE_YELLOW_MIN_DAYS = 60

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: Dict[str, AdvisorScanJob] = {}
        self._latest_job_id: Optional[str] = None

    def get_job(self, scan_id: str) -> Optional[AdvisorScanJob]:
        with self._lock:
            return self._jobs.get(scan_id)

    def get_latest_job(self) -> Optional[AdvisorScanJob]:
        with self._lock:
            if not self._latest_job_id:
                return None
            return self._jobs.get(self._latest_job_id)

    def start_scan(
        self,
        roots: List[str],
        is_dev_marker_fn: Callable[[str], bool],
        ai_game_match_fn: Callable[[str], Optional[str]],
    ) -> AdvisorScanJob:
        scan_id = uuid.uuid4().hex[:12]
        valid_roots = [_norm(r) for r in roots if os.path.exists(r)]
        job = AdvisorScanJob(scan_id=scan_id, roots=valid_roots)
        with self._lock:
            self._jobs[scan_id] = job
            self._latest_job_id = scan_id

        t = threading.Thread(
            target=self._run,
            args=(job, is_dev_marker_fn, ai_game_match_fn),
            daemon=True,
        )
        t.start()
        return job

    def _make_card(
        self,
        *,
        priority: str,
        badge_label: str,
        reason_code: str,
        name: str,
        path: str,
        is_dir: bool,
        size_bytes: int,
        days_since: int,
        last_accessed_str: str,
        ai_tip: str,
        raw_detail: str,
        os_locked: bool = False,
        dev_markers: Optional[List[str]] = None,
        category: str = "",
    ) -> Dict[str, Any]:
        norm_path = _norm(path)
        parent = _norm(os.path.dirname(norm_path.rstrip("\\")))
        drive = os.path.splitdrive(norm_path)[0].upper()
        is_best_ssd = priority == "green" and drive == "C:"
        mig_meta = _detect_ai_migration_meta(norm_path) if is_dir else {
            "can_migrate_to_d": False,
            "migrate_kind": None,
            "migrate_dest": None,
            "migrate_env_var": None,
        }
        move_meta = classify_move_to_d(
            path=norm_path,
            is_dir=is_dir,
            size_bytes=size_bytes,
            days_since_access=days_since,
            dev_shield=bool(dev_markers),
            category=category,
        )
        # Don't suggest moving pure disposable system/browser/build caches (those should be deleted)
        if reason_code in ("large_temp", "browser_or_build_cache", "rebuildable_build_cache", "duplicate_file"):
            move_meta["move_applicable"] = False
            move_meta["move_safety"] = None

        recommended_action = (
            "move"
            if (move_meta.get("move_applicable") and move_meta.get("move_safety") == "green" and reason_code in ("ai_or_games", "move_to_d_candidate"))
            else "delete"
        )
        # Strict consistency guard: card text & badge must ALWAYS match move_safety (never contradict red!)
        final_priority = priority
        final_badge = (
            "MOVER P/ HD D: • SSD C:"
            if recommended_action == "move" and priority == "green"
            else "MELHOR OPÇÃO • SSD C:"
            if is_best_ssd
            else badge_label
        )
        final_tip = ai_tip
        if mig_meta.get("can_migrate_to_d") and mig_meta.get("migrate_kind") == "ollama":
            if OLLAMA_HDD_SPEED_NOTE not in final_tip:
                final_tip = f"{final_tip} {OLLAMA_HDD_SPEED_NOTE}"
        if move_meta.get("move_applicable") and move_meta.get("move_safety") == "red":
            if reason_code == "move_to_d_candidate" or "melhor mover" in final_tip.lower():
                final_priority = "red"
                final_badge = "NÃO MOVER • MANTER NO SSD"
                final_tip = move_meta["move_reason"]
                is_best_ssd = False
        elif move_meta.get("move_applicable") and move_meta.get("move_safety") == "green" and reason_code == "move_to_d_candidate":
            final_priority = "green"
            final_badge = "MOVER COM SEGURANÇA • SSD C:"
            final_tip = move_meta["move_reason"]

        curation_label = (
            "Mover com Segurança p/ HD D:"
            if recommended_action == "move"
            else "Lixo Real • Melhor Opção SSD C:"
            if is_best_ssd
            else "Lixo Real • Seguro Excluir"
            if final_priority == "green"
            else "Cache de Build Reconstruível"
            if reason_code == "rebuildable_build_cache"
            else "Órfão / Sem Uso (+60d)"
            if final_priority == "yellow"
            else "Essencial / Projeto / IA (Presta)"
        )
        return {
            "id": uuid.uuid4().hex[:10],
            "priority": final_priority,  # "green" | "yellow" | "red"
            "badge_label": final_badge,
            "recommended_action": recommended_action,  # "delete" | "move"
            "curation_group": "nao_presta" if final_priority in ("green", "yellow") else "presta",
            "curation_label": curation_label,
            "is_best_ssd": is_best_ssd,
            "reason_code": reason_code,
            "name": name,
            "path": norm_path,
            "parent_path": parent,
            "drive": drive,
            "is_dir": is_dir,
            "size_bytes": size_bytes,
            "size_gb": round(size_bytes / (1024 ** 3), 2),
            "size_mb": round(size_bytes / (1024 ** 2), 1),
            "size_str": _fmt_size(size_bytes),
            "days_since_access": days_since,
            "last_accessed_str": last_accessed_str,
            "ai_tip": final_tip,
            "raw_detail": raw_detail,
            "ai_source": "heuristic",
            "os_locked": os_locked,
            "can_delete": not os_locked,
            "dev_markers": dev_markers or [],
            "category": category,
            **mig_meta,
            **move_meta,
        }

    def _run(
        self,
        job: AdvisorScanJob,
        is_dev_marker_fn: Callable[[str], bool],
        ai_game_match_fn: Callable[[str], Optional[str]],
    ) -> None:
        try:
            now = time.time()
            cards: List[Dict[str, Any]] = []
            seen_paths: Set[str] = set()
            user_profile = Path(os.environ.get("USERPROFILE", str(Path.home())))

            def _add_unique(card: Dict[str, Any]) -> None:
                key = card["path"].lower()
                if key not in seen_paths and card["size_bytes"] > 0:
                    seen_paths.add(key)
                    cards.append(card)

            # -----------------------------------------------------------------
            # STEP 1 (GREEN): Old Installers/Archives (> 15 days) in Downloads
            # -----------------------------------------------------------------
            with job._lock:
                job.phase = "1/4 Verificando instaladores antigos (> 15 dias) em Downloads e temporários..."

            download_dirs = [user_profile / "Downloads", Path("D:\\Downloads")]
            for ddir in download_dirs:
                if not ddir.exists() or not ddir.is_dir():
                    continue
                try:
                    with os.scandir(ddir) as it:
                        for entry in it:
                            try:
                                if not entry.is_file(follow_symlinks=False):
                                    continue
                                job.files_inspected += 1
                                ext = os.path.splitext(entry.name.lower())[1]
                                if ext not in INSTALLER_ARCHIVE_EXTS:
                                    continue
                                st = entry.stat(follow_symlinks=False)
                                eff_ts = max(st.st_mtime, st.st_atime)
                                days = max(0, int((now - eff_ts) / 86400))
                                if st.st_size >= self.DOWNLOAD_INSTALLER_MIN_BYTES and days >= self.DOWNLOAD_INSTALLER_MIN_DAYS:
                                    sz_s = _fmt_size(st.st_size)
                                    _add_unique(
                                        self._make_card(
                                            priority="green",
                                            badge_label="SEGURO EXCLUIR",
                                            reason_code="old_installer",
                                            name=entry.name,
                                            path=entry.path,
                                            is_dir=False,
                                            size_bytes=st.st_size,
                                            days_since=days,
                                            last_accessed_str=datetime.fromtimestamp(eff_ts).strftime("%d/%m/%Y"),
                                            ai_tip=f"Exclua este instalador/arquivo ({ext}) parado em Downloads há {days} dias para liberar {sz_s} sem afetar programas já instalados.",
                                            raw_detail=f"Instalador/arquivo {ext} em Downloads sem uso há {days} dias",
                                            category="Instaladores Antigos",
                                        )
                                    )
                            except OSError:
                                continue
                except OSError:
                    continue

            # -----------------------------------------------------------------
            # STEP 2 (GREEN): Large Temp / CrashDump / Cache files
            # -----------------------------------------------------------------
            temp_dirs = [
                Path(os.environ.get("TEMP", "")),
                Path(os.environ.get("SystemRoot", "C:\\Windows")) / "Temp",
                Path(os.environ.get("LOCALAPPDATA", "")) / "CrashDumps",
            ]
            for tdir in temp_dirs:
                if not tdir.exists() or not tdir.is_dir():
                    continue
                try:
                    with os.scandir(tdir) as it:
                        for entry in it:
                            try:
                                if entry.is_symlink():
                                    continue
                                job.files_inspected += 1
                                if entry.is_file(follow_symlinks=False):
                                    st = entry.stat(follow_symlinks=False)
                                    age_sec = now - st.st_mtime
                                    if st.st_size >= self.TEMP_LARGE_MIN_BYTES and age_sec > 3600:
                                        sz_s = _fmt_size(st.st_size)
                                        days = max(0, int(age_sec / 86400))
                                        _add_unique(
                                            self._make_card(
                                                priority="green",
                                                badge_label="SEGURO EXCLUIR",
                                                reason_code="large_temp",
                                                name=entry.name,
                                                path=entry.path,
                                                is_dir=False,
                                                size_bytes=st.st_size,
                                                days_since=days,
                                                last_accessed_str=datetime.fromtimestamp(st.st_mtime).strftime("%d/%m/%Y"),
                                                ai_tip=f"Arquivo temporário grande ({sz_s}) acumulado em cache temporário — pode ser removido com 100% de segurança.",
                                                raw_detail="Arquivo temporário grande em pasta Temp/CrashDumps",
                                                category="Temporários",
                                            )
                                        )
                            except OSError:
                                continue
                except OSError:
                    continue

            # -----------------------------------------------------------------
            # STEP 2B (GREEN): Safe Browser & Build/Package Caches on SSD C:
            # -----------------------------------------------------------------
            if any(r.lower() in ("c:", "c:\\") for r in job.roots):
                local_app = Path(os.environ.get("LOCALAPPDATA", ""))
                roaming_app = Path(os.environ.get("APPDATA", ""))
                cache_targets = [
                    (local_app / "Google" / "Chrome" / "User Data" / "Default" / "Cache" / "Cache_Data", "Cache do Navegador Chrome"),
                    (local_app / "Google" / "Chrome" / "User Data" / "Default" / "Code Cache", "Code Cache do Chrome"),
                    (local_app / "Microsoft" / "Edge" / "User Data" / "Default" / "Cache" / "Cache_Data", "Cache do Navegador Edge"),
                    (local_app / "Microsoft" / "Edge" / "User Data" / "Default" / "Code Cache", "Code Cache do Edge"),
                    (local_app / "pip" / "cache", "Cache de Pacotes Python (pip)"),
                    (local_app / "npm-cache", "Cache de Build Node (npm-cache)"),
                    (roaming_app / "npm-cache", "Cache de Build Node (npm-cache)"),
                    (local_app / "Yarn" / "Cache", "Cache de Build Yarn"),
                    (local_app / "D3DSCache", "Cache de Shaders DirectX"),
                    (local_app / "NVIDIA" / "DXCache", "Cache de Shaders NVIDIA"),
                ]
                for cpath, clabel in cache_targets:
                    if not cpath.exists() or not cpath.is_dir():
                        continue
                    sz, fc, lts = _quick_dir_size_and_age(str(cpath), max_entries=6000)
                    job.files_inspected += fc
                    if sz >= 80 * 1024 * 1024:  # >= 80 MB
                        sz_s = _fmt_size(sz)
                        days = max(0, int((now - lts) / 86400)) if lts > 0 else 0
                        _add_unique(
                            self._make_card(
                                priority="green",
                                badge_label="MELHOR OPÇÃO • SSD C:",
                                reason_code="browser_or_build_cache",
                                name=clabel,
                                path=str(cpath),
                                is_dir=True,
                                size_bytes=sz,
                                days_since=days,
                                last_accessed_str=datetime.fromtimestamp(lts).strftime("%d/%m/%Y") if lts > 0 else "--",
                                ai_tip=f"Melhor opção para liberar {sz_s} no SSD sem prejudicar nenhum programa ({clabel} é recriado automaticamente).",
                                raw_detail=f"{clabel} regenerável no SSD C: ({sz_s})",
                                category="Cache de Build/Navegador",
                            )
                        )

            # -----------------------------------------------------------------
            # STEP 3 (GREEN + YELLOW + RED): Smart Walk across C: & D:
            # -----------------------------------------------------------------
            with job._lock:
                job.phase = "2/4 Mapeando duplicatas (BLAKE2b), pastas +60 dias e projetos/IA..."

            size_buckets: Dict[int, List[Tuple[str, str, float]]] = defaultdict(list)
            scan_dir_targets: List[Tuple[str, int]] = []

            # Build focused high-value roots on C:\ (user profile + C:\) and full top levels of D:\
            for root in job.roots:
                rl = root.lower()
                if rl in ("c:", "c:\\"):
                    # Scan user home folders + C:\ top level (excluding Windows internals for speed)
                    scan_dir_targets.append((str(user_profile), 3))
                    try:
                        with os.scandir(root) as it:
                            for entry in it:
                                try:
                                    if not entry.is_dir(follow_symlinks=False) or entry.is_symlink():
                                        continue
                                    el = entry.name.lower()
                                    if el in DUP_SKIP_DIR_NAMES or el in ("users", "windows", "program files", "program files (x86)", "programdata"):
                                        continue
                                    scan_dir_targets.append((entry.path, 3))
                                except OSError:
                                    continue
                    except OSError:
                        pass
                else:
                    scan_dir_targets.append((root, 4))

            visited_dirs: Set[str] = set()
            for start_dir, max_depth in scan_dir_targets:
                if not os.path.exists(start_dir):
                    continue
                stack = [(start_dir, 0)]
                while stack:
                    cur, depth = stack.pop()
                    cur_l = _norm(cur).lower()
                    if cur_l in visited_dirs:
                        continue
                    visited_dirs.add(cur_l)
                    try:
                        entries = list(os.scandir(cur))
                    except OSError:
                        continue

                    # Hard skip Gamer & Saves folders completely — NEVER suggest moving or deleting them!
                    if is_gamer_saves_protected(cur):
                        continue

                    # Check if this directory itself is a Protected Project or AI/Game folder
                    dir_name = os.path.basename(cur.rstrip("\\")) or cur
                    dev_markers = [e.name for e in entries if is_dev_marker_fn(e.name)]
                    ai_match = ai_game_match_fn(cur)
                    is_ai_named = any(k in dir_name.lower() for k in AI_FOLDER_KEYWORDS)

                    if depth >= 1 and (ai_match or is_ai_named):
                        sz, _fc, lts = _quick_dir_size_and_age(cur)
                        if sz >= 150 * 1024 * 1024:
                            days = max(0, int((now - lts) / 86400)) if lts > 0 else 0
                            label = ai_match or f"Modelos IA ({dir_name})"
                            _add_unique(
                                self._make_card(
                                    priority="red",
                                    badge_label="RISCO CRÍTICO • IA / JOGOS",
                                    reason_code="ai_or_games",
                                    name=dir_name,
                                    path=cur,
                                    is_dir=True,
                                    size_bytes=sz,
                                    days_since=days,
                                    last_accessed_str=datetime.fromtimestamp(lts).strftime("%d/%m/%Y") if lts > 0 else "--",
                                    ai_tip=f"Pasta blindada de {label} ({_fmt_size(sz)}). Excluir removerá modelos locais ou arquivos pesados de jogos.",
                                    raw_detail=f"Biblioteca {label} ({_fmt_size(sz)}, {days}d sem acesso)",
                                    os_locked=False,
                                    category="Modelos IA / Jogos",
                                )
                            )
                        # Still scan inside for giant duplicate files (.pkg / .gguf), but don't mark subfolders as yellow stale
                        for e in entries:
                            try:
                                if e.is_file(follow_symlinks=False):
                                    st = e.stat(follow_symlinks=False)
                                    job.files_inspected += 1
                                    if st.st_size >= self.DUP_MIN_BYTES:
                                        size_buckets[st.st_size].append((e.path, e.name, st.st_mtime))
                                elif e.is_dir(follow_symlinks=False) and depth < max_depth and not e.is_symlink():
                                    st = e.stat(follow_symlinks=False)
                                    if not (getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT):
                                        stack.append((e.path, depth + 1))
                            except OSError:
                                continue
                        continue

                    if depth >= 1 and dev_markers:
                        sz, _fc, lts = _quick_dir_size_and_age(cur)
                        src_mtime = _project_source_last_modified(cur)
                        proj_days = max(0, int((now - src_mtime) / 86400)) if src_mtime > 0 else 0

                        # 3. Detect inactive project rebuildable build caches (> 30 days unmodified)
                        if proj_days > INACTIVE_PROJECT_BUILD_CACHE_DAYS:
                            for entry in entries:
                                try:
                                    if not entry.is_dir(follow_symlinks=False) or entry.is_symlink():
                                        continue
                                    if entry.name.lower() in REBUILDABLE_BUILD_CACHE_NAMES:
                                        csz, _cfc, clts = _quick_dir_size_and_age(entry.path, max_entries=12000)
                                        if csz >= INACTIVE_BUILD_CACHE_MIN_BYTES:
                                            csz_s = _fmt_size(csz)
                                            _add_unique(
                                                self._make_card(
                                                    priority="yellow",
                                                    badge_label="ATENÇÃO • CACHE RECONSTRUÍVEL",
                                                    reason_code="rebuildable_build_cache",
                                                    name=f"{dir_name}\\{entry.name}",
                                                    path=entry.path,
                                                    is_dir=True,
                                                    size_bytes=csz,
                                                    days_since=proj_days,
                                                    last_accessed_str=datetime.fromtimestamp(src_mtime).strftime("%d/%m/%Y") if src_mtime > 0 else "--",
                                                    ai_tip=f"Cache de build '{entry.name}' ({csz_s}) em projeto inativo há {proj_days} dias — apague apenas estes pacotes mantendo todo o seu código-fonte intacto.",
                                                    raw_detail=f"Cache reconstruível {entry.name} em projeto parado há {proj_days} dias",
                                                    category="Cache Reconstruível",
                                                )
                                            )
                                except OSError:
                                    continue

                        if sz >= 150 * 1024 * 1024:
                            days = max(0, int((now - max(lts, src_mtime)) / 86400)) if max(lts, src_mtime) > 0 else 0
                            m_str = ", ".join(dev_markers[:3])
                            age_note = f" sem abertura há {proj_days} dias" if proj_days >= 30 else " ativo recentemente"
                            _add_unique(
                                self._make_card(
                                    priority="red",
                                    badge_label="RISCO CRÍTICO • PROJETO",
                                    reason_code="dev_project",
                                    name=dir_name,
                                    path=cur,
                                    is_dir=True,
                                    size_bytes=sz,
                                    days_since=proj_days,
                                    last_accessed_str=datetime.fromtimestamp(src_mtime or lts).strftime("%d/%m/%Y") if (src_mtime or lts) > 0 else "--",
                                    ai_tip=f"Projeto de desenvolvimento ({m_str}){age_note} ocupando {_fmt_size(sz)}. Verifique se já está no Git antes de apagar.",
                                    raw_detail=f"Projeto Dev ({m_str}) {age_note}",
                                    os_locked=False,
                                    dev_markers=dev_markers[:5],
                                    category="Projeto Protegido",
                                )
                            )
                        continue

                    # Regular folder: collect giant files for duplicate detection & check stale yellow items
                    for entry in entries:
                        try:
                            if entry.is_symlink():
                                continue
                            ename_l = entry.name.lower()
                            if entry.is_file(follow_symlinks=False):
                                job.files_inspected += 1
                                if ename_l in DUP_SKIP_FILE_NAMES:
                                    continue
                                st = entry.stat(follow_symlinks=False)
                                if st.st_size >= self.DUP_MIN_BYTES:
                                    size_buckets[st.st_size].append((entry.path, entry.name, st.st_mtime))
                                # Yellow: standalone file > 500 MB untouched > 60 days
                                eff_ts = max(st.st_mtime, st.st_atime)
                                days = max(0, int((now - eff_ts) / 86400))
                                entry_drive = os.path.splitdrive(entry.path)[0].upper()
                                if st.st_size >= self.STALE_YELLOW_MIN_BYTES and days >= self.STALE_YELLOW_MIN_DAYS:
                                    if entry.path.lower() not in seen_paths and not is_os_hard_locked(entry.path) and not is_gamer_saves_protected(entry.path):
                                        sz_s = _fmt_size(st.st_size)
                                        _add_unique(
                                            self._make_card(
                                                priority="yellow",
                                                badge_label=f"ATENÇÃO • +{days} DIAS SEM USO",
                                                reason_code="stale_file",
                                                name=entry.name,
                                                path=entry.path,
                                                is_dir=False,
                                                size_bytes=st.st_size,
                                                days_since=days,
                                                last_accessed_str=datetime.fromtimestamp(eff_ts).strftime("%d/%m/%Y"),
                                                ai_tip=f"Arquivo pesado ({sz_s}) sem uso há {days} dias. Revise no Radar ou mova para o HD D: para liberar o SSD.",
                                                raw_detail=f"Arquivo grande sem acesso há {days} dias",
                                                category="Esquecido (+60d)",
                                            )
                                        )
                                # Large > 300 MB file on SSD C: — check exact move_safety BEFORE creating card (zero contradiction!)
                                elif entry_drive == "C:" and st.st_size >= 300 * 1024 * 1024 and os.path.splitext(ename_l)[1] in MOVE_GREEN_EXTS:
                                    if entry.path.lower() not in seen_paths and not is_os_hard_locked(entry.path) and not is_gamer_saves_protected(entry.path):
                                        sz_s = _fmt_size(st.st_size)
                                        cat_guess = (
                                            "Mídia/Vídeos"
                                            if os.path.splitext(ename_l)[1] in {".mp4", ".mkv", ".mov", ".avi", ".webm"}
                                            else "Instaladores/ISO"
                                        )
                                        mv = classify_move_to_d(
                                            path=entry.path,
                                            is_dir=False,
                                            size_bytes=st.st_size,
                                            days_since_access=days,
                                            dev_shield=False,
                                            category=cat_guess,
                                        )
                                        ms = mv.get("move_safety") or "yellow"
                                        _add_unique(
                                            self._make_card(
                                                priority=ms,
                                                badge_label=mv.get("move_badge") or "MOVER P/ HD D: • SSD C:",
                                                reason_code="move_to_d_candidate" if ms == "green" else "protected_cli_or_app",
                                                name=entry.name,
                                                path=entry.path,
                                                is_dir=False,
                                                size_bytes=st.st_size,
                                                days_since=days,
                                                last_accessed_str=datetime.fromtimestamp(eff_ts).strftime("%d/%m/%Y"),
                                                ai_tip=mv.get("move_reason") or f"Arquivo ({sz_s}) no SSD C:.",
                                                raw_detail=f"Arquivo ({sz_s}) no SSD C: — {mv.get('move_badge', '')}",
                                                category=cat_guess if ms != "red" else "Ferramenta CLI / App",
                                            )
                                        )
                            elif entry.is_dir(follow_symlinks=False):
                                if ename_l in DUP_SKIP_DIR_NAMES or ename_l in ("appdata", "node_modules", ".git"):
                                    # Special check for .cache\huggingface inside AppData or user home
                                    if ename_l == ".cache":
                                        stack.append((entry.path, depth + 1))
                                    continue
                                st = entry.stat(follow_symlinks=False)
                                if getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                                    continue
                                if depth < max_depth:
                                    stack.append((entry.path, depth + 1))
                                elif depth == max_depth:
                                    # Evaluate leaf folder for stale yellow (> 500 MB & > 60 days)
                                    if not is_os_hard_locked(entry.path) and not ai_game_match_fn(entry.path) and not is_gamer_saves_protected(entry.path):
                                        sz, _fc, lts = _quick_dir_size_and_age(entry.path, max_entries=3000)
                                        days = max(0, int((now - lts) / 86400)) if lts > 0 else 0
                                        if sz >= self.STALE_YELLOW_MIN_BYTES and days >= self.STALE_YELLOW_MIN_DAYS:
                                            _add_unique(
                                                self._make_card(
                                                    priority="yellow",
                                                    badge_label=f"ATENÇÃO • +{days} DIAS SEM USO",
                                                    reason_code="stale_folder",
                                                    name=entry.name,
                                                    path=entry.path,
                                                    is_dir=True,
                                                    size_bytes=sz,
                                                    days_since=days,
                                                    last_accessed_str=datetime.fromtimestamp(lts).strftime("%d/%m/%Y") if lts > 0 else "--",
                                                    ai_tip=f"Pasta esquecida com {_fmt_size(sz)} sem modificações há {days} dias. Inspecione no Radar antes de remover.",
                                                    raw_detail=f"Pasta > 500 MB parada há {days} dias",
                                                    category="Esquecido (+60d)",
                                                )
                                            )
                        except OSError:
                            continue

            # Also explicitly check %USERPROFILE%\.cache\huggingface and %USERPROFILE%\.ollama (AI models only; Gamer/Saves never suggested)
            for special_path, special_label in (
                (user_profile / ".ollama", "Modelos IA Local (.ollama)"),
                (user_profile / ".cache" / "huggingface", "Modelos IA (HuggingFace)"),
            ):
                sp_norm = _norm(str(special_path))
                if special_path.exists() and sp_norm.lower() not in seen_paths:
                    sz, _fc, lts = _quick_dir_size_and_age(sp_norm)
                    if sz >= 100 * 1024 * 1024:
                        days = max(0, int((now - lts) / 86400)) if lts > 0 else 0
                        _add_unique(
                            self._make_card(
                                priority="red",
                                badge_label="RISCO CRÍTICO • IA / JOGOS",
                                reason_code="ai_or_games",
                                name=special_path.name,
                                path=sp_norm,
                                is_dir=True,
                                size_bytes=sz,
                                days_since=days,
                                last_accessed_str=datetime.fromtimestamp(lts).strftime("%d/%m/%Y") if lts > 0 else "--",
                                ai_tip=f"{special_label} ocupando {_fmt_size(sz)}. Mantido protegido por padrão — exclua somente se quiser baixar novamente.",
                                raw_detail=f"{special_label} ({_fmt_size(sz)})",
                                os_locked=False,
                                category="Modelos IA / Jogos",
                            )
                        )

            # -----------------------------------------------------------------
            # STEP 4 (GREEN): BLAKE2b Duplicate Files (including redundant .pkg!)
            # -----------------------------------------------------------------
            with job._lock:
                job.phase = "3/4 Validando duplicatas e cópias redundantes (.pkg / ISOs) via BLAKE2b..."

            hash_groups: Dict[Tuple[int, str], List[Tuple[str, str, float]]] = defaultdict(list)
            for sz, flist in size_buckets.items():
                if len(flist) < 2:
                    continue
                for fpath, fname, mtime in flist:
                    digest = compute_fast_edge_blake2b(fpath, sz)
                    if digest:
                        hash_groups[(sz, digest)].append((fpath, fname, mtime))

            for (sz, _digest), copies in hash_groups.items():
                if len(copies) < 2:
                    continue
                # Keep copy on D: preferentially so we suggest deleting the copy on SSD C:
                copies.sort(
                    key=lambda x: (1 if os.path.splitdrive(x[0])[0].upper() != "C:" else 0, x[2]),
                    reverse=True,
                )
                keeper_path, _keeper_name, _ = copies[0]
                keeper_drive = os.path.splitdrive(keeper_path)[0].upper()
                for dup_path, dup_name, dup_mtime in copies[1:]:
                    dup_low = _norm(dup_path).lower()
                    if (
                        is_os_hard_locked(dup_path)
                        or is_gamer_saves_protected(dup_path)
                        or ai_game_match_fn(dup_path)
                        or any(k in dup_low for k in AI_FOLDER_KEYWORDS)
                        or "ia_portatil" in dup_low
                    ):
                        continue
                    dup_drive = os.path.splitdrive(dup_path)[0].upper()
                    sz_s = _fmt_size(sz)
                    is_pkg = dup_name.lower().endswith(".pkg")
                    if dup_drive == "C:" and keeper_drive != "C:":
                        tip = f"Exclua este arquivo: é uma cópia duplicada no SSD C: ({sz_s}) — outra cópia idêntica já está salva no Disco {keeper_drive} e não vai interferir em nada."
                    elif is_pkg:
                        tip = f"Exclua esta cópia redundante de pacote .pkg ({sz_s}) — já existe uma cópia idêntica em {keeper_drive}, liberando espaço sem perder o jogo."
                    else:
                        tip = f"Exclua este: é uma cópia duplicada idêntica ({sz_s}) e não vai interferir em nada."
                    days = max(0, int((now - dup_mtime) / 86400))
                    # Replace any yellow card for the same path with higher-confidence green duplicate card
                    seen_paths.discard(_norm(dup_path).lower())
                    cards = [c for c in cards if c["path"].lower() != _norm(dup_path).lower()]
                    _add_unique(
                        self._make_card(
                            priority="green",
                            badge_label="SEGURO EXCLUIR",
                            reason_code="duplicate_file",
                            name=dup_name,
                            path=dup_path,
                            is_dir=False,
                            size_bytes=sz,
                            days_since=days,
                            last_accessed_str=datetime.fromtimestamp(dup_mtime).strftime("%d/%m/%Y"),
                            ai_tip=tip,
                            raw_detail=f"Duplicata exata via BLAKE2b (outra cópia em {keeper_path})",
                            category="Duplicata Confirmada",
                        )
                    )

            # 1. Hierarchy Deduplication: hide internal subfolders when parent folder is already listed
            cards = _deduplicate_hierarchy(cards)

            # Refine top SSD C: green tips to use crystal-clear Storage Engineer phrasing
            for c in cards:
                if (
                    c["priority"] == "green"
                    and c["drive"] == "C:"
                    and c.get("recommended_action") != "move"
                    and not c["ai_tip"].startswith("Melhor opção")
                    and not c["ai_tip"].startswith("É melhor mover")
                ):
                    c["ai_tip"] = f"Melhor opção para liberar {c['size_str']} no SSD sem prejudicar nenhum programa — {c['raw_detail']}."
                elif c.get("can_migrate_to_d"):
                    c["ai_tip"] = f"Modelos de IA ocupando {c['size_str']} no SSD C:. Use 'Mover com Segurança para HD D:' para mover para {c['migrate_dest']} e definir {c['migrate_env_var']} sem perder os modelos."

            # Curated Smart Ranking:
            # 0: Green on SSD C: (Best Options for SSD first!)
            # 1: Green on Disco D:
            # 2: Yellow (+60d orphan) on SSD C:
            # 3: Yellow (+60d orphan) on Disco D:
            # 4: Red ("O que presta" - Active Projects / AI Models) on C: then D:
            def _curator_rank(c: Dict[str, Any]) -> Tuple[int, int]:
                prio = c["priority"]
                is_c = c.get("drive") == "C:"
                if prio == "green":
                    tier = 0 if is_c else 1
                elif prio == "yellow":
                    tier = 2 if is_c else 3
                else:
                    tier = 4 if is_c else 5
                return (tier, -int(c["size_bytes"]))

            cards.sort(key=_curator_rank)
            cards = cards[:80]

            # Step 5: Fast external NVIDIA API refinement (with safe local heuristic fallback)
            with job._lock:
                job.phase = "4/4 Redigindo explicações claras via NVIDIA API..."

            ai_src, ai_mod = _enrich_cards_with_nvidia(cards)

            with job._lock:
                job.cards = cards
                job.ai_source = ai_src
                job.ai_model = ai_mod
                job.phase = "Recomendações prontas!"
                job.status = "done"
                job.finished_at = time.time()
        except Exception as exc:
            with job._lock:
                job.status = "error"
                job.error = str(exc)
                job.finished_at = time.time()

    def remove_deleted_path(self, deleted_path: str) -> int:
        norm_l = _norm(deleted_path).lower()
        prefix = norm_l.rstrip("\\") + "\\"
        removed_bytes = 0
        with self._lock:
            for job in self._jobs.values():
                with job._lock:
                    kept = []
                    for c in job.cards:
                        if c["path"].lower() == norm_l or c["path"].lower().startswith(prefix):
                            if c["path"].lower() == norm_l:
                                removed_bytes = max(removed_bytes, int(c.get("size_bytes", 0)))
                        else:
                            kept.append(c)
                    job.cards = kept
        return removed_bytes


advisor_engine = SmartAdvisorEngine()
