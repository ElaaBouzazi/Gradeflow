
from __future__ import annotations

import cv2
import numpy as np

import config
from sheet import bubble_center


class SheetReadError(Exception):
    """Raised when a sheet cannot be read; callers turn it into an error result."""


def _binarize(gray: np.ndarray) -> np.ndarray:
    """Blur, then Otsu-threshold with inversion (ink becomes 255)."""
    blurred = cv2.GaussianBlur(gray, config.BLUR_KERNEL, 0)
    _, binary = cv2.threshold(
        blurred, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU
    )
    return binary


def _find_markers(binary: np.ndarray) -> list[tuple[float, float]]:
    """Find one solid square marker per image quadrant
    """
    height, width = binary.shape[:2]
    page_area = float(height * width)
    contours, _ = cv2.findContours(
        binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )

    best: dict[str, tuple[float, tuple[float, float]]] = {}
    for contour in contours:
        area = cv2.contourArea(contour)
        if not (page_area * config.MARKER_MIN_AREA_RATIO
                <= area <= page_area * config.MARKER_MAX_AREA_RATIO):
            continue

        _, _, box_w, box_h = cv2.boundingRect(contour)
        if box_h == 0:
            continue
        if abs(box_w / box_h - 1.0) > config.MARKER_ASPECT_TOLERANCE:
            continue
        perimeter = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.04 * perimeter, True)
        if len(approx) != 4:  # a square has four corners, a circle does not
            continue
        if area / (box_w * box_h) < config.MARKER_MIN_SOLIDITY:
            continue  # hollow shapes are not markers

        moments = cv2.moments(contour)
        if moments["m00"] == 0:
            continue
        cx = moments["m10"] / moments["m00"]
        cy = moments["m01"] / moments["m00"]

        quadrant = ("T" if cy < height / 2 else "B") + (
            "L" if cx < width / 2 else "R"
        )
        if quadrant not in best or area > best[quadrant][0]:
            best[quadrant] = (area, (cx, cy))

    order = ("TL", "TR", "BR", "BL")
    missing = [name for name in order if name not in best]
    if missing:
        raise SheetReadError(
            "corner markers not found (missing: " + ", ".join(missing) + ")"
        )
    return [best[name][1] for name in order]


def _warp_page(image: np.ndarray, markers: list[tuple[float, float]]) -> np.ndarray:
    """Map the detected marker centres onto the canonical marker positions."""
    inset = config.MARKER_CENTER
    right = config.WARP_WIDTH - inset
    bottom = config.WARP_HEIGHT - inset
    destination = np.float32(
        [[inset, inset], [right, inset], [right, bottom], [inset, bottom]]
    )
    matrix = cv2.getPerspectiveTransform(np.float32(markers), destination)
    return cv2.warpPerspective(
        image, matrix, (config.WARP_WIDTH, config.WARP_HEIGHT),
        flags=cv2.INTER_LINEAR,
    )


def _fill_ratio(binary: np.ndarray, center: tuple[int, int]) -> float:
    """Fraction of dark pixels in the small square centred on a bubble."""
    x, y = center
    r = config.BUBBLE_SAMPLE_RADIUS
    patch = binary[max(0, y - r):y + r, max(0, x - r):x + r]
    if patch.size == 0:
        return 0.0
    return float(np.count_nonzero(patch)) / float(patch.size)


def rectify_page(image: np.ndarray) -> np.ndarray:
    """Warp a photographed page onto the canonical sheet, and return it in grey.

   
    """
    if image is None or getattr(image, "size", 0) == 0:
        raise SheetReadError("empty or unreadable image")
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
  
    markers = _find_markers(_binarize(gray))
   
    return _warp_page(gray, markers)


def read_sheet(image: np.ndarray, n_questions: int, n_choices: int) -> list:
    """Detect the answers of one sheet image.

 
    """
    warped_gray = rectify_page(image)
    warped_binary = _binarize(warped_gray)

    answers: list = []
    for q in range(n_questions):
        marked = []
        for c in range(n_choices):
            ratio = _fill_ratio(warped_binary, bubble_center(q, c))
            if ratio >= config.FILL_THRESHOLD:
                marked.append(config.CHOICE_LETTERS[c])

        if not marked:
            answers.append(None)  # blank
        elif len(marked) == 1:
            answers.append(marked[0])
        else:
            answers.append("MULTIPLE")  # ambiguous mark, scored as zero
    return answers
