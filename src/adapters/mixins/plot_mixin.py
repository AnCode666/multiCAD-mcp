"""
Plot mixin for AutoCAD adapter.

Writes PDF files with the plotters of the CAD application.
"""

import logging
import re
import time
from pathlib import Path
from typing import Any, List, Tuple, TYPE_CHECKING

import pythoncom

from adapters.com_busy import busy_timeouts
from core import CADBusyError, CADOperationError

logger = logging.getLogger(__name__)

PAPER_SIZES = ("A4", "A3", "A2", "A1", "A0")
PLOT_TIMEOUT = 60.0  # Seconds. Printers write the file in the background.
_PDF_PLOTTERS = (
    "dwg to pdf.pc3",  # AutoCAD
    "dwg to pdf.pc5",  # ZWCAD
    "print as pdf.pc3",  # BricsCAD
    "microsoft print to pdf",
)
_BACKUP = "_multicad_backup"
_PLOT_EXTENTS = 1
_SCALE_TO_FIT = 0
_ROTATE_90 = 1


def _is_complete_pdf(path: Path) -> bool:
    try:
        content = path.read_bytes()
    except OSError:  # Not there yet, or still being written
        return False
    return content.startswith(b"%PDF") and b"%%EOF" in content[-1024:]


def _choose_media(names: List[str], paper: str, wide: bool) -> str:
    """Return the best sheet for a paper size, or an empty text if there is none."""
    candidates = [n for n in names if re.search(rf"(?:^|_){paper}(?:_|$)", n)]

    def preference(name: str) -> Tuple[bool, bool]:
        size = re.search(r"\(([\d.]+)_x_([\d.]+)", name)
        same = size is not None and (float(size[1]) > float(size[2])) == wide
        return ("full_bleed" in name, same)

    return max(candidates, key=preference, default="")


class PlotMixin:
    """Mixin for plotting."""

    if TYPE_CHECKING:

        def _get_document(self, operation: str = "operation") -> Any: ...

    def _plot_pdf(self, document: Any, target: Path, paper: str) -> None:
        """Plot the active layout to a PDF, with everything in it fitted to the paper.

        The page setup of the drawing is left as it was, and an existing file is only
        replaced when the new one is complete.

        Args:
            document: COM document to plot.
            target: File to write.
            paper: Paper size, from A4 to A0.

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If the PDF cannot be written.
        """
        paper = paper.upper()
        if paper not in PAPER_SIZES:
            known = ", ".join(PAPER_SIZES)
            raise CADOperationError(
                "plot_pdf", f"unknown paper '{paper}'. Use: {known}"
            )

        busy_before = busy_timeouts()
        draft = target.with_name(f"{target.stem}.{time.time_ns()}.tmp.pdf")
        try:
            document.Regen(1)  # Updates the extents
            low, high = document.GetVariable("EXTMIN"), document.GetVariable("EXTMAX")
            if low[0] > high[0]:
                raise CADOperationError("plot_pdf", "the drawing is empty")
            wide = high[0] - low[0] >= high[1] - low[1]

            layout = document.ActiveLayout
            backup = document.PlotConfigurations.Add(_BACKUP, layout.ModelType)
            backup.CopyFrom(layout)
            background = document.GetVariable("BACKGROUNDPLOT")
            try:
                document.SetVariable("BACKGROUNDPLOT", 0)
                self._set_up_page(layout, paper, wide)
                document.Plot.QuietErrorMode = True
                document.Plot.PlotToFile(str(draft))
                self._wait_for_pdf(draft)
            finally:
                layout.CopyFrom(backup)
                backup.Delete()
                document.SetVariable("BACKGROUNDPLOT", background)
            draft.replace(target)
        except (pythoncom.com_error, AttributeError, OSError) as e:
            if busy_timeouts() > busy_before:
                raise CADBusyError("plot_pdf") from e
            raise CADOperationError("plot_pdf", str(e)) from e
        finally:
            draft.unlink(missing_ok=True)

    def _set_up_page(self, layout: Any, paper: str, wide: bool) -> None:
        devices = {name.lower(): name for name in layout.GetPlotDeviceNames()}
        plotter = next((devices[p] for p in _PDF_PLOTTERS if p in devices), None)
        if plotter is None:
            raise CADOperationError("plot_pdf", "the CAD has no PDF plotter")
        layout.ConfigName = plotter
        layout.RefreshPlotDeviceInfo()
        media = _choose_media(list(layout.GetCanonicalMediaNames()), paper, wide)
        if not media:
            raise CADOperationError("plot_pdf", f"'{plotter}' has no {paper} paper")
        layout.CanonicalMediaName = media
        width, height = layout.GetPaperSize()
        layout.PlotRotation = 0 if (width >= height) == wide else _ROTATE_90
        layout.PlotType = _PLOT_EXTENTS
        layout.UseStandardScale = True
        layout.StandardScale = _SCALE_TO_FIT
        layout.CenterPlot = True

    def _wait_for_pdf(self, path: Path) -> None:
        deadline = time.monotonic() + PLOT_TIMEOUT
        while not _is_complete_pdf(path):
            if time.monotonic() > deadline:
                raise CADOperationError("plot_pdf", "the CAD did not write the PDF")
            time.sleep(0.1)
