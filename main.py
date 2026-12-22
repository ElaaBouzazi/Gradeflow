"""GradeFlow command line interface.

Subcommands:
  generate   create a printable blank sheet + answer key
  simulate   create fake filled scans + ground truth
  grade      grade a folder of scans (sequential | multiprocessing | pipeline)
  benchmark  time all modes on synthetic datasets and draw a chart

Heavy modules are imported *inside* the subcommand that needs them (lazy
import).  On Windows, multiprocessing uses spawn: every worker process
re-imports this file.  Keeping matplotlib, OpenCV and openpyxl out of the
top-level imports means a worker only pays for what it really uses, instead of
re-importing the plotting stack for each of the N workers.
"""

from __future__ import annotations

import argparse
import logging
import time
from pathlib import Path

import config

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(message)s"


def build_parser() -> argparse.ArgumentParser:
    """Build the argparse tree for the four subcommands."""
    parser = argparse.ArgumentParser(
        prog="gradeflow", description="Automatic grader for scanned MCQ sheets."
    )
    parser.add_argument("--verbose", action="store_true", help="debug logging")
    subparsers = parser.add_subparsers(dest="command", required=True)

    generate = subparsers.add_parser("generate", help="create a blank sheet and key")
    generate.add_argument("--questions", type=int, default=config.DEFAULT_QUESTIONS)
    generate.add_argument("--choices", type=int, default=config.DEFAULT_CHOICES)
    generate.add_argument("--out", default="data/sheet.png")
    generate.add_argument("--key", default="data/answer_key.json")
    generate.add_argument(
        "--answers", default=None,
        help="comma-separated correct answers, e.g. A,C,B,D "
             "(random when omitted)",
    )
    generate.set_defaults(func=cmd_generate)

    sim = subparsers.add_parser("simulate", help="create fake filled scans")
    sim.add_argument("--count", type=int, default=100)
    sim.add_argument("--questions", type=int, default=config.DEFAULT_QUESTIONS)
    sim.add_argument("--choices", type=int, default=config.DEFAULT_CHOICES)
    sim.add_argument("--out", default="data/scans")
    sim.add_argument("--seed", type=int, default=None)
    sim.set_defaults(func=cmd_simulate)

    grade = subparsers.add_parser("grade", help="grade a folder of scans")
    grade.add_argument("--scans", default="data/scans")
    grade.add_argument("--key", default="data/answer_key.json")
    grade.add_argument(
        "--mode", choices=("sequential", "multiprocessing", "pipeline"),
        default="pipeline",
    )
    grade.add_argument("--processes", type=int, default=config.DEFAULT_PROCESSES)
    grade.add_argument("--io-threads", type=int, default=config.DEFAULT_IO_THREADS)
    grade.add_argument("--negative", type=float, default=0.0,
                       help="penalty per wrong answer (default 0)")
    grade.add_argument("--out", default="data/results.xlsx")
    grade.add_argument(
        "--annotate-dir", default=None,
        help="also write one annotated PNG per sheet (pipeline mode only)",
    )
    grade.set_defaults(func=cmd_grade)

    bench = subparsers.add_parser("benchmark", help="time every mode")
    bench.add_argument("--sizes", type=int, nargs="+", default=[50, 200, 500])
    bench.add_argument("--repeats", type=int, default=3)
    bench.set_defaults(func=cmd_benchmark)
    return parser


def cmd_generate(args) -> None:
    """Write a blank sheet and its answer key."""
    import sheet  # lazy: OpenCV, only needed here

    if args.answers:
        letters = [item.strip().upper() for item in args.answers.split(",")
                   if item.strip()]
        if len(letters) != args.questions:
            raise SystemExit(
                f"--answers needs {args.questions} letters, got {len(letters)}"
            )
        key = {"n_questions": args.questions, "n_choices": args.choices,
               "answers": letters}
    else:
        key = sheet.random_answer_key(args.questions, args.choices)

    key_path = sheet.save_answer_key(key, args.key)
    sheet_path = sheet.generate_sheet(args.questions, args.choices, args.out)
    logging.info("blank sheet %s, key %s", sheet_path, key_path)
    print(f"Blank sheet : {sheet_path}")
    print(f"Answer key  : {key_path}")
    print(f"Questions   : {args.questions} ({args.choices} choices each)")


def cmd_simulate(args) -> None:
    """Write fake scans, an answer key and the ground truth."""
    import simulate  # lazy: OpenCV, only needed here

    key_path, truth_path = simulate.simulate_sheets(
        args.count, args.questions, args.choices, args.out, seed=args.seed
    )
    logging.info("simulated %d sheets in %s", args.count, args.out)
    print(f"Created {args.count} synthetic sheets in {Path(args.out).resolve()}")
    print(f"Answer key  : {key_path}")
    print(f"Ground truth: {truth_path}")


def cmd_grade(args) -> None:
    """Run one execution mode, export the workbook and print a summary."""
    import export  # lazy: openpyxl, only the workbook export needs it
    import pipeline  # lazy: OpenCV + the worker machinery
    import sheet  # lazy: OpenCV, to read the answer key

    key = sheet.load_answer_key(args.key)
    scans = Path(args.scans)
    out_xlsx = Path(args.out)

    start = time.perf_counter()
    if args.mode == "sequential":
        results = pipeline.run_sequential(scans, key)
        export.export_results(results, key, out_xlsx)
    elif args.mode == "multiprocessing":
        results = pipeline.run_multiprocessing(scans, key, args.processes)
        export.export_results(results, key, out_xlsx)
    else:
        results = pipeline.run_pipeline(
            scans, key, args.processes, args.io_threads, out_xlsx,
            annotate_dir=args.annotate_dir,
        )
    elapsed = time.perf_counter() - start

    graded = [result for result in results if result.status == "ok"]
    average = (
        sum(result.percentage for result in graded) / len(graded) if graded else 0.0
    )

    print(f"\nMode          : {args.mode}")
    print(f"Sheets        : {len(results)}")
    if elapsed > 0:
        print(f"Time          : {elapsed:.2f} s "
              f"({len(results) / elapsed:.1f} sheets/s)")
    print(f"Average score : {average:.2f} %")
    print(f"Errors        : {len(results) - len(graded)}")

    truth_path = scans / "ground_truth.json"
    if truth_path.exists():
        import simulate  # lazy, and only when a ground truth is present

        accuracy = simulate.measure_accuracy(
            results, simulate.load_ground_truth(truth_path)
        )
        print(f"Detection accuracy: {accuracy:.2f} %")

    print(f"Excel         : {out_xlsx.resolve()}")
    if args.mode == "pipeline" and args.annotate_dir:
        marked = Path(args.annotate_dir)
        print(f"Annotated     : {marked.resolve()} "
              f"({len(list(marked.glob('*_marked.png')))} PNG)")


def cmd_benchmark(args) -> None:
    """Benchmark every mode and report where the outputs were written."""
    import benchmark  # lazy: matplotlib is the heaviest import of the project

    csv_path, chart_path = benchmark.run_benchmark(args.sizes, repeats=args.repeats)
    print(f"\nCSV   : {csv_path.resolve()}")
    print(f"Chart : {chart_path.resolve()}")


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and dispatch to the selected subcommand."""
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format=LOG_FORMAT,
    )
    args.func(args)
    return 0


if __name__ == "__main__":
    # Required: multiprocessing on Windows uses spawn, which re-imports this
    # file in every child process.  Without this guard each child would try to
    # run the CLI again.
    raise SystemExit(main())
