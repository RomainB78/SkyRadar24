"""SkyRadar24 entrypoint — lightweight single-process tracker with System Tray & MSFS 2024 autostart."""

from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from typing import List, Optional

from backend.airports_and_weather import AirportWeatherService
from backend.config_store import ConfigStore, get_profile_dir, prune_tile_cache_async, resource_path
from backend.flight_recorder import FlightStateTracker
from backend.msfs_autostart import is_autostart_enabled, set_autostart
from backend.server_and_tiles import AppContext, start_local_server
from backend.simbrief_and_airline import SimBriefService
from backend.simconnect_reader import SimConnectReader

_MUTEX_HANDLE = None


def ensure_single_instance() -> bool:
    """Prevent duplicate SkyRadar24 instances using a Win32 named mutex."""
    global _MUTEX_HANDLE
    try:
        k32 = ctypes.windll.kernel32
        _MUTEX_HANDLE = k32.CreateMutexW(None, False, "Local\\SkyRadar24_SingleInstance_Mutex")
        return k32.GetLastError() != 183
    except Exception:
        return True


def is_msfs_running() -> bool:
    """Fast zero-spawn Win32 check whether FlightSimulator2024.exe or FlightSimulator.exe is active."""
    try:
        import ctypes.wintypes as wt
        TH32CS_SNAPPROCESS = 0x00000002

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wt.DWORD),
                ("cntUsage", wt.DWORD),
                ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wt.DWORD),
                ("cntThreads", wt.DWORD),
                ("th32ParentProcessID", wt.DWORD),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wt.DWORD),
                ("szExeFile", ctypes.c_wchar * 260),
            ]

        k32 = ctypes.windll.kernel32
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == ctypes.c_void_p(-1).value or snap == -1:
            return False
        try:
            pe = PROCESSENTRY32W()
            pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            if not k32.Process32FirstW(snap, ctypes.byref(pe)):
                return False
            while True:
                exe_name = (pe.szExeFile or "").lower()
                if exe_name in ("flightsimulator2024.exe", "flightsimulator.exe"):
                    return True
                if not k32.Process32NextW(snap, ctypes.byref(pe)):
                    break
            return False
        finally:
            k32.CloseHandle(snap)
    except Exception:
        return False


def find_browser_exe() -> Optional[str]:
    candidates = [
        os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Google", "Chrome", "Application", "chrome.exe"),
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return shutil.which("msedge") or shutil.which("chrome")


def launch_native_window(
    url: str,
    ctx: AppContext,
    start_mode: str = "normal",
    low_vram: bool = True,
    silent_tray: bool = False,
) -> int:
    """Launch ultra-light single-process PyQt6 window with Volanta-style System Tray persistence."""
    if low_vram:
        os.environ.setdefault("QT_OPENGL", "software")
        os.environ.setdefault(
            "QTWEBENGINE_CHROMIUM_FLAGS",
            "--single-process --disable-gpu --disable-gpu-compositing "
            "--disable-extensions --disable-background-networking "
            "--disable-logging --js-flags=--max-old-space-size=48",
        )
    else:
        os.environ.setdefault(
            "QTWEBENGINE_CHROMIUM_FLAGS",
            "--single-process --disable-extensions --disable-logging --js-flags=--max-old-space-size=64",
        )

    from PyQt6.QtCore import Qt, QCoreApplication, QTimer, QUrl
    if low_vram:
        QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_UseSoftwareOpenGL)

    from PyQt6.QtGui import QAction, QIcon
    from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    from PyQt6.QtWidgets import QApplication, QMainWindow, QMenu, QSystemTrayIcon

    app = QApplication([sys.argv[0]])
    app.setApplicationName("SkyRadar24")
    app.setOrganizationName("SkyRadar24")
    app.setQuitOnLastWindowClosed(False)

    ico_path = resource_path("assets", "skyradar24.ico")
    icon = QIcon(ico_path) if os.path.exists(ico_path) else QIcon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    prof = QWebEngineProfile()
    prof.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
    prof.setHttpCacheMaximumSize(8 * 1024 * 1024)

    class RadarMainWindow(QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self._force_quit = False
            self._tray_hint_shown = False
            self.setWindowTitle("SkyRadar24 — MSFS Live Flight Tracker")
            if not icon.isNull():
                self.setWindowIcon(icon)
            self.resize(1360, 860)

            self.view = QWebEngineView(self)
            self.page = QWebEnginePage(prof, self.view)
            self.view.setPage(self.page)
            self.page.load(QUrl(url))
            self.setCentralWidget(self.view)

        def restore_window(self) -> None:
            self.showNormal()
            self.raise_()
            self.activateWindow()
            QTimer.singleShot(90, lambda: self.page.runJavaScript("if (window.skyForceSync) window.skyForceSync();"))

        def closeEvent(self, event) -> None:
            if not self._force_quit and bool(ctx.config.get("close_to_tray", True)) and QSystemTrayIcon.isSystemTrayAvailable():
                event.ignore()
                self.hide()
                if not self._tray_hint_shown:
                    self._tray_hint_shown = True
                    tray.showMessage(
                        "SkyRadar24 actif en arrière-plan",
                        "L'enregistrement du vol continue. Cliquez sur l'icône pour rouvrir.",
                        QSystemTrayIcon.MessageIcon.Information,
                        2500,
                    )
            else:
                event.accept()
                app.quit()

    win = RadarMainWindow()

    # System Tray Icon & Menu
    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip("SkyRadar24 — En attente de MSFS 2024")
    menu = QMenu()

    act_open = QAction("Ouvrir SkyRadar24", menu)
    act_open.triggered.connect(win.restore_window)
    menu.addAction(act_open)

    act_autostart = QAction("Démarrer avec MSFS 2024", menu)
    act_autostart.setCheckable(True)
    act_autostart.setChecked(is_autostart_enabled())

    def on_toggle_autostart(checked: bool) -> None:
        ok = set_autostart(checked, bool(ctx.config.get("autostart_tray", True)))
        if ok:
            ctx.config.update({"autostart_msfs": checked})
        act_autostart.setChecked(is_autostart_enabled())

    act_autostart.triggered.connect(on_toggle_autostart)
    menu.addAction(act_autostart)

    menu.addSeparator()
    act_quit = QAction("Quitter SkyRadar24", menu)

    def do_quit() -> None:
        win._force_quit = True
        tray.hide()
        win.close()

    act_quit.triggered.connect(do_quit)
    menu.addAction(act_quit)

    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda reason: win.restore_window()
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick)
        else None
    )
    tray.show()

    # Keep tray tooltip, autostart checkmark & MSFS auto-exit synced cleanly every 1.5s
    msfs_watch = {"seen": bool(is_msfs_running()), "gone_since": 0.0}
    tip_timer = QTimer(win)

    def update_tray_status() -> None:
        with ctx._lock:
            do_restore = ctx.restore_requested
            ctx.restore_requested = False
        if do_restore:
            win.restore_window()

        st = ctx.tracker.build_state()
        sim = st.get("sim") or {}
        ac = st.get("aircraft") or {}
        rt = st.get("route") or {}
        if sim.get("connected") and ac.get("has_position"):
            orig = (rt.get("origin") or {}).get("icao") or "---"
            dest = (rt.get("destination") or {}).get("icao") or "---"
            tray.setToolTip(
                f"SkyRadar24 — {ac.get('callsign')} ({orig}→{dest})\n"
                f"{ac.get('flight_level')} • {ac.get('gs_kt')} kt • {rt.get('rem_str')}"
            )
        else:
            tray.setToolTip("SkyRadar24 — En attente de MSFS 2024")
        act_autostart.setChecked(is_autostart_enabled())

        sim_conn = bool(ctx.sim.snapshot().get("connected"))
        if sim_conn or is_msfs_running():
            msfs_watch["seen"] = True
            msfs_watch["gone_since"] = 0.0
        elif msfs_watch["seen"] and bool(ctx.config.get("auto_exit_with_msfs", True)):
            now = time.time()
            if msfs_watch["gone_since"] == 0.0:
                msfs_watch["gone_since"] = now
            elif (now - msfs_watch["gone_since"]) >= 6.0:
                tip_timer.stop()
                do_quit()

    tip_timer.timeout.connect(update_tray_status)
    tip_timer.start(1500)

    if start_mode == "tray":
        win.hide()
        if not silent_tray:
            tray.showMessage("SkyRadar24 démarré", "Suivi de vol actif en arrière-plan.", QSystemTrayIcon.MessageIcon.Information, 2500)
    elif start_mode == "minimized":
        win.showMinimized()
    else:
        win.show()

    return app.exec()


def launch_browser_fallback(url: str, low_vram: bool = True) -> Optional[subprocess.Popen]:
    exe = find_browser_exe()
    if not exe:
        webbrowser.open(url)
        return None
    profile_dir = get_profile_dir()
    args: List[str] = [
        exe, f"--app={url}", f"--user-data-dir={profile_dir}",
        "--window-size=1360,860", "--no-first-run", "--no-default-browser-check",
        "--disable-extensions", "--disable-background-networking", "--disable-sync",
    ]
    if low_vram:
        args.extend(["--disable-gpu", "--disable-gpu-compositing"])
    return subprocess.Popen(args, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def run_self_test() -> int:
    print("[1/5] Initialisation des modules SkyRadar24...")
    cfg = ConfigStore()
    sim = SimConnectReader()
    airports = AirportWeatherService()
    simbrief = SimBriefService()
    tracker = FlightStateTracker(cfg, sim, airports, simbrief)
    ctx = AppContext(cfg, sim, airports, simbrief, tracker)

    print(f"[2/5] SimConnect DLL: {sim._dll_path or 'NONE'} | Airports DB: {len(airports._all_list)}")
    assert len(airports._all_list) > 20000, "Airports DB too small"
    res_search = airports.search("LFPO")
    assert res_search and res_search[0]["icao"] == "LFPO", "LFPO search failed"
    print("      LFPO lookup OK ->", res_search[0]["name"], res_search[0]["iata"])

    print("[3/5] Test SimBrief ID", cfg.get("simbrief_id"))
    ofp = simbrief.fetch_ofp(cfg.get("simbrief_id"), force=True)
    assert ofp and ofp["origin"]["icao"], "SimBrief fetch failed"
    print(f"      SimBrief OK -> {ofp['callsign']} ({ofp['origin']['icao']} -> {ofp['destination']['icao']}, {len(ofp['waypoints'])} wpts)")

    print("[4/5] Test Météo NOAA METAR/TAF (LSZH)...")
    wx = airports.get_airport_weather("LSZH", force_refresh=True)
    assert wx["metar"]["raw"], "METAR LSZH missing"
    assert wx["taf"]["raw"], "TAF LSZH missing"
    print(f"      LSZH OK -> {wx['metar']['flight_category']} | {wx['metar']['conditions']} | {wx['metar']['temp_c']}°C | {wx['metar']['wind_text']}")

    print("[5/5] Test Serveur HTTP + Proxy Tuiles FR24 + exe.xml...")
    srv, port = start_local_server(ctx, preferred_port=0)
    try:
        tile = ctx.tiles.get_tile("fr24", 7, 64, 44)
        assert tile and len(tile[0]) > 2000, "FR24 graded tile failed"
        print(f"      Serveur HTTP OK sur :{port} | Tuile FR24 gradée: {len(tile[0])} octets ({tile[1]}) | Autostart MSFS: {is_autostart_enabled()}")
    finally:
        srv.shutdown()
    print("SELF-TEST RÉUSSI À 100%.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="SkyRadar24 MSFS Flight Tracker")
    parser.add_argument("--self-test", action="store_true", help="Run automated backend diagnostics")
    parser.add_argument("--headless", action="store_true", help="Run HTTP backend without opening UI")
    parser.add_argument("--browser", action="store_true", help="Open inside system browser instead of native window")
    parser.add_argument("--tray", action="store_true", help="Start hidden in Windows system tray")
    parser.add_argument("--from-msfs", action="store_true", help="Launched automatically by MSFS 2024 exe.xml")
    parser.add_argument("--port", type=int, default=17424, help="Preferred local HTTP port")
    args = parser.parse_args()

    if args.self_test:
        return run_self_test()

    if not args.headless and not args.browser and not ensure_single_instance():
        try:
            import urllib.request
            req = urllib.request.Request("http://127.0.0.1:17424/api/show-window", data=b"{}", method="POST")
            urllib.request.urlopen(req, timeout=1.5).read()
            return 0
        except Exception:
            pass

    cfg = ConfigStore()
    if bool(cfg.get("autostart_msfs", True)) and not args.headless:
        set_autostart(True, bool(cfg.get("autostart_tray", True)))

    sim = SimConnectReader()
    sim.set_ai_enabled(bool(cfg.get("show_ai_traffic", False)))
    airports = AirportWeatherService()
    simbrief = SimBriefService()
    tracker = FlightStateTracker(cfg, sim, airports, simbrief)
    ctx = AppContext(cfg, sim, airports, simbrief, tracker)

    sim.start()
    tracker.start_background_recorder()
    prune_tile_cache_async()
    threading.Thread(target=lambda: tracker.trigger_simbrief_refresh(force=False), daemon=True).start()

    srv, port = start_local_server(
        ctx,
        preferred_port=int(args.port or 17424),
        bind_all=bool(cfg.get("lan_access", True)),
    )
    url = f"http://127.0.0.1:{port}/"
    if sys.stdout:
        print(f"SKYRADAR24_URL={url}", flush=True)
        if ctx.lan_url:
            print(f"SKYRADAR24_LAN_URL={ctx.lan_url}", flush=True)

    low_vram = bool(cfg.get("low_vram_mode", True))
    start_mode = "tray" if (args.tray or (args.from_msfs and bool(cfg.get("autostart_tray", True)))) else "normal"
    rc = 0
    try:
        if args.headless:
            while True:
                time.sleep(0.5)
        elif args.browser:
            launch_browser_fallback(url, low_vram=low_vram)
            while True:
                time.sleep(0.5)
        else:
            rc = launch_native_window(
                url,
                ctx,
                start_mode=start_mode,
                low_vram=low_vram,
                silent_tray=bool(args.from_msfs),
            )
    except KeyboardInterrupt:
        pass
    finally:
        tracker.stop_background_recorder()
        sim.stop()
        srv.shutdown()

    return rc


if __name__ == "__main__":
    raise SystemExit(main())
