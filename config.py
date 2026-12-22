"""Central configuration for GradeFlow.

Every geometric constant lives here so the sheet generator and the OMR reader
use exactly the same numbers.  Keeping them in one module is what makes it
impossible for the two sides to silently drift apart.

This file contains constants only.  No logic, no imports of heavy libraries.
"""

# --- Page geometry ---------------------------------------------------------
DPI = 150
PAGE_WIDTH = 1240
PAGE_HEIGHT = 1754  # A4 portrait at 150 DPI (210 x 297 mm)

# Corner markers: solid black squares used to locate and rectify the sheet.
# Their centres are what the reader maps onto the canonical page.
MARKER_SIZE = 56
MARKER_MARGIN = 40
MARKER_CENTER = MARKER_MARGIN + MARKER_SIZE // 2  # 68 px from each edge

# --- Bubble grid -----------------------------------------------------------
BUBBLE_RADIUS = 15
# We only measure a small square around the centre, so a printed letter next
# to the bubble can never be mistaken for a filled answer.
BUBBLE_SAMPLE_RADIUS = 10

GRID_ORIGIN_X = 200  # centre of the first bubble (question 1, choice A)
GRID_ORIGIN_Y = 380  # centre of the first row
ROW_SPACING = 54
COL_SPACING = 112

# The grid is fixed, so the page can host at most this many rows/columns.
MAX_QUESTIONS = 24
MAX_CHOICES = 6
CHOICE_LETTERS = "ABCDEF"

# --- Reading / decision ----------------------------------------------------
FILL_THRESHOLD = 0.45  # a bubble is "filled" above 45% dark pixels
BLUR_KERNEL = (5, 5)

# Marker filtering, expressed as a fraction of the page area so it works for
# scanned copies at any resolution.
MARKER_MIN_AREA_RATIO = 0.0002
MARKER_MAX_AREA_RATIO = 0.02
MARKER_ASPECT_TOLERANCE = 0.30  # |width/height - 1| must stay below this
MARKER_MIN_SOLIDITY = 0.85  # markers are solid squares, not rings

# Canonical size of the rectified page (same as the generated sheet).
WARP_WIDTH = PAGE_WIDTH
WARP_HEIGHT = PAGE_HEIGHT


# --- Concurrency -----------------------------------------------------------
DEFAULT_QUESTIONS = 20
DEFAULT_CHOICES = 4
DEFAULT_PROCESSES = 4
DEFAULT_IO_THREADS = 4
# Bounded queue: readers block when it is full, so RAM stays flat even for
# thousands of scans.  This is the backpressure mechanism.
QUEUE_MAXSIZE = 50

# --- Simulated storage latency ---------------------------------------------
# 0 = real disk (default).  `benchmark` raises this to 30 ms to model a network
# drive or a USB stick without needing one: `pipeline._load_task` sleeps this
# long before every read.  This is SIMULATED, not a measurement of hardware.
IO_LATENCY_MS = 0

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff")
