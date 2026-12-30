#!/usr/bin/env python3
"""Run only in the disposable CI VM, on a private Xvfb display and session bus."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

if sys.argv[1:] not in (["calculator"], ["weather"], ["calendar"]) or os.getenv("GITHUB_ACTIONS") != "true":
    raise SystemExit("Disposable application CI only")
APP = "org.nextks." + sys.argv[1]
out = Path("tmp/controls", sys.argv[1]).resolve()
out.mkdir(parents=True)
config = out / "config"
(config / "kos").mkdir(parents=True)
(config / "kwinrc").write_text("[org.kde.kdecoration2]\nlibrary=org.kde.breeze\n[Plugins]\nkos_bridgeEnabled=true\n")
(config / "kos/window-appearance.json").write_text('{"version":2,"enabled":true}')
plugins = out / "plugins/kwin/effects/plugins"
plugins.mkdir(parents=True)
shutil.copy2(Path("tmp/bridge/kos_bridge.so"), plugins)
sock = f"wayland-controls-{os.getpid()}"
qdbus = shutil.which("qdbus6") or shutil.which("qdbus-qt6") or "/usr/lib/qt6/bin/qdbus"
env = dict(os.environ, XDG_CONFIG_HOME=str(config), QT_PLUGIN_PATH=str(out / "plugins"),
           LIBGL_ALWAYS_SOFTWARE="1", KWIN_COMPOSE="O2", QT_LOGGING_RULES="kwin_core.debug=true")


def check_window(scenario):
    args = ["flatpak", "run", "--unshare=network", "--env=QT_QPA_PLATFORM=wayland",
            "--env=LIBGL_ALWAYS_SOFTWARE=1", "--env=QT_QUICK_BACKEND=software", APP]
    proc = subprocess.Popen(args, env=dict(os.environ, WAYLAND_DISPLAY=sock))
    try:
        end = time.monotonic() + 50
        while time.monotonic() < end:
            if proc.poll() is not None:
                raise RuntimeError(f"Window exited before takeover: {proc.returncode}")
            query = subprocess.run([qdbus, "org.kde.KWin", "/Effects", "org.kde.kwin.Effects.debug",
                                    "kos_bridge", "window-controls"], text=True, capture_output=True, timeout=5)
            if query.returncode == 0 and query.stdout.strip().startswith("{"):
                windows = json.loads(query.stdout)["windows"]
                painted = [w for w in windows if w.get("painted") and w.get("cooperative")
                           and not w.get("background") and not w.get("sampling")]
                if len(painted) >= 1:
                    print("Confirmed KWin cooperative rendering", scenario, [w["localRect"] for w in painted])
                    print("Window evidence", painted, flush=True)
                    time.sleep(1.5)
                    capture = out / f"{scenario}-kwin.png"
                    capture_env = dict(os.environ, WAYLAND_DISPLAY=sock, XDG_SESSION_TYPE="wayland",
                                       XDG_CURRENT_DESKTOP="KDE", QT_QPA_PLATFORM="wayland")
                    subprocess.run(["spectacle", "-b", "-n", "-f", "-o", str(capture)],
                                   env=capture_env, check=True, timeout=20)
                    if not capture.is_file() or capture.stat().st_size < 9000:
                        raise RuntimeError("Missing composited screen")
                    break
            time.sleep(.15)
        else:
            raise RuntimeError("No painted cooperative controls reported by KWin")
        if proc.poll() is not None:
            raise RuntimeError("Application exited during KWin acceptance")
    finally:
        if proc.poll() is None:
            subprocess.run(["flatpak", "kill", APP], check=False, timeout=15)
            proc.wait(timeout=20)


kwin = subprocess.Popen(["kwin_wayland", "--virtual", "--socket", sock,
                         "--width", "1520", "--height", "1040", "--no-lockscreen",
                         "--no-global-shortcuts", "--no-kactivities"], env=env)
try:
    for _ in range(150):
        if kwin.poll() is not None:
            raise RuntimeError("Nested KWin exited")
        if (Path(os.environ["XDG_RUNTIME_DIR"]) / sock).is_socket():
            break
        time.sleep(.2)
    else:
        raise RuntimeError("No nested Wayland socket")
    time.sleep(2)
    check_window(sys.argv[1])
finally:
    if kwin.poll() is None:
        kwin.terminate()
        kwin.wait(timeout=15)
