"""Small, dependency-free helpers used as the fixture surface for the demo.

Every module here is pure (no I/O, no globals), so the full test suite runs in
well under a second and mutation testing stays inside the course budget.
"""

from .deepmerge import merge
from .interval import intersect, merge as merge_intervals, subtract, total_length
from .semver import Version, bump, compare, parse
from .wrap import display_width, wrap

__all__ = [
    "Version",
    "bump",
    "compare",
    "display_width",
    "intersect",
    "merge",
    "merge_intervals",
    "parse",
    "subtract",
    "total_length",
    "wrap",
]
