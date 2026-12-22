"""Web demo for GradeFlow: a small Flask page over the existing CLI.

The CLI remains the graded deliverable; this module only drives it from a
browser so a live demo can show the three modes, their timings, the grades and
the Excel report without typing commands.

Run it with:  python web/app.py   then open http://127.0.0.1:5000
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from flask import (
    Flask,
    abort,
    jsonify,
    render_template,
    request,
    send_file,
    send_from_directory,
)
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # main.py, config.py ... live in the parent folder
    sys.path.insert(0, str(ROOT))

import config  # noqa: E402  (must come after the sys.path setup)

DATA = ROOT / "data"
SCANS = DATA / "scans"
WEB_OUT = DATA / "web"
MODES = ("sequential", "multiprocessing", "pipeline")
TIMEOUT = 900

_SUMMARY = re.compile(r"^(?P<key>[A-Za-z ]+?)\s*:\s*(?P<value>.+)$")
_SECONDS = re.compile(r"([\d.]+)\s*s\b")

app = Flask(__name__)


def _dataset(sheets: int) -> Path:
    """Return a scan folder with (at most) `sheets` images.

    Small subsets are copied once into data/demo_<n>/ so a quick demo run does
    not have to grade all 100 scans; the full folder is used when it fits.
    """
    images = sorted(
        path for path in SCANS.iterdir()
        if path.is_file() and path.suffix.lower() in config.IMAGE_EXTENSIONS
    ) if SCANS.is_dir() else []
    if not images:
        raise FileNotFoundError(
            "no scans found: run  python main.py simulate --count 100  first"
        )

    sheets = max(1, min(sheets, len(images)))
    if sheets == len(images):
        return SCANS

    target = DATA / f"demo_{sheets}"
    if len(list(target.glob("*.png"))) != sheets:
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True)
        for path in images[:sheets]:
            shutil.copy2(path, target / path.name)
        for name in ("answer_key.json", "ground_truth.json"):
            if (SCANS / name).exists():
                shutil.copy2(SCANS / name, target / name)
    return target


def _parse(stdout: str) -> dict:
    """Turn the CLI summary block into a dictionary the page can render."""
    info: dict = {}
    for line in stdout.splitlines():
        match = _SUMMARY.match(line.strip())
        if not match:
            continue
        key = match.group("key").strip().lower()
        value = match.group("value").strip()
        if key == "time":
            seconds = _SECONDS.search(value)
            info["seconds"] = float(seconds.group(1)) if seconds else None
        elif key == "sheets":
            info["sheets"] = int(value)
        elif key == "errors":
            info["errors"] = int(value)
        elif key in ("detection accuracy", "average score"):
            name = "accuracy" if key == "detection accuracy" else "average"
            info[name] = float(value.rstrip("% "))
    return info


def _run_mode(mode: str, dataset: Path, negative: float) -> dict:
    """Run one CLI mode as a subprocess and return its summary."""
    WEB_OUT.mkdir(parents=True, exist_ok=True)
    out = WEB_OUT / f"{mode}.xlsx"
    command = [
        sys.executable, str(ROOT / "main.py"), "grade",
        "--scans", str(dataset),
        "--key", str(dataset / "answer_key.json"),
        "--mode", mode,
        "--negative", str(negative),
        "--out", str(out),
    ]
    completed = subprocess.run(
        command, cwd=str(ROOT), capture_output=True, text=True, timeout=TIMEOUT
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip().splitlines()
        raise RuntimeError(f"{mode} failed: {detail[-1] if detail else 'unknown error'}")

    result = {"mode": mode, "stdout": completed.stdout.strip(), "xlsx": str(out)}
    result.update(_parse(completed.stdout))
    return result


def _workbook(xlsx: Path) -> dict:
    """Read the Results rows and the headline Stats values of a report."""
    workbook = load_workbook(xlsx, read_only=True)
    rows = [list(row) for row in workbook["Results"].iter_rows(values_only=True)]
    stats: dict = {}
    for row in workbook["Stats"].iter_rows(values_only=True):
        if len(row) > 1 and row[0] and isinstance(row[1], (int, float)):
            stats.setdefault(str(row[0]), row[1])
    workbook.close()
    return {"header": rows[0], "rows": rows[1:101], "stats": stats}


def _scan_count() -> int:
    """How many scans are available on disk."""
    if not SCANS.is_dir():
        return 0
    return sum(1 for path in SCANS.iterdir()
               if path.suffix.lower() in config.IMAGE_EXTENSIONS)


@app.get("/")
def index():
    """Render the single demo page."""
    key = {}
    key_file = SCANS / "answer_key.json"
    if key_file.exists():
        key = json.loads(key_file.read_text(encoding="utf-8"))
    scans = _scan_count()
    return render_template(
        "index.html",
        questions=key.get("n_questions", config.DEFAULT_QUESTIONS),
        choices=key.get("n_choices", config.DEFAULT_CHOICES),
        answers=key.get("answers", []),
        scans=scans,
        has_sheet=(DATA / "sheet.png").exists(),
        has_scan=(SCANS / "student_001.png").exists(),
        has_chart=(DATA / "benchmark" / "benchmark_chart.png").exists(),
        has_key=bool(key),
    )


@app.post("/api/run")
def api_run():
    """Grade the selected dataset in every requested mode."""
    payload = request.get_json(silent=True) or {}
    modes = [mode for mode in payload.get("modes", MODES) if mode in MODES] or list(MODES)
    try:
        sheets = int(payload.get("sheets", 100))
        negative = float(payload.get("negative") or 0)
    except (TypeError, ValueError):
        return jsonify({"error": "sheets and negative must be numbers"}), 400

    try:
        dataset = _dataset(sheets)
        runs = [_run_mode(mode, dataset, negative) for mode in modes]
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        return jsonify({"error": str(exc)}), 500

    table = _workbook(Path(runs[-1]["xlsx"]))
    return jsonify({"runs": runs, "table": table})


@app.get("/media/<path:name>")
def media(name: str):
    """Serve the sheet previews and the benchmark chart."""
    if name == "sheet.png":
        return send_from_directory(DATA, "sheet.png")
    if name == "benchmark_chart.png":
        return send_from_directory(DATA / "benchmark", "benchmark_chart.png")
    if name.startswith("scan/") and Path(name[5:]).name == name[5:]:
        return send_from_directory(SCANS, name[5:])
    abort(404)


@app.get("/download")
def download():
    """Download the Excel report produced by the last pipeline run."""
    target = WEB_OUT / "pipeline.xlsx"
    if not target.exists():
        abort(404)
    return send_file(target, as_attachment=True, download_name="gradeflow_results.xlsx")


if __name__ == "__main__":
    # debug=False: the reloader would spawn a second process and break the
    # process pool used by the multiprocessing mode.
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
