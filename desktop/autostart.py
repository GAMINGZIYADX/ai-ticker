"""'Start with Windows': a shortcut in the user's Startup folder."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

log = logging.getLogger("ticker.autostart")

STARTUP_DIR = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
SHORTCUT = STARTUP_DIR / "AI Ticker.lnk"
FROZEN = getattr(sys, "frozen", False)
REPO_ROOT = Path(__file__).resolve().parent.parent

# Arguments come in through environment variables, so paths with spaces need no quoting.
_PS_CREATE = (
    "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:AIT_LNK);"
    "$s.TargetPath = $env:AIT_TARGET; $s.Arguments = $env:AIT_ARGS;"
    "$s.WorkingDirectory = $env:AIT_WORKDIR; $s.IconLocation = $env:AIT_ICON;"
    "$s.Description = 'AI Ticker'; $s.Save()"
)


def _target() -> tuple[str, str, str, str]:
    """(program, arguments, working dir, icon) for the shortcut."""
    if FROZEN:
        exe = sys.executable
        return exe, "", str(Path(exe).parent), exe
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    icon = REPO_ROOT / "desktop" / "assets" / "icon.ico"
    return str(pythonw), "-m desktop", str(REPO_ROOT), str(icon)


def is_enabled() -> bool:
    return SHORTCUT.exists()


def set_enabled(on: bool) -> bool:
    try:
        if not on:
            if SHORTCUT.exists():
                SHORTCUT.unlink()
                log.info("removed %s", SHORTCUT)
            return True
        program, args, workdir, icon = _target()
        env = dict(os.environ, AIT_LNK=str(SHORTCUT), AIT_TARGET=program, AIT_ARGS=args,
                   AIT_WORKDIR=workdir, AIT_ICON=icon)
        STARTUP_DIR.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PS_CREATE],
            env=env, check=True, capture_output=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        log.info("start with Windows: %s -> %s %s", SHORTCUT, program, args)
        return True
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("could not update the Startup shortcut: %s", e)
        return False


def sync(start_with_windows: bool) -> None:
    """Called at startup of the packaged app: make the shortcut match the setting
    (and point at this exe, in case it was moved)."""
    if not FROZEN:
        return
    if start_with_windows:
        set_enabled(True)
    elif is_enabled():
        set_enabled(False)
