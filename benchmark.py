"""Benchmark every execution mode, on a real disk and on a SIMULATED slow one.

Times are wall-clock (time.perf_counter), averaged over repeats.  The module
also proves that every mode returns identical scores, and draws a chart with
wall-clock time, speedup and the slow-storage scenario.

Scenario 2 is labelled SIMULATED everywhere: the slow storage is a
`time.sleep()` of 30 ms per file, not a measurement of a real network drive.
"""

from __future__ import annotations

import csv
import os
import time
from functools import partial
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless: never try to open a window
import matplotlib.pyplot as plt  # noqa: E402

import config
import pipeline
import sheet
import simulate

# Latency injected through `config.IO_LATENCY_MS`: `pipeline._load_task` sleeps
# this long before every read, which models a network drive or a USB stick.
SLOW_STORAGE_MS = 30
SLOW_READER_THREADS = (1, 4, 8)


def build_dataset(size: int, root: Path) -> tuple[Path, dict]:
    """Create (or reuse) a scan folder of `size` sheets with its answer key."""
    scans = root / f"scans_{size}"
    key_path = scans / "answer_key.json"
    generated = len(list(scans.glob("student_*.png"))) if scans.is_dir() else 0
    if generated < size or not key_path.exists():
        simulate.simulate_sheets(
            size, config.DEFAULT_QUESTIONS, config.DEFAULT_CHOICES,
            scans, seed=size,
        )
    return scans, sheet.load_answer_key(key_path)


def _measure(run, repeats: int) -> tuple[float, list]:
    """Run `run` `repeats` times; return the mean duration and last results."""
    durations = []
    results = []
    for _ in range(repeats):
        start = time.perf_counter()
        results = run()
        durations.append(time.perf_counter() - start)
    return sum(durations) / len(durations), results


def _signature(results: list) -> list:
    """Order-independent fingerprint of a result list, for equality checks."""
    return sorted(
        (r.student_id, r.score, r.status, tuple(r.detected)) for r in results
    )


def _slow_scenarios(scans: Path, key: dict, n_proc: int) -> list[tuple[str, object]]:
    """(name, callable) pairs compared under the simulated storage latency."""
    return [
        ("slow30ms_sequential", partial(pipeline.run_sequential, scans, key)),
        (f"slow30ms_multiprocessing_{n_proc}p",
         partial(pipeline.run_multiprocessing, scans, key, n_proc)),
        *[(f"slow30ms_pipeline_{n_proc}p_{threads}t",
           partial(pipeline.run_pipeline, scans, key, n_proc, threads, None))
          for threads in SLOW_READER_THREADS],
    ]


def run_benchmark(
    sizes: list[int], root: str | Path = "data/benchmark", repeats: int = 3
) -> tuple[Path, Path]:
    """Benchmark all modes, with and without simulated slow storage.

    Writes benchmark_results.csv and benchmark_chart.png.  Returns their paths.
    """
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    cpu_count = os.cpu_count() or 1
    process_counts = sorted({2, 4, cpu_count})
    io_threads = min(config.DEFAULT_IO_THREADS, cpu_count)

    rows: list[dict] = []
    per_size: dict[int, dict[str, float]] = {}
    slow_per_size: dict[int, dict[str, float]] = {}

    for size in sizes:
        scans, key = build_dataset(size, root)
        print(f"\n--- {size} sheets ({cpu_count} logical CPUs) ---", flush=True)

        sequential_time, reference = _measure(
            lambda: pipeline.run_sequential(scans, key), repeats
        )
        timings: dict[str, float] = {"sequential": sequential_time}
        signatures = {"sequential": _signature(reference)}

        for processes in process_counts:
            name = f"multiprocessing_{processes}p"
            timings[name], results = _measure(
                lambda p=processes: pipeline.run_multiprocessing(scans, key, p),
                repeats,
            )
            signatures[name] = _signature(results)

        name = f"pipeline_{cpu_count}p_{io_threads}t"
        timings[name], results = _measure(
            lambda: pipeline.run_pipeline(scans, key, cpu_count, io_threads, None),
            repeats,
        )
        signatures[name] = _signature(results)

        identical = all(sig == signatures["sequential"]
                        for sig in signatures.values())
        print(f"results identical: {identical}")

        per_size[size] = timings
        for mode, seconds in timings.items():
            rows.append(
                {
                    "size": size,
                    "latency_ms": 0,
                    "mode": mode,
                    "mean_seconds": round(seconds, 3),
                    "sheets_per_second": round(size / seconds, 2) if seconds else 0,
                    "speedup": round(sequential_time / seconds, 2) if seconds else 0,
                }
            )
            print(f"  {mode:<26} {seconds:7.2f} s   "
                  f"speedup {sequential_time / seconds:5.2f}x", flush=True)

    # --- Scenario 2: SIMULATED slow storage ---------------------------------
    # Nothing here is really slow: each file read sleeps 30 ms on purpose.  This
    # isolates the I/O-bound part of the job, where threads should win and
    # processes should not.
    #
    # Note on the comparison: `run_multiprocessing` reads every file *first*,
    # sequentially, and only then starts its pool - under 30 ms of latency that
    # sequential read phase is paid in full, on one thread.  `run_pipeline`
    # reads inside its reader threads while the workers already grade the
    # sheets that arrived, so reading and computing overlap.  The gap between
    # the two bars is mostly that phase, not a slower OMR.
    n_proc = min(config.DEFAULT_PROCESSES, cpu_count)
    config.IO_LATENCY_MS = SLOW_STORAGE_MS
    try:
        for size in sizes:
            scans, key = build_dataset(size, root)
            print(f"\n--- {size} sheets, SIMULATED {SLOW_STORAGE_MS} ms/file ---",
                  flush=True)

            timings = {}
            signatures = {}
            for mode, run in _slow_scenarios(scans, key, n_proc):
                # One repeat: a fixed 30 ms sleep per file dominates the noise.
                timings[mode], results = _measure(run, 1)
                signatures[mode] = _signature(results)

            base = timings["slow30ms_sequential"]
            identical = all(sig == signatures["slow30ms_sequential"]
                            for sig in signatures.values())
            print(f"results identical: {identical}")
            slow_per_size[size] = timings

            for mode, seconds in timings.items():
                rows.append(
                    {
                        "size": size,
                        "latency_ms": SLOW_STORAGE_MS,
                        "mode": mode,
                        "mean_seconds": round(seconds, 3),
                        "sheets_per_second": round(size / seconds, 2) if seconds else 0,
                        "speedup": round(base / seconds, 2) if seconds else 0,
                    }
                )
                print(f"  {mode:<26} {seconds:7.2f} s   "
                      f"speedup {base / seconds:5.2f}x", flush=True)
    finally:
        config.IO_LATENCY_MS = 0  # always leave the real setting behind

    csv_path = root / "benchmark_results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["size", "latency_ms", "mode", "mean_seconds",
                                "sheets_per_second", "speedup"]
        )
        writer.writeheader()
        writer.writerows(rows)

    chart_path = root / "benchmark_chart.png"
    _draw_chart(per_size, slow_per_size, sizes, process_counts, cpu_count,
                io_threads, chart_path)
    return csv_path, chart_path


def _short(mode: str) -> str:
    """Compact mode label for the slow-storage axis."""
    return (mode.replace("slow30ms_", "")
                .replace("multiprocessing", "mp")
                .replace("pipeline_", "pipe ")
                .replace("_", " "))


def _draw_chart(
    per_size: dict[int, dict[str, float]],
    slow_per_size: dict[int, dict[str, float]],
    sizes: list[int],
    process_counts: list[int],
    cpu_count: int,
    io_threads: int,
    out_path: Path,
) -> None:
    """Draw mean time, speedup, and the SIMULATED slow-storage comparison."""
    modes = ["sequential"] + [f"multiprocessing_{p}p" for p in process_counts]
    modes.append(f"pipeline_{cpu_count}p_{io_threads}t")

    fig, (time_ax, speed_ax, slow_ax) = plt.subplots(1, 3, figsize=(18, 5))
    for mode in modes:
        times = [per_size[size][mode] for size in sizes]
        time_ax.plot(sizes, times, marker="o", label=mode)
        speed_ax.plot(sizes, [per_size[size]["sequential"] / t for size, t in zip(sizes, times)],
                      marker="o", label=mode)

    for ax, title, ylabel in (
        (time_ax, "Wall-clock time (real disk)", "seconds (mean of repeats)"),
        (speed_ax, "Speedup vs sequential (real disk)", "x times faster"),
    ):
        ax.set_title(title)
        ax.set_xlabel("number of sheets")
        ax.set_ylabel(ylabel)
        ax.set_xticks(sizes)
        ax.grid(True, alpha=0.3)
        ax.legend(fontsize=8)

    # Third panel: bars at the largest size, because the ordering is the point.
    biggest = max(sizes)
    slow_modes = list(slow_per_size[biggest])
    slow_ax.bar(
        range(len(slow_modes)),
        [slow_per_size[biggest][mode] for mode in slow_modes],
        color=["#777777" if "sequential" in m else "#3b7dd8" for m in slow_modes],
    )
    slow_ax.set_xticks(range(len(slow_modes)))
    slow_ax.set_xticklabels([_short(m) for m in slow_modes], rotation=20,
                            ha="right", fontsize=8)
    slow_ax.set_ylabel("seconds")
    slow_ax.set_title(f"SIMULATED storage, {SLOW_STORAGE_MS} ms/file, {biggest} sheets")
    slow_ax.grid(True, axis="y", alpha=0.3)

    fig.suptitle("GradeFlow: process pool vs threads+processes pipeline")
    fig.text(0.5, 0.005,
             f"The right panel uses a simulated {SLOW_STORAGE_MS} ms delay per file "
             "(time.sleep), not a real slow disk.",
             ha="center", fontsize=8, style="italic")
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
