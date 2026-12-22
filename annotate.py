"""Annotated output: draw the correction on the sheet itself (I/O-bound work).

For each graded sheet we read the PNG again, draw a few circles and write a PNG
back to disk.  `read_bytes` and `cv2.imwrite` wait for the storage device, and
the OpenCV calls in between (`imdecode`, `rectify_page`) are C++ code: both
release the GIL, so a small pool of threads overlaps this work with the grading
still going on in the process pool (see `pipeline.run_pipeline`).

The drawing must happen on the *rectified* page: `sheet.bubble_center` returns
canonical coordinates, so circles drawn on the original, rotated photo would
land in the wrong place.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

import config
import omr
from sheet import bubble_center

GREEN = (0, 170, 0)  # BGR: the bubble that should have been filled
RED = (0, 0, 220)  # BGR: the bubble the student filled instead, when wrong
RADIUS = config.BUBBLE_RADIUS + 7  # ring outside the printed bubble
THICKNESS = 3


def annotate_sheet(
    image: np.ndarray,
    detected: list,
    answer_key: dict,
    out_path: str | Path,
) -> Path:
    """Draw the correction on a page and save it as PNG.

    Green circle: the correct bubble for every question.
    Red circle: the bubble the student actually filled, only when it is wrong.
    `image` must be the rectified page (grey or BGR) so the canonical bubble
    coordinates line up.  Returns the written path.
    """
    canvas = (
        cv2.cvtColor(image, cv2.COLOR_GRAY2BGR) if image.ndim == 2 else image.copy()
    )

    for question, correct in enumerate(answer_key["answers"]):
        answer = detected[question] if question < len(detected) else None

        correct_index = config.CHOICE_LETTERS.index(correct)
        cv2.circle(canvas, bubble_center(question, correct_index),
                   RADIUS, GREEN, THICKNESS, cv2.LINE_AA)

        # "MULTIPLE" and blanks have no single bubble to point at, so only a
        # real, different letter earns a red circle.
        if isinstance(answer, str) and answer != correct and answer in config.CHOICE_LETTERS:
            cv2.circle(canvas, bubble_center(question, config.CHOICE_LETTERS.index(answer)),
                       RADIUS, RED, THICKNESS, cv2.LINE_AA)

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(target), canvas):
        raise OSError(f"could not write annotated sheet to {target}")
    return target


def annotate_file(
    source: str | Path,
    detected: list,
    answer_key: dict,
    out_path: str | Path,
) -> Path:
    """Read one scan, rectify it, draw the correction and write the PNG.

    This is the function handed to the writer thread pool.  It does file I/O
    (read the bytes, write the PNG) *plus* OpenCV calls (`imdecode`,
    `rectify_page`, `imwrite`).  That is fine for threads: OpenCV releases the
    GIL while it runs, so these calls overlap with the CPU work still going on
    in the worker processes.  Threads would not help a pure-Python CPU loop,
    but there is none here.

    Why re-decode the image in this thread instead of handing over the decoded
    array from the worker process?  A decoded page is ~6.5 MB of pixels; putting
    that on the 8-byte pipe would mean pickling and shipping it for every sheet,
    which costs more than decoding the ~100 KB PNG again locally.  So the
    worker only sends back the small grade result, and the image is rebuilt here.
    """
    buffer = np.frombuffer(Path(source).read_bytes(), dtype=np.uint8)
    image = cv2.imdecode(buffer, cv2.IMREAD_COLOR)
    if image is None:
        raise OSError(f"cannot decode {source}")
    return annotate_sheet(omr.rectify_page(image), detected, answer_key, out_path)
