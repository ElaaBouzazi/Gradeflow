# GradeFlow — automatic grader for scanned MCQ answer sheets

A small Python project for the *Parallel and Distributed Systems* course. It
generates a printable multiple-choice answer sheet, reads a folder of filled
scans, scores every student and writes one Excel report.

The point of the project is the concurrency design: **multiprocessing for the
CPU-bound image analysis** and **threading for the I/O-bound file reading**,
combined in a producer/consumer pipeline. No `asyncio` is used anywhere.

---

## 1. Problem

A professor with 100–500 students should not grade bubble sheets by hand. The
task is embarrassingly parallel: every sheet is independent, so the work can
be spread over all CPU cores. Each sheet also has to be read from disk, which
is I/O and therefore a different kind of waiting.

---

## 2. How it works

```
            blank template + answer key (JSON)
                        |
                        v
             +----------------------+
             |  sheet.py            |  bubbles placed by bubble_center()
             |  sheet.png + key     |
             +----------------------+
                        |
   scans/ (student_001.png ... student_N.png)
                        |
                        |   THREADS: read raw bytes from disk (I/O-bound)
                        v
             +----------------------+
             | bounded Queue(50)    |  backpressure: RAM stays flat
             +----------------------+
                        |
                        |   generator yields (student_id, bytes)
                        v
             +----------------------+
             | multiprocessing.Pool |  PROCESSES: OMR (CPU-bound)
             | process_one_sheet()  |  imdecode -> read_sheet -> score_sheet
             +----------------------+
                        |
                        v
             +----------------------+
             | results Queue        |
             | single writer thread |  only this thread touches openpyxl
             +----------------------+
                        |
                        v
                  results.xlsx
              (Results / Details / Stats)
```

Per-sheet image pipeline in `omr.py`:

```
BGR image -> grayscale -> Gaussian blur -> Otsu threshold (inverted)
          -> find 4 square corner markers (one per quadrant)
          -> perspective warp to 1240x1754 canonical page
          -> fill ratio of a 20x20 px square at each bubble centre
          -> 0 marks = blank, 1 = letter, 2+ = MULTIPLE
```

`bubble_center(question, choice)` is defined once in `sheet.py` and used by
both the generator and the reader, so the two can never disagree about where
a bubble is.

---

## 3. Install

Python 3.11+ (tested on 3.13), Windows or Linux.

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate
# Linux:    source .venv/bin/activate
pip install -r requirements.txt
```

---

## 4. Quick start

```bash
# 1. blank printable sheet + answer key (random answers unless --answers given)
python main.py generate --questions 20 --choices 4 \
    --out data/sheet.png --key data/answer_key.json

# 2. 100 synthetic filled scans + their own key and ground_truth.json
python main.py simulate --count 100 --questions 20 --choices 4 \
    --out data/scans --seed 2026

# 3. grade with each of the three execution modes
python main.py grade --scans data/scans --key data/scans/answer_key.json \
    --mode sequential      --out data/results_sequential.xlsx
python main.py grade --scans data/scans --key data/scans/answer_key.json \
    --mode multiprocessing --processes 4 --out data/results_mp.xlsx
python main.py grade --scans data/scans --key data/scans/answer_key.json \
    --mode pipeline --processes 4 --io-threads 4 --out data/results_pipeline.xlsx

# 4. benchmark 50 / 200 / 500 sheets and draw the chart
python main.py benchmark --sizes 50 200 500

# 5. tests
python -m pytest -q
```

Grade a real folder:

```bash
python main.py grade --scans photos/ --key data/answer_key.json \
    --mode pipeline --processes 4 --io-threads 4 --out data/results.xlsx
```

The student id is the image file name without its extension
(`student_042.png` -> `student_042`).

### Web demo (optional)

A small Flask front-end (`web/`) drives the same CLI from a browser: choose a
number of sheets, press *Run 3 modes*, and see the measured timings, the
speed-up, the grades table and a download link for the Excel report.

```bash
pip install -r web/requirements.txt
python web/app.py        # then open http://127.0.0.1:5000
```

The 12 graded modules are unchanged: the page only runs `main.py grade` as a
subprocess, so the numbers it shows are the real CLI measurements.

---

## 5. The three execution modes (`pipeline.py`)

All three modes call the exact same top-level function:

```python
process_one_sheet(task, answer_key) -> SheetResult
```

It decodes the bytes with `cv2.imdecode`, calls `omr.read_sheet`, then
`grading.score_sheet`, and catches **every** exception into an error result so
one corrupt scan can never stop a run. Because the logic is shared, the modes
are directly comparable and their outputs are verified to be identical.

| Mode | What it does |
|---|---|
| `run_sequential` | one loop, the baseline |
| `run_multiprocessing` | read all files, then `Pool(n).imap_unordered(..., chunksize)` |
| `run_pipeline` | reader **threads** → bounded queue → **process** pool → writer thread |
| `run_pipeline(..., annotate_dir=...)` | the same flow plus a writer **thread pool** that saves `*_marked.png` per sheet |

Sentinel `None` values are used to stop the task generator (one per reader
thread) and the writer thread. Threads are joined and the pool is closed and
joined in `finally` blocks. `main.py` uses
`if __name__ == "__main__":`, required by the `spawn` start method on Windows.

### Annotated output (`--annotate-dir`, optional)

`annotate.py` draws the correction on the page itself: a **green** circle on the
bubble the answer key expects and a **red** circle on the bubble the student
filled when it is wrong, then saves `<id>_marked.png`.

```bash
python main.py grade --scans data/scans --annotate-dir data/annotated
```

It runs inside the pipeline's **writer thread pool**, not in a worker process:
the job is *re-read one PNG, draw, write one PNG*, and both the read and the
write release the GIL while the OS waits for the disk. The drawing happens on
the rectified page (`omr.rectify_page`), because `sheet.bubble_center` returns
canonical coordinates. Annotation is a side artefact: it is off by default, it
never changes a score, and a failed annotation is logged instead of aborting
the run. The Excel workbook still has exactly one owner: the `excel-writer`
thread.

It is **not free**: the same 50 sheets, 4 processes + 4 reader threads, took
4.32 s without annotation and 7.79 s with it (+69 ms per sheet), because every
scan is decoded and rectified a second time in the writer pool. The overlap
hides part of that cost, not all of it — measured, not assumed.

### Simulated slow storage

`config.IO_LATENCY_MS` (default `0`) makes `pipeline._load_task` sleep before
every read. `benchmark.py` raises it to 30 ms to model a network drive or a USB
stick. **This is simulated with `time.sleep`, not measured hardware** — the
only thing it claims is "what if each file took 30 ms longer to arrive".

---

## 6. Where threads help, and where they do not (measured)

The design rule is *processes for the CPU work, threads for the waiting*. The
measurements below show that this rule is right, but also that the textbook
justification for it ("threads cannot use several cores because of the GIL")
is too strong for this workload, so it is not the argument used here.

**Threads are used for I/O, and only for I/O.**

* `read_bytes()` in the reader threads and `cv2.imwrite()` in the writer
  threads spend their time waiting for the storage device, and CPython releases
  the GIL during that wait, so several threads really are in flight at once.
* On fast local storage the wait is ~1 ms per 0.7 MB PNG, so the readers are
  **not** what makes the pipeline fast. What they buy is *backpressure*: the
  bounded queue keeps RAM flat whatever the folder size, and the readers keep
  the workers fed without materialising every scan first.
* On a **slow** device the same threads are worth much more, because the wait
  dominates the work. That is exactly what scenario 2 in section 7 measures:
  the same code, 30 ms of simulated latency per file, 1 vs 4 vs 8 readers.

**Threads are not used for the image analysis.** Thresholding, contour search
and warping are the CPU-bound part and they run in the process pool. The honest
reason is *not* "threads would not scale": OpenCV releases the GIL around most
of its own operations, and a side experiment on 150 sheets (same code, thread
pool instead of process pool) gave 4 threads 4.37 s vs 4 processes 5.26 s, i.e.
threads were **faster**, because ~90 % of a sheet's time is inside OpenCV C code
and only ~10 % is Python bytecode. The reasons to keep processes are different
and still valid:

1. **Isolation**: a `cv2` crash or an out-of-memory in one sheet kills one
   worker, not the grading run; the pool respawns it.
2. **No shared mutable state**: no lock around the answer key or the results.
3. **A real GIL boundary for pure-Python stages**: any future scoring rule or
   pre-processing written in Python gets true parallelism for free.
4. **No pickling of images back to the parent**: workers return one small
   `SheetResult`, and the annotator re-reads the PNG in a thread instead.

So the defensible claim is: *threads for the waits, processes for the compute
and for fault isolation* — and, measured, the waits are what the reader and
writer pools actually shorten.

**Why one writer thread for the workbook?** A workbook is a single mutable
object. Letting workers write it would need locks and would produce
non-deterministic files. Instead one thread owns it and writes it once, after
the last result.

**Why is the queue bounded (`maxsize=50`)?** Without a limit a fast reader
would load every scan into RAM (`run_multiprocessing` does exactly that, which
is why it needs ~350 MB at 500 sheets while the pipeline stays flat). With the
limit, a full queue blocks the readers: the pipeline self-regulates.

**Why `chunksize=1` in the pipeline?** A worker should pick up the next sheet
as soon as it is free; large chunks would leave other workers idle at the end.

---

## 7. Real benchmark

Measured on this machine with `python main.py benchmark --sizes 50 200 500`:

* Windows laptop, **8 logical CPUs (4 physical cores)**, Python 3.13.13,
  OpenCV 5.1.0, NumPy 2.5.5.
* 20 questions / 4 choices, 1240x1754 grayscale PNG scans (~0.7 MB each).
* Section 7.1: wall-clock mean of **3 repeats**, real disk, Excel export
  excluded from every mode so the table compares grading only.
* Section 7.2: **1 repeat**, `config.IO_LATENCY_MS = 30` (a simulated delay).
* `results identical: True` in every size and in every scenario, annotation
  included (checked by `benchmark._signature`).

### 7.1 Real disk (latency 0)

| sheets | mode | mean time | sheets/s | speedup |
|---:|---|---:|---:|---:|
| 50 | sequential | 4.23 s | 11.8 | 1.00x |
| 50 | multiprocessing 2p | 5.60 s | 8.9 | 0.75x |
| 50 | multiprocessing 4p | 4.71 s | 10.6 | 0.90x |
| 50 | multiprocessing 8p | 5.11 s | 9.8 | 0.83x |
| 50 | pipeline 8p + 4 threads | 4.63 s | 10.8 | 0.91x |
| 200 | sequential | 17.46 s | 11.4 | 1.00x |
| 200 | multiprocessing 2p | 10.71 s | 18.7 | 1.63x |
| 200 | multiprocessing 4p | 8.32 s | 24.0 | 2.10x |
| 200 | multiprocessing 8p | 8.93 s | 22.4 | 1.96x |
| 200 | pipeline 8p + 4 threads | 9.65 s | 20.7 | 1.81x |
| 500 | sequential | 46.93 s | 10.7 | 1.00x |
| 500 | multiprocessing 2p | 31.34 s | 16.0 | 1.50x |
| 500 | multiprocessing 4p | 17.94 s | 27.9 | 2.62x |
| 500 | multiprocessing 8p | 14.55 s | 34.4 | 3.23x |
| 500 | pipeline 8p + 4 threads | **13.47 s** | **37.1** | **3.48x** |

### 7.2 SIMULATED slow storage (30 ms per file, 4 processes)

**The 30 ms is a `time.sleep`, not a measurement.** Only the ordering and the
speedups inside this table are meaningful; they say "if each file arrived 30 ms
later, here is what the four designs would do".

| sheets | mode | mean time | sheets/s | speedup |
|---:|---|---:|---:|---:|
| 50 | sequential | 8.15 s | 6.1 | 1.00x |
| 50 | multiprocessing 4p | 6.13 s | 8.2 | 1.33x |
| 50 | pipeline + 1 reader | 4.54 s | 11.0 | 1.80x |
| 50 | pipeline + 4 readers | **4.41 s** | **11.3** | **1.85x** |
| 50 | pipeline + 8 readers | 4.52 s | 11.1 | 1.80x |
| 200 | sequential | 32.34 s | 6.2 | 1.00x |
| 200 | multiprocessing 4p | 15.76 s | 12.7 | 2.05x |
| 200 | pipeline + 1 reader | **8.11 s** | **24.7** | **3.99x** |
| 200 | pipeline + 4 readers | 8.84 s | 22.6 | 3.66x |
| 200 | pipeline + 8 readers | 9.21 s | 21.7 | 3.51x |
| 500 | sequential | 81.05 s | 6.2 | 1.00x |
| 500 | multiprocessing 4p | 33.34 s | 15.0 | 2.43x |
| 500 | pipeline + 1 reader | 18.11 s | 27.6 | 4.48x |
| 500 | pipeline + 4 readers | **17.24 s** | **29.0** | **4.70x** |
| 500 | pipeline + 8 readers | 18.78 s | 26.6 | 4.32x |

Honest reading of these results:

* **On a real disk, concurrency loses below ~100 sheets.** At 50 sheets the
  Windows `spawn` start-up (each worker re-imports NumPy and OpenCV, ~0.5-1 s)
  is comparable to the whole job, so every concurrent mode is *slower* than
  the plain loop (0.75x-0.91x).
* **From 200 sheets it pays, and the order is stable:** processes beat one loop
  (2.62x at 4p, 3.23x at 8p, 500 sheets), and the pipeline is fastest (3.48x),
  but only ~8% ahead of the plain pool: decoding a 0.7 MB PNG is cheap, so
  threading the reads cannot win much when the CPU is what costs.
* **Under simulated slow storage the picture flips.** *One* reader thread is
  already 4.48x at 500 sheets, because overlapping the 15 s of waiting with
  the ~12 s of CPU work is the whole win. Going to 4 readers adds only ~5%
  (18.11 -> 17.24 s), and **8 readers are worse than 4** (18.78 s): past the
  point where the reader is no longer the bottleneck, extra threads only add
  queue contention, and 8 workers x 8 OpenCV threads already oversubscribe
  4 physical cores. This is the concrete limit of "threads for I/O".
* **`run_multiprocessing` is the clear loser under latency** (33.34 s vs
  18.11 s): it reads every file *before* the pool starts, so all 15 s of
  simulated waiting sits on the critical path and nothing overlaps it. That is
  the argument for the pipeline's reader threads, measured on the same data.
* **Where threads do *not* help:** shortening CPU work. They never will in
  CPython, and on this workload even that claim is weak (OpenCV releases the
  GIL). They help exactly where the program waits.

**Noise / how much to trust one number.** `time.sleep(0.03)` measured 30.47 ms,
so the injection is accurate to ~1%, but the machine is not: the same
100-sheet sequential job measured 11.58 s and then 8.70 s back to back (page
cache), and the 500-sheet sequential figure moved 42.89 s -> 46.93 s between
runs. Compare the speedups *inside* one table; do not compare absolute seconds
across tables.

Files produced: `data/benchmark/benchmark_results.csv` (`latency_ms` column: 0 =
real disk, 30 = SIMULATED) and `data/benchmark/benchmark_chart.png` (three
panels: real-disk time, real-disk speedup, SIMULATED slow storage).

---

## 8. Detection accuracy

On 100 synthetic sheets (rotation ±3°, perspective shift, noise, blur, 5%
blank and 3% double-marked answers) the reader scores **100.00%** of the 2000
questions correctly, with zero error results. The fill ratios are cleanly
separated (empty bubbles ≈ 0.03–0.1, filled ≈ 0.9–1.0, threshold 0.45), which
is why accuracy is well above the 98% target. This is measured against the
`ground_truth.json` written by the simulator, not against real exams.

`measure_accuracy` compares each detected question with the truth: blank is
`None`, a double mark is `"MULTIPLE"`.

---

## 9. Excel report (`export.py`)

* **Results** — student id, score, max score, percentage, status (`ok` or
  `error: <reason>`).
* **Details** — one row per student, one column per question: `OK`, `WRONG`,
  `BLANK`, `MULTIPLE` or `ERROR`.
* **Stats** — sheets graded, errors, average/min/max percentage, and the
  success rate of every question.

Header rows are bold, the header is frozen, columns are auto-sized.

---

## 10. Tests

```bash
python -m pytest -q     # 8 passed
```

1. `bubble_center` returns distinct, in-page positions that follow the grid.
2. A clean simulated sheet is read with 100% accuracy.
3. `score_sheet` handles correct, wrong, blank, MULTIPLE and negative marking.
4. Sequential, multiprocessing, pipeline, and pipeline-with-annotation return
   identical results on 20 simulated sheets (and the pipeline writes a workbook
   plus 20 annotated PNGs).
5. Corrupt/empty images become error results instead of crashing.
6. A page without markers raises `SheetReadError`.
7. The annotator draws green on the key's bubble and red on a wrong answer.
8. `config.IO_LATENCY_MS` delays reads without changing a single score.

---

## 11. Limitations

* Only the synthetic degradation model is tested; real phone photos with
  shadows, fingers or curled paper may need threshold tuning.
* The format requires the four printed corner markers. A sheet printed from a
  different template (or heavily cropped) will be rejected with an error.
* The grid is fixed: at most 24 questions and 6 choices per sheet.
* The student id comes from the file name; handwritten ids are not OCR'd.
* `MULTIPLE` is scored as wrong (no partial credit), and negative marking is
  optional and off by default.
* The Excel workbook is built in memory, which is fine for a few thousand
  rows but not for a whole university.
* The synthetic scans are grayscale PNGs, so PNG decoding is a larger share
  of the time than it would be for JPEG photos.

---

## 12. Future work

* Calibrate the fill threshold per sheet, and add a calibration page.
* OCR the handwritten student id (or add it as a bubble grid).
* Multi-column grids for 50–100 question exams.
* Test on a real scanned dataset and plot an accuracy/threshold curve.
* Stream results into the workbook periodically for very large cohorts.
* Optional `Pool(initializer=...)` to cap OpenCV's internal threads per worker.
