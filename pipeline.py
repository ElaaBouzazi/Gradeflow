

from __future__ import annotations

import logging
import multiprocessing
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import cv2
import numpy as np

import config
import grading
import omr



def _init_worker() -> None:
 
    cv2.setNumThreads(1)


def list_scan_files(scan_dir: str | Path) -> list[Path]:
    
    folder = Path(scan_dir)
    if not folder.is_dir():
        raise FileNotFoundError(f"scan directory not found: {folder}")
    return sorted(
        path for path in folder.iterdir()
        if path.is_file() and path.suffix.lower() in config.IMAGE_EXTENSIONS
    )


def process_one_sheet(task: tuple[str, bytes], answer_key: dict) -> grading.SheetResult:
    
    student_id, data = task
    try:
        buffer = np.frombuffer(data, dtype=np.uint8)
      
        image = cv2.imdecode(buffer, cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise omr.SheetReadError("image could not be decoded")

        detected = omr.read_sheet(
            image, answer_key["n_questions"], answer_key["n_choices"]
        )
        return grading.score_sheet(student_id, detected, answer_key)
    except Exception as exc:  # includes SheetReadError, cv2.error, MemoryError...
        reason = str(exc).strip() or type(exc).__name__
        return grading.error_result(student_id, reason, answer_key)


def _load_task(path: Path) -> tuple[str, bytes]:
   
    latency_ms = config.IO_LATENCY_MS
    if latency_ms > 0:
        time.sleep(latency_ms / 1000.0)
    return path.stem, path.read_bytes()


def _annotate_job(
    source: Path,
    result: grading.SheetResult,
    answer_key: dict,
    out_dir: str | Path,
    errors: list[str],
) -> None:
    
    try:
        import annotate  # lazy: no worker process ever annotates

        annotate.annotate_file(
            source, result.detected, answer_key,
            Path(out_dir) / f"{result.student_id}_marked.png",
        )
    except Exception as exc:  # a side artefact must not fail the grading run
        errors.append(f"{result.student_id}: {exc}")


def run_sequential(scan_dir: str | Path, answer_key: dict) -> list[grading.SheetResult]:
    """Mode 1: plain loop, the baseline every other mode is compared to."""
    results = []
    for path in list_scan_files(scan_dir):
        try:
            results.append(process_one_sheet(_load_task(path), answer_key))
        except OSError as exc:  # unreadable file: keep going
            results.append(grading.error_result(path.stem, str(exc), answer_key))
    return results


def run_multiprocessing(
    scan_dir: str | Path, answer_key: dict, n_processes: int
) -> list[grading.SheetResult]:
    """Mode 2: process pool over a fully materialised list of tasks."""
    tasks = []
    errors = []
    for path in list_scan_files(scan_dir):
        try:
            tasks.append(_load_task(path))
        except OSError as exc:
            errors.append(grading.error_result(path.stem, str(exc), answer_key))

    worker = partial(process_one_sheet, answer_key=answer_key)
    
    chunksize = 1

    results = list(errors)
    with multiprocessing.Pool(processes=n_processes, initializer=_init_worker) as pool:
        results.extend(pool.imap_unordered(worker, tasks, chunksize=chunksize))
    return results


def run_pipeline(
    scan_dir: str | Path,
    answer_key: dict,
    n_processes: int,
    n_io_threads: int,
    out_xlsx: str | Path | None,
    annotate_dir: str | Path | None = None,
) -> list[grading.SheetResult]:
  
    paths = list_scan_files(scan_dir)
    path_by_id = {path.stem: path for path in paths}

    
    raw_queue: queue.Queue = queue.Queue(maxsize=config.QUEUE_MAXSIZE)
    
    result_queue: queue.Queue = queue.Queue()
    writer_errors: list[BaseException] = []
    annotate_errors: list[str] = []

   
    def reader(chunk: list[Path]) -> None:
        try:
            for path in chunk:
                try:
                    raw_queue.put(_load_task(path))
                except OSError as exc:
                   
                    result_queue.put(
                        grading.error_result(path.stem, str(exc), answer_key)
                    )
        finally:
            raw_queue.put(None)  

    # --- Strategy 1: multiprocessing, CPU-bound OMR ------------------------
    n_readers = min(n_io_threads, len(paths)) if paths else 0
    chunks = [paths[i::n_readers] for i in range(n_readers)] if n_readers else []

    def task_stream():
        finished = 0
        while finished < n_readers:
            item = raw_queue.get()
            if item is None:
                finished += 1
            else:
                yield item

    # --- Strategy 2 (place 3/3): one thread owns the workbook -------------
    collected: list[grading.SheetResult] = []

    def writer() -> None:
        try:
            while True:
                item = result_queue.get()
                if item is None:  # sentinel: nothing more will arrive
                    break
                collected.append(item)
            if out_xlsx is not None:
                import export  # lazy: openpyxl only matters for a workbook

                collected.sort(key=lambda result: result.student_id)
                export.export_results(collected, answer_key, out_xlsx)
        except BaseException as exc:  
            writer_errors.append(exc)

    writer_thread = threading.Thread(target=writer, name="excel-writer")
    writer_thread.start()

    # --- Strategy 2 (place 2/3): threading, annotation writer pool ---------
    writer_pool: ThreadPoolExecutor | None = None
    if annotate_dir is not None:
        Path(annotate_dir).mkdir(parents=True, exist_ok=True)
        writer_pool = ThreadPoolExecutor(max_workers=max(1, n_io_threads))

    pool = None
    io_pool = ThreadPoolExecutor(max_workers=max(1, n_io_threads))
    try:
        for chunk in chunks:
            io_pool.submit(reader, chunk)

        pool = multiprocessing.Pool(processes=n_processes, initializer=_init_worker)
        worker = partial(process_one_sheet, answer_key=answer_key)
       
        for result in pool.imap_unordered(worker, task_stream(), chunksize=1):
            result_queue.put(result)
            if writer_pool is not None and result.status == "ok":
                source = path_by_id.get(result.student_id)
                if source is not None:
                    writer_pool.submit(
                        _annotate_job, source, result, answer_key,
                        annotate_dir, annotate_errors,
                    )
    finally:
        if pool is not None:
            pool.close()
            pool.join()
       
        while True:
            try:
                raw_queue.get_nowait()
            except queue.Empty:
                break
        io_pool.shutdown(wait=True)
        result_queue.put(None)  
        writer_thread.join()
        if writer_pool is not None:
            writer_pool.shutdown(wait=True)
            if annotate_errors:
                logging.warning(
                    "%d annotated sheet(s) not written (first: %s)",
                    len(annotate_errors), annotate_errors[0],
                )

    if writer_errors:
        raise writer_errors[0]

    collected.sort(key=lambda result: result.student_id)
    return collected
