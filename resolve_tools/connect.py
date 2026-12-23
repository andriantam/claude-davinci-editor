"""Connect to a running DaVinci Resolve Studio through its official scripting API.

Standard library only. The only third-party code involved is Blackmagic's own
``DaVinciResolveScript`` module, which ships inside the Resolve installation.

Requirements on the machine:
  * DaVinci Resolve STUDIO is running, with a project open.
    (The free edition refuses external scripts.)
  * Preferences > System > General > External scripting using = Local.

Settings, highest priority first:
  1. environment variables RESOLVE_SCRIPT_API and RESOLVE_SCRIPT_LIB
  2. <cache root>/config.json, keys "script_api" and "script_lib"
  3. the default install location for this operating system
"""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path
from typing import Any

from resolve_tools import cache

# Default install locations per OS, as documented by Blackmagic.
# macOS has been tested with Resolve Studio 21.2. Windows and Linux are the
# documented defaults and have not been tested.
DEFAULT_PATHS = {
    "Darwin": {
        "api": "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting",
        "lib": "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so",
    },
    "Windows": {
        "api": r"%PROGRAMDATA%\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting",
        "lib": r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll",
    },
    "Linux": {
        "api": "/opt/resolve/Developer/Scripting",
        "lib": "/opt/resolve/libs/Fusion/fusionscript.so",
    },
}


class ResolveConnectionError(RuntimeError):
    """Raised with a message that says what to fix."""


def resolve_paths() -> tuple[Path, Path]:
    """Return (scripting API folder, fusionscript library) for this machine."""
    settings: dict[str, Any] = cache.load_settings()
    defaults = DEFAULT_PATHS.get(platform.system(), DEFAULT_PATHS["Linux"])
    api = os.environ.get("RESOLVE_SCRIPT_API") or settings.get("script_api") or defaults["api"]
    lib = os.environ.get("RESOLVE_SCRIPT_LIB") or settings.get("script_lib") or defaults["lib"]
    return Path(os.path.expandvars(api)), Path(os.path.expandvars(lib))


def load_module(api_dir: Path, lib_path: Path):
    """Import Blackmagic's DaVinciResolveScript module and return it."""
    modules_dir = api_dir / "Modules"
    if not (modules_dir / "DaVinciResolveScript.py").exists():
        raise ResolveConnectionError(
            f"DaVinciResolveScript.py not found in {modules_dir}. Is DaVinci Resolve installed? "
            "Set RESOLVE_SCRIPT_API, or script_api in <cache>/config.json."
        )
    if not lib_path.exists():
        raise ResolveConnectionError(
            f"fusionscript library not found at {lib_path}. "
            "Set RESOLVE_SCRIPT_LIB, or script_lib in <cache>/config.json."
        )
    # The module reads these at import time to locate fusionscript.
    os.environ["RESOLVE_SCRIPT_API"] = str(api_dir)
    os.environ["RESOLVE_SCRIPT_LIB"] = str(lib_path)
    if str(modules_dir) not in sys.path:
        sys.path.insert(0, str(modules_dir))
    try:
        import DaVinciResolveScript as dvr  # type: ignore  # provided by Resolve
    except Exception as exc:  # noqa: BLE001 - surface any import failure with context
        raise ResolveConnectionError(f"Could not import DaVinciResolveScript: {exc}") from exc
    return dvr


def connect(app_name: str = "Resolve"):
    """Return the live Resolve application object, or raise ResolveConnectionError."""
    api_dir, lib_path = resolve_paths()
    dvr = load_module(api_dir, lib_path)
    resolve = dvr.scriptapp(app_name)
    if resolve is None:
        raise ResolveConnectionError(
            "scriptapp('Resolve') returned None. Check that:\n"
            "  1. DaVinci Resolve is open and fully loaded (not still starting or quitting);\n"
            "  2. Preferences > System > General > External scripting using = Local;\n"
            "  3. you are running DaVinci Resolve STUDIO (the free edition refuses external scripts);\n"
            "  4. this Python interpreter is 3.11 or newer."
        )
    return resolve


def describe_app(resolve) -> dict[str, Any]:
    """Small, JSON-safe summary of the running application."""
    return {
        "product": resolve.GetProductName(),
        "version": resolve.GetVersionString(),
        "is_studio": "studio" in str(resolve.GetProductName()).lower(),
        "python": sys.version.split()[0],
    }
