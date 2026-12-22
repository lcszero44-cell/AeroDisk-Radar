"""
AeroDisk Radar — Commercial Desktop Launcher with System Tray (pystray)
- Starts embedded FastAPI/Uvicorn server in a background thread
- Single-instance check: re-launching restores the existing tray window instead of duplicating
- Supports --minimized CLI argument (for silent Windows Startup in the System Tray)
- Clicking window 'X' hides to System Tray (keeping RAM Auto-Pilot > 85% active) with first-time notification
- Tray Context Menu:
    * 📊 Abrir AeroDisk Radar (default / double-click restores window)
    * ⚡ Aliviar RAM Agora (runs EmptyWorkingSet immediately)
    * 🤖 Piloto Automático RAM (> 85%) (checkable live toggle)
    * ❌ Sair Completamente (restores Turbo Mode power plan/services & shuts down cleanly)
"""

from __future__ import annotations

import io
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Optional

# Prevent crashes in PyInstaller --noconsole mode where stdout/stderr are None
if sys.stdout is None:
    sys.stdout = io.StringIO()
if sys.stderr is None:
    sys.stderr = io.StringIO()

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import uvicorn
from PIL import Image, ImageDraw
from backend.main import (
    BUNDLE_DIR,
    RUNTIME_DIR,
    _is_dev_project_marker,
    _match_ai_game_protection,
    advisor_engine,
    app as fastapi_app,
    delete_path_permanently,
    empty_working_sets_native,
    get_before_after_metrics,
    get_system_drives,
    get_turbo_status,
    ram_watchdog,
    register_window_show_callback,
    set_app_background_mode,
    set_turbo_mode,
)

HOST = "127.0.0.1"
PREFERRED_PORT = 8765
PORT_FILE = Path(tempfile.gettempdir()) / "aerodisk_radar_instance.port"


def check_existing_instance(start_minimized: bool) -> bool:
    """If AeroDisk Radar is already running in tray, restore its window and exit."""
    if not PORT_FILE.exists():
        return False
    try:
        port_str = PORT_FILE.read_text(encoding="utf-8").strip()
        port = int(port_str)
        base = f"http://{HOST}:{port}"
        with urllib.request.urlopen(f"{base}/api/health", timeout=0.6) as resp:
            if resp.status == 200:
                if not start_minimized:
                    req = urllib.request.Request(f"{base}/api/window/show", data=b"{}", method="POST")
                    urllib.request.urlopen(req, timeout=1.0).read()
                return True
    except Exception:
        pass
    return False


def find_free_port(preferred: int = PREFERRED_PORT) -> int:
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((HOST, port))
                return int(s.getsockname()[1])
            except OSError:
                continue
    return preferred


def wait_for_server(url: str, timeout: float = 12.0) -> bool:
    deadline = time.time() + timeout
    health_url = f"{url}/api/health"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=0.6) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.12)
    return False


def load_tray_icon_image() -> Image.Image:
    candidates = [
        BUNDLE_DIR / "assets" / "aerodisk.ico",
        RUNTIME_DIR / "assets" / "aerodisk.ico",
        ROOT_DIR / "assets" / "aerodisk.ico",
    ]
    for path in candidates:
        if path.exists():
            try:
                return Image.open(path).convert("RGBA")
            except Exception:
                continue

    # Safe fallback radar icon if .ico is ever missing
    img = Image.new("RGBA", (64, 64), (17, 24, 39, 255))
    draw = ImageDraw.Draw(img)
    draw.ellipse([6, 6, 58, 58], outline=(16, 185, 129, 255), width=4)
    draw.ellipse([18, 18, 46, 46], outline=(52, 211, 153, 220), width=3)
    draw.ellipse([36, 14, 52, 30], fill=(245, 158, 11, 255))
    return img


def find_chromium_app_browser() -> Optional[str]:
    candidates = [
        Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("PROGRAMFILES", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
    ]
    for path in candidates:
        if path.exists():
            return str(path)
    return shutil.which("msedge") or shutil.which("chrome")


def open_browser_app_window(url: str) -> None:
    browser = find_chromium_app_browser()
    if browser:
        profile_dir = Path(tempfile.gettempdir()) / "AeroDiskRadar_AppProfile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(
            [
                browser,
                f"--app={url}",
                "--window-size=1360,860",
                f"--user-data-dir={profile_dir}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-extensions",
            ]
        )
    else:
        webbrowser.open(url)


def run_weekly_green_clean_headless() -> None:
    """
    Executed by Windows Task Scheduler (AeroDiskRadar_WeeklyGreenClean).
    Runs a silent Green-only cleanup (sending ONLY safe green delete items to Recycle Bin)
    + WorkingSet RAM trim, updates persistent metrics, and exits cleanly.
    """
    try:
        drives = get_system_drives()
        roots = [d["path"] for d in drives]
        job = advisor_engine.start_scan(
            roots=roots,
            is_dev_marker_fn=_is_dev_project_marker,
            ai_game_match_fn=_match_ai_game_protection,
        )
        deadline = time.time() + 180.0
        while job.status == "running" and time.time() < deadline:
            time.sleep(0.5)

        if job.status == "done":
            with job._lock:
                green_targets = [
                    c["path"]
                    for c in job.cards
                    if c.get("priority") == "green"
                    and c.get("recommended_action", "delete") == "delete"
                    and c.get("can_delete", True)
                ]
            for p in green_targets:
                try:
                    delete_path_permanently(p, use_trash=True, source="weekly_auto")
                except Exception:
                    continue

        empty_working_sets_native(exclude_pids={os.getpid()})
        get_before_after_metrics(update_current=True)
    except Exception:
        pass


def main() -> None:
    if any(arg.lower() == "--weekly-green-clean" for arg in sys.argv[1:]):
        run_weekly_green_clean_headless()
        return

    start_minimized = any(arg.lower() in ("--minimized", "-m", "/minimized") for arg in sys.argv[1:])

    if check_existing_instance(start_minimized):
        return

    port = find_free_port(PREFERRED_PORT)
    url = f"http://{HOST}:{port}"

    config = uvicorn.Config(
        app=fastapi_app,
        host=HOST,
        port=port,
        log_config=None,
        access_log=False,
    )
    server = uvicorn.Server(config)
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    if not wait_for_server(url):
        sys.exit(1)

    try:
        PORT_FILE.write_text(str(port), encoding="utf-8")
    except OSError:
        pass

    state = {
        "quitting": False,
        "tray_notified_once": False,
        "window": None,
        "tray": None,
        "use_webview": False,
    }

    def notify_tray(title: str, message: str) -> None:
        tray = state.get("tray")
        if tray is not None:
            try:
                tray.notify(message, title)
            except Exception:
                pass

    def show_main_window(_icon=None, _item=None) -> None:
        set_app_background_mode(False)
        win = state.get("window")
        if win is not None and state["use_webview"]:
            try:
                win.show()
                try:
                    win.restore()
                except Exception:
                    pass
                return
            except Exception:
                pass
        open_browser_app_window(url)

    def trim_ram_now(_icon=None, _item=None) -> None:
        def _worker() -> None:
            try:
                res = empty_working_sets_native(exclude_pids={os.getpid()})
                freed_mb = round(res.get("effective_freed_bytes", 0) / (1024 * 1024), 1)
                ram_after = res.get("ram_after_percent", 0)
                notify_tray(
                    "AeroDisk Radar — RAM Aliviada",
                    f"{freed_mb:.0f} MB liberados sem fechar programas (RAM atual: {ram_after:.0f}%).",
                )
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def toggle_ram_autopilot(_icon=None, _item=None) -> None:
        try:
            cur = ram_watchdog.get_status()["enabled"]
            new_state = not cur
            ram_watchdog.configure(enabled=new_state, threshold_percent=85.0)
            notify_tray(
                "AeroDisk Radar — Piloto Automático RAM",
                "Ativado (> 85% a cada 10s)." if new_state else "Desativado.",
            )
            if state.get("tray") is not None:
                try:
                    state["tray"].update_menu()
                except Exception:
                    pass
        except Exception:
            pass

    def quit_completely(_icon=None, _item=None) -> None:
        if state["quitting"]:
            return
        state["quitting"] = True

        # Restore original power plan & paused services if Turbo Mode is active
        try:
            if get_turbo_status().get("active"):
                set_turbo_mode(False)
        except Exception:
            pass

        try:
            PORT_FILE.unlink(missing_ok=True)
        except OSError:
            pass

        tray = state.get("tray")
        if tray is not None:
            try:
                tray.stop()
            except Exception:
                pass

        win = state.get("window")
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

        server.should_exit = True
        os._exit(0)

    register_window_show_callback(show_main_window)

    # Start persistent Windows System Tray Icon (pystray) in parallel thread
    def start_tray_icon() -> None:
        try:
            import pystray  # type: ignore

            menu = pystray.Menu(
                pystray.MenuItem("📊 Abrir AeroDisk Radar", show_main_window, default=True),
                pystray.MenuItem("⚡ Aliviar RAM Agora", trim_ram_now),
                pystray.MenuItem(
                    "🤖 Piloto Automático RAM (> 85%)",
                    toggle_ram_autopilot,
                    checked=lambda _item: bool(ram_watchdog.get_status().get("enabled", False)),
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("❌ Sair Completamente", quit_completely),
            )
            icon = pystray.Icon(
                name="AeroDiskRadar",
                icon=load_tray_icon_image(),
                title="AeroDisk Radar — Monitoramento Ativo",
                menu=menu,
            )
            state["tray"] = icon
            icon.run()
        except Exception:
            pass

    tray_thread = threading.Thread(target=start_tray_icon, name="AeroDisk-Tray", daemon=True)
    tray_thread.start()

    # Launch native pywebview window (close 'X' hides to System Tray!)
    try:
        import webview  # type: ignore

        win = webview.create_window(
            title="AeroDisk Radar",
            url=url,
            width=1360,
            height=860,
            min_size=(1040, 680),
            background_color="#0B0D12",
            resizable=True,
            hidden=start_minimized,
        )
        state["window"] = win
        state["use_webview"] = True

        def on_closing() -> bool:
            if state["quitting"]:
                return True
            set_app_background_mode(True)
            try:
                win.hide()
            except Exception:
                pass
            if not state["tray_notified_once"]:
                state["tray_notified_once"] = True
                notify_tray(
                    "AeroDisk Radar",
                    "AeroDisk Radar continua protegendo sua RAM em segundo plano",
                )
            return False

        def on_minimized() -> None:
            set_app_background_mode(True)

        def on_restored() -> None:
            set_app_background_mode(False)

        win.events.closing += on_closing
        try:
            win.events.minimized += on_minimized
            win.events.restored += on_restored
        except Exception:
            pass
        if start_minimized:
            set_app_background_mode(True)
        webview.start(gui="edgechromium")
    except Exception:
        # Fallback mode if WebView2 isn't available: keep Tray alive + open browser --app unless --minimized
        if not start_minimized:
            open_browser_app_window(url)
        try:
            while not state["quitting"]:
                time.sleep(0.5)
        except KeyboardInterrupt:
            quit_completely()

    if not state["quitting"]:
        quit_completely()


if __name__ == "__main__":
    main()
