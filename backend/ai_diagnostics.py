r"""
AeroDisk Radar — Local AI Diagnostics & Giant Duplicate Engine
- Local Ollama API Client (http://localhost:11434/api/generate) with strict "keep_alive": "2m"
- Automatic Heuristic Fallback when Ollama is offline or has no local models
- Feature 1: Bubble AI Auditor ("Explicar e Avaliar Risco com IA")
- Feature 2: Giant Duplicate Scanner (> 500 MB) using fast 64KB head + 64KB tail BLAKE2b hashing
- Feature 3: Instant Bottleneck X-Ray ("Diagnosticar Lentidão") & Safe 1-Click Relief
"""

from __future__ import annotations

import hashlib
import heapq
import http.client
import json
import os
import re
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import psutil

OLLAMA_BASE_URL = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
OLLAMA_KEEP_ALIVE = "2m"
CHUNK_SIZE = 64 * 1024  # 64 KB head + 64 KB tail
FILE_ATTRIBUTE_REPARSE_POINT = 0x0400

PREFERRED_MODEL_PREFIXES = (
    "llama3.2",
    "qwen2.5",
    "qwen3",
    "gemma2",
    "gemma3",
    "phi3",
    "phi4",
    "mistral",
    "llama3.1",
    "llama3",
    "deepseek",
)

DUP_SKIP_DIR_NAMES: Set[str] = {
    "$recycle.bin",
    "system volume information",
    "winsxs",
    "installer",
    "servicing",
    "$windows.~bt",
    "$windows.~ws",
    "config.msi",
    "recovery",
}

DUP_SKIP_FILE_NAMES: Set[str] = {
    "pagefile.sys",
    "hiberfil.sys",
    "swapfile.sys",
    "dumpstack.log.tmp",
}


# =============================================================================
# OLLAMA LOCAL API CLIENT (STRICT keep_alive="2m" + HEURISTIC FALLBACK)
# =============================================================================


OLLAMA_PROCESS_NAMES: Set[str] = {
    "ollama.exe",
    "ollama app.exe",
    "ollama_llama_server.exe",
    "llama-server.exe",
}

_OLLAMA_HTTP_LOCK = threading.Lock()
_OLLAMA_HTTP_CONN: Optional[http.client.HTTPConnection] = None
_OLLAMA_PARSED = urllib.parse.urlparse(OLLAMA_BASE_URL)
_OLLAMA_HOST = _OLLAMA_PARSED.hostname or "127.0.0.1"
_OLLAMA_PORT = _OLLAMA_PARSED.port or (443 if _OLLAMA_PARSED.scheme == "https" else 11434)
_OLLAMA_RAM_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}


def _ollama_http_request(
    method: str,
    path: str,
    body: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 1.5,
) -> Tuple[int, bytes]:
    """Reuses a persistent keep-alive HTTPConnection to the local Ollama server."""
    global _OLLAMA_HTTP_CONN
    req_headers = {"Connection": "keep-alive", **(headers or {})}
    with _OLLAMA_HTTP_LOCK:
        for attempt in range(2):
            try:
                if _OLLAMA_HTTP_CONN is None:
                    _OLLAMA_HTTP_CONN = http.client.HTTPConnection(_OLLAMA_HOST, _OLLAMA_PORT, timeout=timeout)
                else:
                    _OLLAMA_HTTP_CONN.timeout = timeout
                    if _OLLAMA_HTTP_CONN.sock is not None:
                        _OLLAMA_HTTP_CONN.sock.settimeout(timeout)
                _OLLAMA_HTTP_CONN.request(method, path, body=body, headers=req_headers)
                resp = _OLLAMA_HTTP_CONN.getresponse()
                data = resp.read()
                return resp.status, data
            except Exception:
                try:
                    if _OLLAMA_HTTP_CONN is not None:
                        _OLLAMA_HTTP_CONN.close()
                except Exception:
                    pass
                _OLLAMA_HTTP_CONN = None
                if attempt == 1:
                    raise
    raise ConnectionError("Falha na conexão persistente com Ollama.")


def get_ollama_ram_usage(cache_ttl: float = 10.0) -> Dict[str, Any]:
    """Measures real-time RSS memory consumed by local Ollama processes with lightweight TTL cache."""
    now = time.time()
    cached = _OLLAMA_RAM_CACHE.get("data")
    if cached is not None and (now - float(_OLLAMA_RAM_CACHE.get("ts", 0.0))) < cache_ttl:
        return cached

    total_bytes = 0
    proc_count = 0
    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            pname = (proc.info.get("name") or "").lower()
            if pname in OLLAMA_PROCESS_NAMES:
                mem = proc.info.get("memory_info")
                if mem:
                    total_bytes += int(mem.rss)
                proc_count += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    ram_mb = round(total_bytes / (1024 ** 2), 1)
    ram_gb = round(total_bytes / (1024 ** 3), 2)
    ram_str = f"{ram_gb:.2f} GB" if ram_gb >= 1.0 else f"{ram_mb:.0f} MB"
    result = {
        "ram_bytes": total_bytes,
        "ram_mb": ram_mb,
        "ram_gb": ram_gb,
        "ram_str": ram_str,
        "process_count": proc_count,
    }
    _OLLAMA_RAM_CACHE["ts"] = now
    _OLLAMA_RAM_CACHE["data"] = result
    return result


def get_ollama_status(timeout: float = 1.2) -> Dict[str, Any]:
    """Probes local Ollama service using persistent HTTP session, measures RAM, and selects best model."""
    ram_usage = get_ollama_ram_usage(cache_ttl=6.0)
    try:
        status_code, raw_bytes = _ollama_http_request("GET", "/api/tags", timeout=timeout)
        if status_code != 200:
            raise ConnectionError(f"HTTP {status_code}")
        payload = json.loads(raw_bytes.decode("utf-8", errors="ignore"))
        models = [m.get("name", "") for m in payload.get("models", []) if m.get("name")]
        if not models:
            return {
                "online": True,
                "has_models": False,
                "selected_model": None,
                "models": [],
                "keep_alive": OLLAMA_KEEP_ALIVE,
                **ram_usage,
            }

        selected = models[0]
        for pref in PREFERRED_MODEL_PREFIXES:
            match = next((m for m in models if m.lower().startswith(pref)), None)
            if match:
                selected = match
                break

        return {
            "online": True,
            "has_models": True,
            "selected_model": selected,
            "models": models[:12],
            "keep_alive": OLLAMA_KEEP_ALIVE,
            **ram_usage,
        }
    except Exception:
        return {
            "online": False,
            "has_models": False,
            "selected_model": None,
            "models": [],
            "keep_alive": OLLAMA_KEEP_ALIVE,
            **ram_usage,
        }


def _extract_json_object(raw: str) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    text = raw.strip()
    # Strip markdown code fences if present
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        # Try finding outermost braces
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(text[start : end + 1])
                return parsed if isinstance(parsed, dict) else None
            except Exception:
                return None
    return None


def query_ollama_json(
    prompt: str,
    system_prompt: str,
    model_override: Optional[str] = None,
    timeout: float = 24.0,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """
    Sends a structured JSON generation request to http://localhost:11434/api/generate
    with strict keep_alive="2m" so model weights unload automatically after 2 minutes.
    Returns (parsed_json_or_none, model_name_or_none).
    """
    status = get_ollama_status(timeout=1.2)
    if not status["online"] or not status["has_models"]:
        return None, None

    model = model_override or status["selected_model"]
    if not model:
        return None, None

    body = json.dumps(
        {
            "model": model,
            "system": system_prompt,
            "prompt": prompt,
            "stream": False,
            "think": False,
            "format": "json",
            "keep_alive": OLLAMA_KEEP_ALIVE,
            "options": {
                "temperature": 0.15,
                "num_predict": 240,
            },
        }
    ).encode("utf-8")

    try:
        status_code, raw_bytes = _ollama_http_request(
            "POST",
            "/api/generate",
            body=body,
            headers={"Content-Type": "application/json"},
            timeout=timeout,
        )
        if status_code == 200:
            data = json.loads(raw_bytes.decode("utf-8", errors="ignore"))
            raw_response = data.get("response", "")
            parsed = _extract_json_object(raw_response)
            if parsed is not None:
                return parsed, model
    except Exception:
        pass
    return None, None


# =============================================================================
# FEATURE 1: BUBBLE AI AUDITOR ("Explicar e Avaliar Risco com IA")
# =============================================================================


def _collect_lightweight_metadata(
    target_path: str,
    is_dev_marker_fn: Callable[[str], bool],
    ai_game_match_fn: Callable[[str], Optional[str]],
    system_names: Set[str],
    max_entries_sample: int = 2200,
) -> Dict[str, Any]:
    """
    Collects fast lightweight metadata for a folder or file:
    - Name, path, size, last access date & days since access
    - Predominant file extensions
    - Sample of the 10 largest files (name + size)
    - Dev/AI/System protection flags
    """
    norm = os.path.normpath(target_path)
    if len(norm) == 2 and norm[1] == ":":
        norm += "\\"
    name = os.path.basename(norm.rstrip("\\")) or norm
    is_dir = os.path.isdir(norm)
    now_ts = time.time()

    ai_game_label = ai_game_match_fn(norm) or ""
    low_norm = norm.lower().rstrip("\\")
    is_sys = (
        low_norm in {"c:", "d:", "c:\\windows", "c:\\program files", "c:\\program files (x86)", "c:\\programdata", "c:\\users"}
        or low_norm.startswith("c:\\windows\\")
        or name.lower() in system_names
    )

    ext_counter: Counter[str] = Counter()
    dev_markers: List[str] = []
    top_heap: List[Tuple[int, str]] = []  # min-heap of size 10 -> (size_bytes, display_name)
    total_bytes = 0
    file_count = 0
    max_ts = 0.0
    truncated = False

    if not is_dir:
        try:
            st = os.stat(norm)
            total_bytes = st.st_size
            file_count = 1
            max_ts = max(st.st_atime, st.st_mtime)
            ext = os.path.splitext(name.lower())[1] or "(sem extensão)"
            ext_counter[ext] = 1
            top_heap.append((st.st_size, name))
        except OSError:
            pass
    else:
        stack = [(norm, 0)]
        visited_entries = 0
        while stack and visited_entries < max_entries_sample:
            cur_dir, depth = stack.pop()
            try:
                with os.scandir(cur_dir) as it:
                    for entry in it:
                        visited_entries += 1
                        if visited_entries > max_entries_sample:
                            truncated = True
                            break
                        try:
                            if entry.is_symlink():
                                continue
                            st = entry.stat(follow_symlinks=False)
                            if getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                                continue
                            if depth <= 1 and is_dev_marker_fn(entry.name) and entry.name not in dev_markers:
                                dev_markers.append(entry.name)
                            if entry.is_file(follow_symlinks=False):
                                sz = st.st_size
                                total_bytes += sz
                                file_count += 1
                                max_ts = max(max_ts, st.st_atime, st.st_mtime)
                                ext = os.path.splitext(entry.name.lower())[1] or "(sem extensão)"
                                ext_counter[ext] += 1
                                rel_name = os.path.relpath(entry.path, norm) if depth > 0 else entry.name
                                if len(top_heap) < 10:
                                    heapq.heappush(top_heap, (sz, rel_name))
                                elif sz > top_heap[0][0]:
                                    heapq.heapreplace(top_heap, (sz, rel_name))
                            elif entry.is_dir(follow_symlinks=False) and depth < 4:
                                stack.append((entry.path, depth + 1))
                        except OSError:
                            continue
            except OSError:
                continue

    largest_files = [
        {"name": fname, "size_mb": round(sz / (1024 * 1024), 2), "size_bytes": sz}
        for sz, fname in sorted(top_heap, key=lambda x: x[0], reverse=True)
    ]
    top_extensions = [{"ext": ext, "count": cnt} for ext, cnt in ext_counter.most_common(6)]
    days_since = max(0, int((now_ts - max_ts) / 86400)) if max_ts > 0 else 0
    last_access_str = datetime.fromtimestamp(max_ts).strftime("%d/%m/%Y %H:%M") if max_ts > 0 else "Desconhecida"

    return {
        "name": name,
        "path": norm,
        "is_dir": is_dir,
        "size_bytes": total_bytes,
        "size_gb": round(total_bytes / (1024 ** 3), 2),
        "size_mb": round(total_bytes / (1024 ** 2), 1),
        "file_count_sampled": file_count,
        "sample_truncated": truncated,
        "last_accessed_str": last_access_str,
        "days_since_access": days_since,
        "dev_shield": bool(dev_markers),
        "dev_markers": dev_markers[:6],
        "ai_games_protected": bool(ai_game_label),
        "ai_games_label": ai_game_label,
        "system_protected": is_sys,
        "top_extensions": top_extensions,
        "largest_files": largest_files,
    }


def _heuristic_path_verdict(meta: Dict[str, Any]) -> Dict[str, Any]:
    """High-accuracy Windows / Dev / AI heuristic auditor when Ollama is offline."""
    path_l = meta["path"].lower()
    name_l = meta["name"].lower()
    exts = {e["ext"] for e in meta["top_extensions"]}

    if meta["system_protected"] or path_l.startswith("c:\\windows") or path_l in ("c:\\", "d:\\"):
        return {
            "o_que_e": f"Diretório crítico do sistema operacional Windows ('{meta['name']}').",
            "nivel_risco": "Crítico - Protegido",
            "impacto_estimado": "Apagar pode corromper o boot do Windows, drivers ou aplicativos instalados.",
        }

    if meta["ai_games_protected"]:
        return {
            "o_que_e": f"Biblioteca blindada de {meta['ai_games_label']}.",
            "nivel_risco": "Crítico - Protegido",
            "impacto_estimado": "Removerá pesos de modelos de IA locais ou arquivos pesados de jogos que exigem horas de novo download.",
        }

    if meta["dev_shield"]:
        markers = ", ".join(meta["dev_markers"][:4])
        return {
            "o_que_e": f"Projeto de desenvolvimento ativo detectado pelos marcadores ({markers}).",
            "nivel_risco": "Crítico - Protegido",
            "impacto_estimado": "Risco de perda de código-fonte, histórico Git ou configurações de deploy (Next.js/Vercel/Docker).",
        }

    if name_l in ("node_modules", ".next", "__pycache__", ".pytest_cache", "dist", "build", "target"):
        return {
            "o_que_e": f"Pasta de dependências ou cache de compilação regenerável ('{meta['name']}').",
            "nivel_risco": "Seguro",
            "impacto_estimado": "Nenhum código-fonte é perdido; basta rodar npm install / build novamente quando voltar ao projeto.",
        }

    if any(k in path_l for k in ("\\temp", "\\cache", "\\caches", "d3dscache", "nv_cache", "dxcache", "crashdumps", "\\logs")):
        return {
            "o_que_e": "Diretório de cache temporário ou registros antigos gerados por aplicativos/sistema.",
            "nivel_risco": "Seguro",
            "impacto_estimado": "Impacto mínimo: aplicativos recriam o cache automaticamente se necessário, liberando espaço imediato.",
        }

    if exts & {".iso", ".msi", ".exe", ".pkg", ".zip", ".rar", ".7z"} and meta["days_since_access"] >= 30:
        return {
            "o_que_e": f"Instaladores ou arquivos compactados parados há {meta['days_since_access']} dias.",
            "nivel_risco": "Seguro",
            "impacto_estimado": "Programas já instalados continuam funcionando normalmente; você só precisaria baixar o instalador novamente se quiser reinstalar.",
        }

    if exts & {".gguf", ".safetensors", ".ckpt", ".pt", ".pth", ".onnx"}:
        return {
            "o_que_e": "Pasta contendo pesos/checkpoints de modelos de Inteligência Artificial.",
            "nivel_risco": "Atenção",
            "impacto_estimado": "Modelos locais que dependam destes arquivos deixarão de carregar até serem baixados novamente.",
        }

    if exts & {".mp4", ".mkv", ".mov", ".avi", ".psd", ".prproj", ".raw"}:
        return {
            "o_que_e": "Coleção de arquivos de mídia pesada (vídeos, projetos de edição ou imagens brutas).",
            "nivel_risco": "Atenção",
            "impacto_estimado": "Exclusão definitiva de mídia pessoal/profissional — verifique se já possui backup antes de apagar.",
        }

    if any(k in path_l for k in ("program files", "appdata\\roaming", "appdata\\local\\programs")):
        return {
            "o_que_e": f"Arquivos de instalação ou configurações de aplicativo ('{meta['name']}').",
            "nivel_risco": "Atenção",
            "impacto_estimado": "Pode quebrar o programa associado ou apagar preferências/extensões salvas; prefira desinstalar pelo Windows se não usar mais.",
        }

    if meta["days_since_access"] >= 60:
        return {
            "o_que_e": f"Pasta/arquivo de usuário sem modificações há {meta['days_since_access']} dias ('{meta['name']}').",
            "nivel_risco": "Atenção",
            "impacto_estimado": "Revise os arquivos listados no Explorer antes de excluir definitivamente para garantir que não há documentos importantes.",
        }

    return {
        "o_que_e": f"{'Diretório' if meta['is_dir'] else 'Arquivo'} de dados locais ('{meta['name']}') em uso recente.",
        "nivel_risco": "Atenção",
        "impacto_estimado": "Verifique o conteúdo no Explorer antes de apagar para evitar perda de arquivos ativos.",
    }


def _normalize_risk_level(raw_risk: str, meta: Dict[str, Any]) -> str:
    # Hard safety floor: never allow protected OS/Dev/AI folders to be labeled "Seguro"
    if meta["system_protected"] or meta["dev_shield"] or meta["ai_games_protected"]:
        return "Crítico - Protegido"
    rl = (raw_risk or "").strip().lower()
    if "crít" in rl or "crit" in rl or "proteg" in rl or "alto" in rl:
        return "Crítico - Protegido"
    if "segur" in rl or "baix" in rl or "safe" in rl:
        return "Seguro"
    return "Atenção"


def analyze_path_with_ai(
    target_path: str,
    is_dev_marker_fn: Callable[[str], bool],
    ai_game_match_fn: Callable[[str], Optional[str]],
    system_names: Set[str],
    cached_size_bytes: Optional[int] = None,
    cached_file_count: Optional[int] = None,
) -> Dict[str, Any]:
    if not os.path.exists(target_path):
        raise FileNotFoundError(f"Caminho não encontrado: {target_path}")

    meta = _collect_lightweight_metadata(
        target_path=target_path,
        is_dev_marker_fn=is_dev_marker_fn,
        ai_game_match_fn=ai_game_match_fn,
        system_names=system_names,
    )
    if cached_size_bytes is not None and cached_size_bytes > meta["size_bytes"]:
        meta["size_bytes"] = cached_size_bytes
        meta["size_gb"] = round(cached_size_bytes / (1024 ** 3), 2)
        meta["size_mb"] = round(cached_size_bytes / (1024 ** 2), 1)
    if cached_file_count is not None and cached_file_count > meta["file_count_sampled"]:
        meta["file_count_sampled"] = cached_file_count

    system_prompt = (
        "Você é um Engenheiro Sênior de Sistemas Windows especialista em desenvolvimento Web/IA. "
        "Responda EXCLUSIVAMENTE em JSON válido em português do Brasil com as chaves exatas: "
        '"o_que_e" (1 frase clara e direta), '
        '"nivel_risco" (exatamente um destes valores: "Seguro", "Atenção", "Crítico - Protegido"), '
        '"impacto_estimado" (1 frase objetiva sobre o que acontece se apagar).'
    )

    sample_files_text = ", ".join(
        f"{f['name']} ({f['size_mb']} MB)" for f in meta["largest_files"][:10]
    ) or "nenhum"
    exts_text = ", ".join(f"{e['ext']}({e['count']})" for e in meta["top_extensions"]) or "nenhuma"

    user_prompt = (
        f"Audite este item do Windows:\n"
        f"- Nome: {meta['name']}\n"
        f"- Caminho: {meta['path']}\n"
        f"- Tipo: {'Pasta' if meta['is_dir'] else 'Arquivo'}\n"
        f"- Tamanho: {meta['size_gb']} GB ({meta['size_mb']} MB)\n"
        f"- Último acesso: {meta['last_accessed_str']} (há {meta['days_since_access']} dias)\n"
        f"- Projeto Protegido (Dev): {meta['dev_shield']} (marcadores: {meta['dev_markers']})\n"
        f"- Pasta IA/Jogos Blindada: {meta['ai_games_protected']} ({meta['ai_games_label']})\n"
        f"- Pasta de Sistema Windows: {meta['system_protected']}\n"
        f"- Extensões predominantes: {exts_text}\n"
        f"- Amostra dos 10 maiores arquivos: {sample_files_text}\n"
        f"Retorne apenas o JSON."
    )

    ai_json, model_used = query_ollama_json(user_prompt, system_prompt, timeout=32.0)

    if ai_json and ai_json.get("o_que_e") and ai_json.get("impacto_estimado"):
        verdict = {
            "o_que_e": str(ai_json["o_que_e"]).strip(),
            "nivel_risco": _normalize_risk_level(str(ai_json.get("nivel_risco", "")), meta),
            "impacto_estimado": str(ai_json["impacto_estimado"]).strip(),
            "source": "ollama",
            "model": model_used,
            "keep_alive": OLLAMA_KEEP_ALIVE,
        }
    else:
        h = _heuristic_path_verdict(meta)
        verdict = {
            **h,
            "nivel_risco": _normalize_risk_level(h["nivel_risco"], meta),
            "source": "heuristic",
            "model": "Motor Heurístico Local (Ollama offline)",
            "keep_alive": OLLAMA_KEEP_ALIVE,
        }

    verdict["metadata"] = {
        "top_extensions": meta["top_extensions"],
        "largest_files": meta["largest_files"][:10],
        "days_since_access": meta["days_since_access"],
    }
    return verdict


# =============================================================================
# FEATURE 2: GIANT DUPLICATE SCANNER (> 500 MB) — BLAKE2b 64KB HEAD + TAIL
# =============================================================================


def compute_fast_edge_blake2b(file_path: str, file_size: int) -> Optional[str]:
    """
    Ultra-fast fingerprint using hashlib.blake2b over:
    exact file size + first 64 KB + last 64 KB.
    Reads at most 128 KB per candidate file even for 50 GB ISOs/videos/models!
    """
    try:
        h = hashlib.blake2b(digest_size=16)
        h.update(struct.pack("<Q", file_size))
        with open(file_path, "rb") as f:
            head = f.read(CHUNK_SIZE)
            h.update(head)
            if file_size > CHUNK_SIZE:
                seek_pos = max(CHUNK_SIZE, file_size - CHUNK_SIZE)
                f.seek(seek_pos)
                tail = f.read(CHUNK_SIZE)
                h.update(tail)
        return h.hexdigest()
    except OSError:
        return None


class DuplicateScanJob:
    def __init__(self, scan_id: str, min_mb: int, roots: List[str]) -> None:
        self.scan_id = scan_id
        self.min_mb = min_mb
        self.roots = roots
        self.status: str = "running"  # running | done | error
        self.phase: str = "Mapeando arquivos gigantes por tamanho..."
        self.started_at: float = time.time()
        self.finished_at: Optional[float] = None
        self.files_checked: int = 0
        self.large_files_found: int = 0
        self.candidates_to_hash: int = 0
        self.hashed_count: int = 0
        self.current_folder: str = ""
        self.groups: List[Dict[str, Any]] = []
        self.error: Optional[str] = None
        self._lock = threading.RLock()

    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            elapsed = (self.finished_at or time.time()) - self.started_at
            total_wasted = sum(g["wasted_bytes"] for g in self.groups)
            ssd_c_reclaim = sum(
                f["size_bytes"]
                for g in self.groups
                for f in g["files"]
                if f.get("recommended_delete") and f.get("drive") == "C:"
            )
            return {
                "scan_id": self.scan_id,
                "min_mb": self.min_mb,
                "roots": self.roots,
                "status": self.status,
                "phase": self.phase,
                "files_checked": self.files_checked,
                "large_files_found": self.large_files_found,
                "candidates_to_hash": self.candidates_to_hash,
                "hashed_count": self.hashed_count,
                "current_folder": self.current_folder,
                "elapsed_seconds": round(elapsed, 2),
                "groups_count": len(self.groups),
                "total_wasted_bytes": total_wasted,
                "total_wasted_gb": round(total_wasted / (1024 ** 3), 2),
                "ssd_c_reclaimable_bytes": ssd_c_reclaim,
                "ssd_c_reclaimable_gb": round(ssd_c_reclaim / (1024 ** 3), 2),
                "groups": self.groups,
                "error": self.error,
            }


class GiantDuplicateScanner:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: Dict[str, DuplicateScanJob] = {}
        self._latest_job_id: Optional[str] = None

    def get_job(self, scan_id: str) -> Optional[DuplicateScanJob]:
        with self._lock:
            return self._jobs.get(scan_id)

    def get_latest_job(self) -> Optional[DuplicateScanJob]:
        with self._lock:
            if not self._latest_job_id:
                return None
            return self._jobs.get(self._latest_job_id)

    def start_scan(
        self,
        min_mb: int,
        roots: List[str],
        ai_game_match_fn: Callable[[str], Optional[str]],
    ) -> DuplicateScanJob:
        scan_id = uuid.uuid4().hex[:12]
        valid_roots = [r for r in roots if os.path.exists(r)]
        job = DuplicateScanJob(scan_id=scan_id, min_mb=min_mb, roots=valid_roots)
        with self._lock:
            self._jobs[scan_id] = job
            self._latest_job_id = scan_id

        t = threading.Thread(target=self._run, args=(job, ai_game_match_fn), daemon=True)
        t.start()
        return job

    def _run(self, job: DuplicateScanJob, ai_game_match_fn: Callable[[str], Optional[str]]) -> None:
        try:
            min_bytes = max(50, job.min_mb) * 1024 * 1024
            size_buckets: Dict[int, List[Tuple[str, str, float]]] = defaultdict(list)

            # Phase 1: Ultra-fast os.scandir size filter across C: and D:
            for root in job.roots:
                stack = [root]
                batch_checked = 0
                while stack:
                    cur = stack.pop()
                    if batch_checked >= 600:
                        with job._lock:
                            job.files_checked += batch_checked
                            job.current_folder = cur
                        batch_checked = 0
                    try:
                        with os.scandir(cur) as it:
                            for entry in it:
                                try:
                                    if entry.is_symlink():
                                        continue
                                    ename_l = entry.name.lower()
                                    if entry.is_dir(follow_symlinks=False):
                                        if ename_l in DUP_SKIP_DIR_NAMES:
                                            continue
                                        st = entry.stat(follow_symlinks=False)
                                        if getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                                            continue
                                        stack.append(entry.path)
                                    elif entry.is_file(follow_symlinks=False):
                                        batch_checked += 1
                                        if ename_l in DUP_SKIP_FILE_NAMES:
                                            continue
                                        st = entry.stat(follow_symlinks=False)
                                        if st.st_size >= min_bytes:
                                            size_buckets[st.st_size].append((entry.path, entry.name, st.st_mtime))
                                            with job._lock:
                                                job.large_files_found += 1
                                except OSError:
                                    continue
                    except OSError:
                        continue
                if batch_checked:
                    with job._lock:
                        job.files_checked += batch_checked

            # Phase 2: Edge-chunk BLAKE2b ONLY for size buckets with >= 2 identical-size files
            candidate_buckets = {sz: flist for sz, flist in size_buckets.items() if len(flist) >= 2}
            total_candidates = sum(len(flist) for flist in candidate_buckets.values())
            with job._lock:
                job.phase = f"Calculando BLAKE2b (64KB início + 64KB fim) em {total_candidates} candidatos..."
                job.candidates_to_hash = total_candidates

            hash_groups: Dict[Tuple[int, str], List[Dict[str, Any]]] = defaultdict(list)
            for sz, flist in candidate_buckets.items():
                for fpath, fname, mtime in flist:
                    digest = compute_fast_edge_blake2b(fpath, sz)
                    with job._lock:
                        job.hashed_count += 1
                        job.current_folder = fpath
                    if not digest:
                        continue
                    drive = os.path.splitdrive(fpath)[0].upper()
                    ai_label = ai_game_match_fn(fpath) or ""
                    is_sys = fpath.lower().startswith("c:\\windows\\")
                    hash_groups[(sz, digest)].append(
                        {
                            "name": fname,
                            "path": fpath,
                            "drive": drive,
                            "size_bytes": sz,
                            "size_gb": round(sz / (1024 ** 3), 2),
                            "size_mb": round(sz / (1024 ** 2), 1),
                            "modified_ts": mtime,
                            "modified_str": datetime.fromtimestamp(mtime).strftime("%d/%m/%Y %H:%M") if mtime > 0 else "--",
                            "ai_games_protected": bool(ai_label),
                            "ai_games_label": ai_label,
                            "system_protected": is_sys,
                            "recommended_delete": False,
                            "recommended_keep": False,
                            "recommendation_reason": "",
                        }
                    )

            # Build ranked duplicate groups with SSD C: preservation logic
            groups: List[Dict[str, Any]] = []
            for (sz, digest), copies in hash_groups.items():
                if len(copies) < 2:
                    continue

                # Determine the best copy to KEEP:
                # 1) Prefer D: (or non-C:) drive over SSD C: to preserve SSD C: space!
                # 2) Prefer protected AI/Games or System copies
                # 3) Prefer most recently modified copy
                def _keep_priority(c: Dict[str, Any]) -> Tuple[int, int, int, float]:
                    return (
                        1 if c["system_protected"] else 0,
                        1 if c["drive"] != "C:" else 0,
                        1 if c["ai_games_protected"] else 0,
                        c["modified_ts"],
                    )

                copies.sort(key=_keep_priority, reverse=True)
                keeper = copies[0]
                keeper["recommended_keep"] = True
                keeper["recommendation_reason"] = (
                    f"Cópia principal mantida no Disco {keeper['drive']}"
                    if keeper["drive"] != "C:"
                    else "Cópia mais recente mantida"
                )

                has_d_copy = any(c["drive"] != "C:" for c in copies)
                for dup in copies[1:]:
                    if dup["system_protected"]:
                        dup["recommended_delete"] = False
                        dup["recommendation_reason"] = "Arquivo de sistema (não recomendado apagar)"
                    else:
                        dup["recommended_delete"] = True
                        if dup["drive"] == "C:" and has_d_copy:
                            dup["recommendation_reason"] = "Sugerido apagar: preserva espaço no SSD C: (cópia segura no Disco D:)"
                        else:
                            dup["recommendation_reason"] = "Cópia duplicada redundante"

                wasted = sz * (len(copies) - 1)
                groups.append(
                    {
                        "group_id": digest,
                        "hash_short": digest[:12],
                        "sample_name": keeper["name"],
                        "size_bytes": sz,
                        "size_gb": round(sz / (1024 ** 3), 2),
                        "size_mb": round(sz / (1024 ** 2), 1),
                        "copies_count": len(copies),
                        "wasted_bytes": wasted,
                        "wasted_gb": round(wasted / (1024 ** 3), 2),
                        "cross_drive": len({c["drive"] for c in copies}) > 1,
                        "files": copies,
                    }
                )

            groups.sort(key=lambda g: (1 if g["cross_drive"] else 0, g["wasted_bytes"]), reverse=True)

            with job._lock:
                job.groups = groups
                job.phase = "Varredura concluída!"
                job.status = "done"
                job.finished_at = time.time()
        except Exception as exc:
            with job._lock:
                job.status = "error"
                job.error = str(exc)
                job.finished_at = time.time()

    def remove_deleted_file(self, deleted_path: str) -> None:
        norm_l = os.path.normpath(deleted_path).lower()
        with self._lock:
            for job in self._jobs.values():
                with job._lock:
                    updated_groups = []
                    for g in job.groups:
                        remaining = [f for f in g["files"] if os.path.normpath(f["path"]).lower() != norm_l]
                        if len(remaining) >= 2:
                            g["files"] = remaining
                            g["copies_count"] = len(remaining)
                            g["wasted_bytes"] = g["size_bytes"] * (len(remaining) - 1)
                            g["wasted_gb"] = round(g["wasted_bytes"] / (1024 ** 3), 2)
                            g["cross_drive"] = len({c["drive"] for c in remaining}) > 1
                            updated_groups.append(g)
                    job.groups = updated_groups


duplicate_scanner = GiantDuplicateScanner()


# =============================================================================
# FEATURE 3: INSTANT BOTTLENECK X-RAY ("Diagnosticar Lentidão") & SAFE RELIEF
# =============================================================================


def diagnose_bottleneck_with_ai(
    protected_exes: Set[str],
    ai_docker_exes: Set[str],
    dev_web_exes: Set[str],
    core_win_exes: Set[str],
    visible_pids: Set[int],
    current_user: str,
) -> Dict[str, Any]:
    """
    Captures a precise 2-pass 0.55s snapshot of CPU %, RAM MB, and Disk I/O MB/s
    across all processes, ranks the Top 10 consumers, and asks local Ollama
    (keep_alive="2m", with automatic heuristic fallback) for a root-cause summary
    plus a safe 1-click relief action that NEVER touches protected IA/Dev processes.
    """
    logical_cores = max(1, psutil.cpu_count(logical=True) or 1)
    vm = psutil.virtual_memory()
    total_ram_mb = vm.total / (1024 * 1024)

    # Pass 1: prime CPU counters & snapshot Disk I/O bytes
    pass1: Dict[int, Tuple[psutil.Process, int]] = {}
    psutil.cpu_percent(interval=None)
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            pid = proc.info["pid"]
            if pid <= 4:
                continue
            proc.cpu_percent(interval=None)
            io_bytes = 0
            try:
                io = proc.io_counters()
                io_bytes = io.read_bytes + io.write_bytes
            except (psutil.AccessDenied, psutil.NoSuchProcess, AttributeError):
                pass
            pass1[pid] = (proc, io_bytes)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    sample_window = 0.55
    time.sleep(sample_window)

    sys_cpu_pct = round(psutil.cpu_percent(interval=None), 1)
    vm_now = psutil.virtual_memory()

    # Pass 2: collect exact deltas
    snapshot: List[Dict[str, Any]] = []
    for pid, (proc, prev_io) in pass1.items():
        try:
            if not proc.is_running():
                continue
            name = proc.name()
            name_l = name.lower()
            raw_cpu = proc.cpu_percent(interval=None)
            cpu_pct = round(min(100.0, raw_cpu / logical_cores), 1)
            mem_rss = proc.memory_info().rss
            ram_mb = round(mem_rss / (1024 * 1024), 1)
            ram_pct = round((ram_mb / total_ram_mb) * 100.0, 1) if total_ram_mb > 0 else 0.0

            io_mb_s = 0.0
            try:
                io2 = proc.io_counters()
                delta_io = max(0, (io2.read_bytes + io2.write_bytes) - prev_io)
                io_mb_s = round((delta_io / (1024 * 1024)) / sample_window, 2)
            except (psutil.AccessDenied, psutil.NoSuchProcess, AttributeError):
                pass

            username = ""
            try:
                username = (proc.username() or "").lower()
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                pass

            is_visible = pid in visible_pids
            if name_l in ai_docker_exes:
                shield = "ai_docker"
            elif name_l in dev_web_exes:
                shield = "dev_web"
            elif name_l in core_win_exes:
                shield = "core"
            elif name_l in protected_exes:
                shield = "user_protected"
            elif is_visible:
                shield = "active_window"
            else:
                shield = "relievable"

            is_own_user = (not current_user) or (current_user in username)
            can_terminate = (shield == "relievable") and is_own_user and (pid != os.getpid())

            # Weighted bottleneck score
            score = cpu_pct * 2.2 + ram_pct * 1.4 + min(50.0, io_mb_s * 2.5)
            snapshot.append(
                {
                    "pid": pid,
                    "name": name,
                    "cpu_percent": cpu_pct,
                    "ram_mb": ram_mb,
                    "ram_percent": ram_pct,
                    "disk_io_mb_s": io_mb_s,
                    "shield": shield,
                    "protected": not can_terminate,
                    "can_terminate": can_terminate,
                    "score": round(score, 2),
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue

    snapshot.sort(key=lambda x: x["score"], reverse=True)
    top10 = snapshot[:10]

    # Identify safe relief targets (strictly non-protected user background processes)
    relievable = [p for p in snapshot if p["can_terminate"] and (p["ram_mb"] >= 80 or p["cpu_percent"] >= 5.0 or p["disk_io_mb_s"] >= 2.0)]
    target_pids = [p["pid"] for p in relievable[:12]]
    estimated_relief_mb = round(sum(p["ram_mb"] for p in relievable[:12]), 1)
    wsearch_heavy = any(p["name"].lower() in ("searchindexer.exe", "searchprotocolhost.exe") and (p["disk_io_mb_s"] >= 2.0 or p["cpu_percent"] >= 5.0) for p in top10)

    # Determine dominant bottleneck dimension
    max_io = max((p["disk_io_mb_s"] for p in top10), default=0.0)
    if sys_cpu_pct >= 75:
        btype = "CPU"
        sev = "Crítico" if sys_cpu_pct >= 90 else "Moderado"
    elif vm_now.percent >= 80:
        btype = "RAM"
        sev = "Crítico" if vm_now.percent >= 90 else "Moderado"
    elif max_io >= 25.0:
        btype = "Disco I/O"
        sev = "Moderado"
    elif sys_cpu_pct >= 45 or vm_now.percent >= 68:
        btype = "RAM" if vm_now.percent >= 68 else "CPU"
        sev = "Moderado"
    else:
        btype = "Equilibrado"
        sev = "Normal"

    # Build Ollama prompt with Top 10 processes
    top_lines = "\n".join(
        f"- {p['name']} (PID {p['pid']}): CPU {p['cpu_percent']}%, RAM {p['ram_mb']} MB, Disco {p['disk_io_mb_s']} MB/s [{'PROTEGIDO:' + p['shield'] if p['protected'] else 'OCIOSO/LIBERÁVEL'}]"
        for p in top10
    )

    system_prompt = (
        "Você é um Engenheiro Sênior de Performance Windows focado em máquinas de desenvolvimento e IA local. "
        "Analise os 10 processos que mais consomem recursos e responda EXCLUSIVAMENTE em JSON válido em português do Brasil com as chaves: "
        '"causa_raiz" (máximo 2 frases curtas explicando o gargalo atual e citando os processos principais), '
        '"recomendacao" (1 frase prática de como aliviar sem fechar ferramentas de IA/Dev protegidas).'
    )
    user_prompt = (
        f"Telemetria atual do sistema:\n"
        f"- CPU Global: {sys_cpu_pct}% | RAM Global: {vm_now.percent}% ({round(vm_now.used / (1024**3), 2)}/{round(vm_now.total / (1024**3), 2)} GB)\n"
        f"- Gargalo dominante detectado: {btype} (Severidade: {sev})\n"
        f"- Processos ociosos liberáveis fora da whitelist: {len(target_pids)} (~{estimated_relief_mb} MB)\n"
        f"Top 10 processos agora:\n{top_lines}\n"
        f"Retorne apenas o JSON."
    )

    ai_json, model_used = query_ollama_json(user_prompt, system_prompt, timeout=32.0)

    if ai_json and ai_json.get("causa_raiz"):
        causa_raiz = str(ai_json["causa_raiz"]).strip()
        recomendacao = str(ai_json.get("recomendacao", "Use o botão de alívio rápido para liberar RAM em espera e encerrar ociosos com segurança.")).strip()
        source = "ollama"
        model_label = model_used
    else:
        top1 = top10[0] if top10 else None
        top_ram = max(top10, key=lambda x: x["ram_mb"]) if top10 else None
        top_cpu = max(top10, key=lambda x: x["cpu_percent"]) if top10 else None
        if btype == "CPU" and top_cpu:
            causa_raiz = f"Gargalo de CPU ({sys_cpu_pct}%): o principal consumidor agora é {top_cpu['name']} ({top_cpu['cpu_percent']}% CPU, {top_cpu['ram_mb']} MB RAM)."
        elif btype == "RAM" and top_ram:
            causa_raiz = f"Pressão de Memória RAM ({vm_now.percent}%): maior alocação em {top_ram['name']} ({top_ram['ram_mb']} MB), reduzindo a folga para IA local e builds."
        elif btype == "Disco I/O" and top1:
            causa_raiz = f"Alto tráfego de Disco I/O ({max_io} MB/s): atividade intensa de leitura/gravação puxada por {top1['name']}."
        elif top1:
            causa_raiz = f"Sistema operando estável (CPU {sys_cpu_pct}%, RAM {vm_now.percent}%). Maior consumidor no momento: {top1['name']} ({top1['ram_mb']} MB RAM)."
        else:
            causa_raiz = f"Sistema estável com CPU em {sys_cpu_pct}% e RAM em {vm_now.percent}%."

        if target_pids:
            recomendacao = f"Clique em Aliviar Gargalo para encerrar {len(target_pids)} processo(s) ocioso(s) fora da whitelist (~{estimated_relief_mb} MB) e compactar RAM Standby sem tocar em IA/Dev."
        else:
            recomendacao = "Os maiores consumidores estão protegidos (IA/Dev/Janelas ativas). Clique em Aliviar Gargalo para liberar RAM Standby via EmptyWorkingSet sem fechar nada."
        source = "heuristic"
        model_label = "Motor Heurístico Local (Ollama offline)"

    if target_pids:
        action_label = f"🎯 Aliviar Gargalo ({len(target_pids)} ociosos + RAM Standby)"
    elif wsearch_heavy:
        action_label = "🎯 Aliviar Gargalo (Pausar WSearch + RAM Standby)"
    else:
        action_label = "🎯 Aliviar RAM Standby (Sem Fechar IA/Dev)"

    return {
        "timestamp": datetime.now().strftime("%H:%M:%S"),
        "system": {
            "cpu_percent": sys_cpu_pct,
            "ram_percent": round(vm_now.percent, 1),
            "ram_used_gb": round(vm_now.used / (1024 ** 3), 2),
            "ram_total_gb": round(vm_now.total / (1024 ** 3), 2),
        },
        "severidade": sev,
        "bottleneck_type": btype,
        "causa_raiz": causa_raiz,
        "recomendacao": recomendacao,
        "source": source,
        "model": model_label,
        "keep_alive": OLLAMA_KEEP_ALIVE,
        "top_processes": top10,
        "quick_action": {
            "label": action_label,
            "target_pids": target_pids,
            "relievable_count": len(target_pids),
            "estimated_relief_mb": estimated_relief_mb,
            "pause_wsearch": wsearch_heavy,
            "trim_ram": True,
        },
    }
