"""
Environment diagnostics for YouTube Channel Analyzer.

Checks everything the scanner depends on and reports each result with a
clear status so the user knows exactly what is missing before starting a
scan:

* Python version
* yt-dlp availability and version
* yt-dlp-supported JavaScript runtimes (Node.js, Deno, Bun, QuickJS)
* Installed browsers that can provide cookies (Chrome, Edge, Firefox,
  Brave, Opera, Vivaldi)
* Basic network reachability of youtube.com
"""

from __future__ import annotations

import os
import platform
import shutil
import socket
import sys
from dataclasses import dataclass

import analyzer_core as core

STATUS_OK = "ok"
STATUS_MISSING = "missing"
STATUS_WARNING = "warning"
STATUS_ERROR = "error"


@dataclass
class DiagnosticCheck:
    """One environment check with a machine-readable status."""

    name: str
    status: str  # ok | missing | warning | error
    detail: str


# Browser name -> (display name, [candidate profile/install directories])
_BROWSER_PATHS: dict[str, tuple[str, list[str]]] = {
    "chrome": (
        "Chrome",
        [
            r"%LOCALAPPDATA%\Google\Chrome\User Data",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            "~/.config/google-chrome",
        ],
    ),
    "edge": (
        "Edge",
        [
            r"%LOCALAPPDATA%\Microsoft\Edge\User Data",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            "~/.config/microsoft-edge",
        ],
    ),
    "firefox": (
        "Firefox",
        [
            r"%APPDATA%\Mozilla\Firefox\Profiles",
            r"C:\Program Files\Mozilla Firefox\firefox.exe",
            "~/.mozilla/firefox",
        ],
    ),
    "brave": (
        "Brave",
        [
            r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\User Data",
            "~/.config/BraveSoftware/Brave-Browser",
        ],
    ),
    "opera": (
        "Opera",
        [
            r"%APPDATA%\Opera Software\Opera Stable",
            "~/.config/opera",
        ],
    ),
    "vivaldi": (
        "Vivaldi",
        [
            r"%LOCALAPPDATA%\Vivaldi\User Data",
            "~/.config/vivaldi",
        ],
    ),
}

_BROWSER_EXECUTABLES = {
    "chrome": ("chrome", "google-chrome", "chrome.exe"),
    "edge": ("msedge", "msedge.exe", "microsoft-edge"),
    "firefox": ("firefox", "firefox.exe"),
    "brave": ("brave", "brave-browser", "brave.exe"),
    "opera": ("opera", "opera.exe"),
    "vivaldi": ("vivaldi", "vivaldi.exe"),
}


def _check_python() -> DiagnosticCheck:
    version = platform.python_version()
    if sys.version_info >= (3, 10):
        return DiagnosticCheck("Python", STATUS_OK, f"Python {version}")
    return DiagnosticCheck(
        "Python",
        STATUS_ERROR,
        f"Python {version} is too old — Python 3.10 or newer is required.",
    )


def _check_pyside6() -> DiagnosticCheck:
    try:
        import PySide6

        return DiagnosticCheck(
            "PySide6", STATUS_OK, f"PySide6 {PySide6.__version__} is installed"
        )
    except ImportError:
        return DiagnosticCheck(
            "PySide6",
            STATUS_MISSING,
            "PySide6 is not installed — run setup_dependencies.bat first.",
        )


def _check_yt_dlp() -> DiagnosticCheck:
    try:
        import yt_dlp

        return DiagnosticCheck(
            "yt-dlp", STATUS_OK, f"yt-dlp {yt_dlp.version.__version__} is installed"
        )
    except ImportError:
        return DiagnosticCheck(
            "yt-dlp",
            STATUS_MISSING,
            "yt-dlp is not installed — run setup_dependencies.bat first.",
        )


def _check_js_runtimes() -> DiagnosticCheck:
    detected = core.detect_js_runtimes()
    if not detected:
        return DiagnosticCheck(
            "JavaScript runtimes",
            STATUS_WARNING,
            "No supported yt-dlp JavaScript runtime was detected. "
            "Install a supported current Node.js, Deno, Bun, or QuickJS runtime "
            "and make sure it is on PATH if YouTube extraction needs it.",
        )
    detail = ", ".join(
        f"{name} ({runtime['path']})" for name, runtime in detected.items()
    )
    return DiagnosticCheck("JavaScript runtimes", STATUS_OK, f"Supported: {detail}")


def detect_browsers() -> list[str]:
    """Return the internal names of browsers found on this machine."""
    found: list[str] = []
    for name, (_display, paths) in _BROWSER_PATHS.items():
        if any(shutil.which(exe) for exe in _BROWSER_EXECUTABLES.get(name, ())):
            found.append(name)
            continue
        for candidate in paths:
            expanded = os.path.expandvars(os.path.expanduser(candidate))
            if os.path.exists(expanded):
                found.append(name)
                break
    return found


def _check_browsers() -> DiagnosticCheck:
    found = detect_browsers()
    if not found:
        return DiagnosticCheck(
            "Browsers (for optional cookies)",
            STATUS_WARNING,
            "No supported browser was detected. Cookie-based sign-in will "
            "not be available; scans still work without it.",
        )
    display = ", ".join(_BROWSER_PATHS[name][0] for name in found)
    return DiagnosticCheck(
        "Browsers (for optional cookies)",
        STATUS_OK,
        f"Detected: {display}",
    )


def _check_network() -> DiagnosticCheck:
    try:
        with socket.create_connection(("www.youtube.com", 443), timeout=8):
            return DiagnosticCheck(
                "Network (youtube.com)",
                STATUS_OK,
                "youtube.com is reachable on port 443.",
            )
    except OSError as exc:
        return DiagnosticCheck(
            "Network (youtube.com)",
            STATUS_ERROR,
            f"Cannot reach youtube.com ({exc}). Check your internet connection.",
        )


def run_diagnostics(check_network: bool = True) -> list[DiagnosticCheck]:
    """Run all environment checks and return their results in order."""
    checks = [
        _check_python(),
        _check_pyside6(),
        _check_yt_dlp(),
        _check_js_runtimes(),
        _check_browsers(),
    ]
    if check_network:
        checks.append(_check_network())
    return checks


__all__ = [
    "STATUS_OK",
    "STATUS_MISSING",
    "STATUS_WARNING",
    "STATUS_ERROR",
    "DiagnosticCheck",
    "detect_browsers",
    "run_diagnostics",
]
