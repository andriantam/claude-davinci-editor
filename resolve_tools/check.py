"""Connection self-test for DaVinci Resolve. Read-only: it never saves, renames or deletes.

    resolve-editor check          # table on the console; report kept in the cache
    resolve-editor check --json   # the same report as JSON on stdout

Each check is PASS, WARN (works, but something is off) or FAIL (blocks the work).
Exit code 0 means every critical check passed.
"""

from __future__ import annotations

import json
import platform
import sys
from dataclasses import asdict, dataclass
from datetime import datetime

from resolve_tools import cache
from resolve_tools.connect import connect, describe_app, load_module, resolve_paths
from resolve_tools.inspect_project import count_bins, walk_bins

MIN_PYTHON = (3, 11)


@dataclass
class CheckResult:
    name: str
    status: str  # PASS | WARN | FAIL
    critical: bool
    detail: str


def run_checks() -> tuple[list[CheckResult], dict]:
    results: list[CheckResult] = []
    facts: dict = {}

    def record(name: str, critical: bool, fn):
        try:
            status, detail, value = fn()
        except Exception as exc:  # noqa: BLE001 - every failure becomes a readable check result
            status, detail, value = "FAIL", f"{type(exc).__name__}: {exc}", None
        results.append(CheckResult(name, status, critical, detail))
        return value

    # 1. Interpreter
    def py_version():
        ok = sys.version_info >= MIN_PYTHON
        need = ".".join(map(str, MIN_PYTHON))
        return ("PASS" if ok else "FAIL", f"Python {sys.version.split()[0]} on {platform.system()} (needs {need}+)", None)

    record("python interpreter", True, py_version)

    # 2. Install paths
    def paths():
        api, lib = resolve_paths()
        ok = (api / "Modules" / "DaVinciResolveScript.py").exists() and lib.exists()
        facts["api_dir"], facts["lib_path"] = str(api), str(lib)
        return ("PASS" if ok else "FAIL", f"scripting API: {api}\nfusionscript: {lib}", None)

    record("resolve install paths", True, paths)

    # 3. Module import
    def module():
        api, lib = resolve_paths()
        load_module(api, lib)
        return ("PASS", "DaVinciResolveScript imported", None)

    record("import DaVinciResolveScript", True, module)

    # 4. Live connection
    holder: dict = {}

    def live():
        resolve = connect()
        holder["resolve"] = resolve
        info = describe_app(resolve)
        facts["app"] = info
        return ("PASS", f"{info['product']} {info['version']}", info)

    record("connect to running Resolve", True, live)

    resolve = holder.get("resolve")
    if resolve is None:
        return results, facts

    # 5. Edition
    def edition():
        product = facts["app"]["product"]
        if facts["app"]["is_studio"]:
            return ("PASS", f"{product} (external scripting allowed)", None)
        return ("WARN", f"{product}: the free edition may refuse external scripts", None)

    record("edition is Studio", False, edition)

    # 6. Project open
    holder.clear()

    def project():
        pm = resolve.GetProjectManager()
        current = pm.GetCurrentProject() if pm else None
        if current is None:
            return ("FAIL", "no project is open in Resolve", None)
        holder["project"] = current
        facts["project"] = current.GetName()
        fps = current.GetSetting("timelineFrameRate")
        res = f"{current.GetSetting('timelineResolutionWidth')}x{current.GetSetting('timelineResolutionHeight')}"
        return ("PASS", f"'{current.GetName()}'  {fps} fps  {res}", None)

    record("project open", True, project)
    project_obj = holder.get("project")
    if project_obj is None:
        return results, facts

    # 7. Media pool / bins
    def bins():
        root = project_obj.GetMediaPool().GetRootFolder()
        tree = walk_bins(root)
        bin_count, clip_count = count_bins(tree)
        facts["media_pool"] = {"bins": bin_count, "clips": clip_count}
        status = "PASS" if clip_count > 0 else "WARN"
        return (status, f"{bin_count} bins, {clip_count} clips in the media pool", None)

    record("media pool readable", True, bins)

    # 8. Timelines
    def timelines():
        count = project_obj.GetTimelineCount() or 0
        names = []
        for i in range(1, count + 1):
            tl = project_obj.GetTimelineByIndex(i)
            if tl is not None:
                names.append(tl.GetName())
        facts["timelines"] = names
        status = "PASS" if count > 0 else "WARN"
        return (status, f"{count} timelines: " + (", ".join(repr(n) for n in names) or "none"), None)

    record("timelines enumerable", True, timelines)

    # 9. Current timeline
    def current():
        tl = project_obj.GetCurrentTimeline()
        if tl is None:
            return ("WARN", "no timeline is open on the Edit page", None)
        facts["current_timeline"] = tl.GetName()
        return ("PASS", f"current timeline: '{tl.GetName()}'", None)

    record("current timeline", False, current)

    # 10. Current page (read-only: reads the page, switches nothing)
    def page():
        return ("PASS", f"current page: {resolve.GetCurrentPage()}", None)

    record("current page", False, page)

    return results, facts


def print_table(results: list[CheckResult]) -> None:
    width = max(len(r.name) for r in results)
    for r in results:
        lines = r.detail.splitlines() or [""]
        print(f"[{r.status}] {r.name:<{width}}  {lines[0]}")
        for line in lines[1:]:
            print(f"       {' ' * width}  {line}")


def run(as_json: bool = False) -> int:
    results, facts = run_checks()
    critical_failures = [r for r in results if r.critical and r.status == "FAIL"]
    verdict = "CONNECTED" if not critical_failures else "NOT READY"
    report = {
        "verdict": verdict,
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "facts": facts,
        "checks": [asdict(r) for r in results],
    }
    path = cache.write_check_report(report)
    if as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print_table(results)
        print(f"\nVerdict: {verdict}")
        print(f"Cached report: {path}")
    return 0 if not critical_failures else 1
