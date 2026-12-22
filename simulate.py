"""Synthetic dataset generator and detection-accuracy helper.

Real scans are not available while developing, so this module builds fake
"students": it fills random bubbles on the blank sheet, then degrades the
image the way a phone photo or a flatbed scan would (rotation, slight
perspective, noise, blur).  Because we know exactly which bubbles we filled,
we can also write `ground_truth.json` and measure the reader's accuracy.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

import config
import sheet


def _fill_bubbles(
    blank: np.ndarray,
    n_questions: int,
    n_choices: int,
    rng: np.random.Generator,
) -> tuple[np.ndarray, list[str | None]]:
    """Fill random bubbles on a copy of the blank page.

    Returns the filled image and the truth for every question:
    a letter, None (blank) or "MULTIPLE" (two marks).
    """
    image = blank.copy()
    truth: list[str | None] = []

    for q in range(n_questions):
        roll = float(rng.random())
        if roll < 0.05:  # about 5% of answers are left blank
            truth.append(None)
            continue
        if roll < 0.08:  # about 3% are double-marked
            choices = rng.choice(n_choices, size=2, replace=False)
            truth.append("MULTIPLE")
        else:
            choices = [int(rng.integers(0, n_choices))]
            truth.append(config.CHOICE_LETTERS[choices[0]])

        for choice in choices:
            cx, cy = sheet.bubble_center(q, int(choice))
            # Dark grey, not pure black: closer to real pencil/pen marks.
            cv2.circle(image, (cx, cy), config.BUBBLE_RADIUS - 1,
                       (30, 30, 30), -1, cv2.LINE_AA)
    return image, truth


def _distort(image: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Apply rotation, scale, perspective, noise and blur to one sheet.

    A single warp combines the three geometric effects: rotating the page
    corners about the centre and shrinking them slightly keeps all four corner
    markers inside the frame, so the OMR reader still finds them.
    """
    h, w = image.shape[:2]
    angle = np.deg2rad(rng.uniform(-3.0, 3.0))
    scale = rng.uniform(0.93, 0.96)
    cx, cy = w / 2.0, h / 2.0
    cos_a, sin_a = float(np.cos(angle)), float(np.sin(angle))

    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = []
    for x, y in src:
        dx, dy = float(x) - cx, float(y) - cy
        rx = scale * (dx * cos_a - dy * sin_a)
        ry = scale * (dx * sin_a + dy * cos_a)
        dst.append([cx + rx + rng.uniform(-6, 6), cy + ry + rng.uniform(-6, 6)])
    matrix = cv2.getPerspectiveTransform(src, np.float32(dst))
    warped = cv2.warpPerspective(
        image, matrix, (w, h), flags=cv2.INTER_LINEAR,
        borderValue=(255, 255, 255),
    )

    # Scans are stored as grayscale: that is what a flatbed scanner produces,
    # and it keeps the synthetic files small enough for 500-sheet benchmarks.
    gray = cv2.cvtColor(warped, cv2.COLOR_BGR2GRAY).astype(np.float32)
    noisy = np.clip(gray + rng.normal(0.0, 2.5, (h, w)), 0, 255).astype(np.uint8)
    return cv2.GaussianBlur(noisy, (3, 3), 0.6)


def simulate_sheets(
    count: int,
    n_questions: int,
    n_choices: int,
    out_dir: str | Path,
    seed: int | None = None,
) -> tuple[Path, Path]:
    """Create `count` fake scans plus an answer key and the ground truth.

    Files are named student_001.png, student_002.png, ... (the file name is
    also the student id).  Returns (answer_key_path, ground_truth_path).
    """
    rng = np.random.default_rng(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    key = sheet.random_answer_key(n_questions, n_choices, rng)
    key_path = sheet.save_answer_key(key, out / "answer_key.json")

    blank = sheet.generate_sheet_image(n_questions, n_choices)
    ground_truth: dict[str, list[str | None]] = {}

    for index in range(1, count + 1):
        filled, truth = _fill_bubbles(blank, n_questions, n_choices, rng)
        image = _distort(filled, rng)
        name = f"student_{index:03d}.png"
        if not cv2.imwrite(str(out / name), image):
            raise OSError(f"could not write {out / name}")
        # Keyed by the student id (file name without extension) so it lines up
        # directly with SheetResult.student_id.
        ground_truth[Path(name).stem] = truth

    truth_path = out / "ground_truth.json"
    truth_path.write_text(json.dumps(ground_truth, indent=2), encoding="utf-8")
    return key_path, truth_path


def load_ground_truth(path: str | Path) -> dict[str, list[str | None]]:
    """Read ground_truth.json produced by simulate_sheets."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def measure_accuracy(
    results: list, ground_truth: dict[str, list[str | None]]
) -> float:
    """Percentage of questions detected exactly as they were marked."""
    correct = 0
    total = 0
    for result in results:
        truth = ground_truth.get(result.student_id)
        if truth is None:  # unknown sheet: do not count it
            continue
        for detected, expected in zip(result.detected, truth):
            total += 1
            correct += int(detected == expected)
    return 100.0 * correct / total if total else 0.0
