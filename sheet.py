"""Answer-sheet layout, blank sheet generation and answer-key persistence.

This module is the single source of truth for *where* bubbles are.  The
generator and the reader both call `bubble_center`, so a layout change only
has to be made in `config.py` and both sides follow automatically.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

import config


def marker_centers() -> list[tuple[int, int]]:
    """Return the four corner-marker centres in TL, TR, BR, BL order."""
    inset = config.MARKER_CENTER
    right = config.PAGE_WIDTH - inset
    bottom = config.PAGE_HEIGHT - inset
    return [(inset, inset), (right, inset), (right, bottom), (inset, bottom)]


def bubble_center(question: int, choice: int) -> tuple[int, int]:
    """Return the (x, y) pixel centre of one bubble.

    `question` and `choice` are zero-based indices.  Both the sheet generator
    and the OMR reader use this function, which guarantees they agree.
    """
    x = config.GRID_ORIGIN_X + choice * config.COL_SPACING
    y = config.GRID_ORIGIN_Y + question * config.ROW_SPACING
    return x, y


def generate_sheet_image(n_questions: int, n_choices: int) -> np.ndarray:
    """Draw a blank answer sheet and return it as a BGR image."""
    if not 1 <= n_questions <= config.MAX_QUESTIONS:
        raise ValueError(f"n_questions must be 1..{config.MAX_QUESTIONS}")
    if not 1 <= n_choices <= config.MAX_CHOICES:
        raise ValueError(f"n_choices must be 1..{config.MAX_CHOICES}")

    page = np.full(
        (config.PAGE_HEIGHT, config.PAGE_WIDTH, 3), 255, dtype=np.uint8
    )

    # Solid corner markers: the only black squares big enough to be found as
    # robust landmarks after rotation or perspective distortion.
    half = config.MARKER_SIZE // 2
    for cx, cy in marker_centers():
        cv2.rectangle(
            page, (cx - half, cy - half), (cx + half, cy + half), (0, 0, 0), -1
        )

    # Title and identification header.
    cv2.putText(page, "GRADEFLOW - ANSWER SHEET", (250, 140),
                cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 2, cv2.LINE_AA)
    cv2.putText(page, "Parallel and Distributed Systems", (250, 180),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (90, 90, 90), 1, cv2.LINE_AA)
    cv2.putText(page, "Name:", (140, 260), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                (0, 0, 0), 1, cv2.LINE_AA)
    cv2.line(page, (230, 262), (700, 262), (0, 0, 0), 1)
    cv2.putText(page, "ID:", (760, 260), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                (0, 0, 0), 1, cv2.LINE_AA)
    cv2.line(page, (810, 262), (1080, 262), (0, 0, 0), 1)
    cv2.putText(page, "Fill exactly one bubble per question with a dark pen.",
                (140, 320), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (60, 60, 60), 1,
                cv2.LINE_AA)
    cv2.line(page, (140, 345), (1100, 345), (0, 0, 0), 2)

    # One row per question: number, then a ring and its letter per choice.
    for q in range(n_questions):
        x0, y = bubble_center(q, 0)
        cv2.putText(page, f"{q + 1:02d}", (x0 - 75, y + 7),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 1, cv2.LINE_AA)
        for c in range(n_choices):
            cx, cy = bubble_center(q, c)
            cv2.circle(page, (cx, cy), config.BUBBLE_RADIUS, (0, 0, 0), 2,
                       cv2.LINE_AA)
            cv2.putText(page, config.CHOICE_LETTERS[c],
                        (cx + config.BUBBLE_RADIUS + 8, cy + 6),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 1,
                        cv2.LINE_AA)
    return page


def generate_sheet(n_questions: int, n_choices: int, out_path: str | Path) -> Path:
    """Generate a blank sheet, save it as PNG and return the written path."""
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    image = generate_sheet_image(n_questions, n_choices)
    if not cv2.imwrite(str(path), image):
        raise OSError(f"could not write sheet to {path}")
    return path


def random_answer_key(
    n_questions: int, n_choices: int, rng: np.random.Generator | None = None
) -> dict:
    """Build a random but valid answer key (used for demos and benchmarks)."""
    rng = rng or np.random.default_rng()
    answers = [
        config.CHOICE_LETTERS[int(rng.integers(0, n_choices))]
        for _ in range(n_questions)
    ]
    return {"n_questions": n_questions, "n_choices": n_choices, "answers": answers}


def validate_answer_key(key: dict) -> dict:
    """Check a key's shape and values, and return it unchanged.

    Called on load and on save so a broken key fails here, with a clear
    message, instead of producing silently wrong grades later.
    """
    if not isinstance(key, dict):
        raise ValueError("answer key must be a JSON object")
    for field in ("n_questions", "n_choices", "answers"):
        if field not in key:
            raise ValueError(f"answer key is missing '{field}'")

    n_questions, n_choices = key["n_questions"], key["n_choices"]
    answers = key["answers"]
    if not isinstance(n_questions, int) or n_questions < 1:
        raise ValueError("n_questions must be a positive integer")
    if not isinstance(n_choices, int) or not 1 <= n_choices <= config.MAX_CHOICES:
        raise ValueError(f"n_choices must be 1..{config.MAX_CHOICES}")
    if not isinstance(answers, list) or len(answers) != n_questions:
        raise ValueError("answers must be a list with n_questions entries")

    allowed = set(config.CHOICE_LETTERS[:n_choices])
    for i, answer in enumerate(answers):
        if answer not in allowed:
            raise ValueError(
                f"answer {i + 1} is {answer!r}, expected one of {sorted(allowed)}"
            )
    return key


def save_answer_key(key: dict, path: str | Path) -> Path:
    """Validate and write an answer key as JSON. Returns the written path."""
    validate_answer_key(key)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(key, indent=2), encoding="utf-8")
    return target


def load_answer_key(path: str | Path) -> dict:
    """Read and validate an answer key from JSON."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return validate_answer_key(data)
