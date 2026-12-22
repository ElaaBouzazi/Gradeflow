# GradeFlow — what to type in front of the professor

Everything below is run **from the project folder**
`C:\Users\Houssine\Desktop\GradeFlow`, in the VS Code terminal.
Total time: about 7 minutes.

---

## 0. Before he sits down (one time, 2 minutes)

1. **VS Code → File → Open Folder → `C:\Users\Houssine\Desktop\GradeFlow`.**
   Open this folder itself, not its parent, so `.vscode/` and `.venv/` are used.
2. Look at the **bottom-right of the status bar**: it must say
   **Python 3.13.13 ('.venv')**. If it shows something else, click it →
   *Select Interpreter* → `.venv\Scripts\python.exe`.
3. **Ctrl + `** (backtick) opens the terminal. Wait until the prompt starts
   with `(.venv)`.
4. Check it once:

   ```
   python --version
   ```

   It must print `Python 3.13.13`.
5. Make the terminal readable: **Ctrl + Shift + +** a few times.

> If `python` opens the Microsoft Store or says "not recognized", write
> `.venv\Scripts\python.exe` wherever this file says `python`, for example
> `.venv\Scripts\python.exe main.py grade ...` — same thing, full path.

---

## 1. The demo, step by step

### Step 1 — the tests (≈15 s)

```
python -m pytest -q
```

You should see `6 passed`. One sentence:

> "Six tests: the bubble geometry, one perfect sheet read at 100 %, the scoring
> rules, the three modes giving identical results on 20 sheets, a corrupt image
> becoming an error row instead of a crash, and a page without markers raising
> a clear exception."

### Step 2 — what the input looks like (≈30 s, no command)

In the Explorer on the left, open:

- `data/sheet.png` — the blank printable sheet (20 questions × 4 choices plus
  4 corner markers)
- `data/scans/student_001.png` — one filled scan, rotated and noisy
- `data/scans` — the folder holds **100** scans

> "The scans come from `simulate.py` with a degradation model: rotation ±3°,
> perspective shift, noise, blur, 5 % blank answers and 3 % double-marked. The
> truth goes to `ground_truth.json`, so accuracy is measured, not guessed."

### Step 3 — grade the same 100 sheets in the three modes (≈30 s)

Run them one by one and point at the `Time :` and `Detection accuracy:` lines
after each one:

```
python main.py grade --scans data/scans --key data/scans/answer_key.json --mode sequential
python main.py grade --scans data/scans --key data/scans/answer_key.json --mode multiprocessing
python main.py grade --scans data/scans --key data/scans/answer_key.json --mode pipeline
```

Expected shape (numbers move a little per machine and per run):

| mode | time | sheets/s |
|---|---:|---:|
| sequential | ~8–10 s | ~12 |
| multiprocessing (4 processes) | ~6.5 s | ~15 |
| pipeline (4 processes + 4 I/O threads) | ~6.5 s | ~15 |

> "Same 100 sheets, same key: 100 % detection accuracy and 0 errors every time.
> Only the wall-clock time changes."

So expect roughly **1.2×–1.4×** here. **He will ask "why so little?"** — answer with Step 5:

> "Windows `spawn` re-imports NumPy and OpenCV in every worker, and that fixed
> cost is paid on every run, so on 100 small sheets it takes a big share of the
> total. In the benchmark, at 500 sheets, the pipeline is 2.55× faster."

### Step 4 — the Excel report (≈30 s)

```
explorer.exe data\results.xlsx
```

(opens in Excel or LibreOffice; if neither is installed, skip this and show the
same table in the browser in Step 6). Point at the three sheets:

- **Results** — student id, score, max score, percentage, status
- **Details** — one row per student, `OK` / `WRONG` / `BLANK` / `MULTIPLE` per question
- **Stats** — sheets graded, errors, average / min / max %, success rate per question

Note: each of the three commands above writes `data/results.xlsx`, so the file
you open is always the report of the **last** mode you ran.

### Step 5 — the benchmark at scale (≈30 s, no command)

Open `data/benchmark/benchmark_chart.png`, and
`data/benchmark/benchmark_results.csv` if he wants the raw numbers.

> "50 / 200 / 500 sheets, 3 repeats each, Excel export excluded so we compare
> grading only. At 500 sheets it goes from 42.89 s sequential to 16.81 s with
> the pipeline — 2.55× — and `results identical: True` for every size."

### Step 6 — the browser demo (≈2 min, optional but it looks good)

```
python web/app.py
```

Then **Ctrl + click** `http://127.0.0.1:5000` in the terminal output (or type it
in the browser). Leave **100** sheets and press **Run 3 modes**; after ~25 s you
get the bar chart with the `×` speed-up, the full 100-student table and a
**Download Excel** button. **Ctrl + C** in the terminal stops the server.

> "The page does not import the pipeline — it runs `python main.py grade` as a
> subprocess, so what you see are the real CLI measurements."

In VS Code you can also press **F5** and choose **"GradeFlow: web demo (Flask)"**.

---

## 2. Answers to the questions he will actually ask

| Question | Answer |
|---|---|
| Why `multiprocessing` and not threads for the OMR? | Thresholding, contours and warping are Python/NumPy and hold the GIL, so threads would take turns. Each process has its own GIL and core. |
| So why any threads? | Reading PNG bytes from disk is I/O; the GIL is released while a thread waits, so the reader threads keep several files in flight and overlap that with the CPU workers. |
| Why no `asyncio`? | The project requires processes + threads only. |
| Why is the queue bounded to 50? | Backpressure. An unbounded queue lets a fast reader load every scan into RAM; a full queue blocks the readers, so memory stays flat whatever the folder size. |
| Why one writer thread? | A workbook is one mutable object. A single owner means no locks and a deterministic file. |
| Why `chunksize=1` in the pipeline? | A worker picks up the next sheet the moment it is free; bigger chunks leave workers idle at the end. |
| Why `if __name__ == "__main__"` in `main.py`? | Windows starts processes with `spawn`: without it, every worker would re-run the whole program. |
| Is the 100 % accuracy real? | On the 100 synthetic sheets, yes, measured against `ground_truth.json`. It is not a claim about real phone photos — that is listed in Limitations. |
| What if one scan is corrupt? | `process_one_sheet` catches every exception and returns an error row (`status = error: ...`); the run continues and Stats counts it. |
| How do you know the three modes agree? | Test 4 compares their results on 20 sheets, and the benchmark records `results identical: True` at 50 / 200 / 500. |
| Where does the student id come from? | The file name (`student_042.png` → `student_042`). OCR of handwritten ids is future work. |

---

## 3. If something breaks during the demo

| Symptom | Fix |
|---|---|
| `python` not recognised | use `.venv\Scripts\python.exe main.py grade ...` |
| `ModuleNotFoundError: flask` | `pip install -r web\requirements.txt` |
| `ModuleNotFoundError: cv2` / `openpyxl` | `pip install -r requirements.txt` |
| Port 5000 "address already in use" | an older demo server is still open: go to that terminal window, Ctrl + C, start again |
| `no scans found` | `python main.py simulate --count 100 --seed 2026 --out data/scans` |
| Excel will not open | show the same table in the browser (Step 6) |
| Everything is on fire | `python -m pytest -q` — `6 passed` means the graded code is fine |

---

## 4. Copy-paste card

Everything, in order, nothing else:

```
python -m pytest -q
python main.py grade --scans data/scans --key data/scans/answer_key.json --mode sequential
python main.py grade --scans data/scans --key data/scans/answer_key.json --mode multiprocessing
python main.py grade --scans data/scans --key data/scans/answer_key.json --mode pipeline
python web/app.py
```
