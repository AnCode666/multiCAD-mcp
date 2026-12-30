"""
Plot mixin for AutoCAD adapter.

Writes PDF files with the plotters of the CAD application.
"""

import logging
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, List, Tuple

import pythoncom

from multicad_mcp.adapters.com_busy import busy_timeouts
from multicad_mcp.adapters.mixins.layout_mixin import com_numbers, read_sheet
from multicad_mcp.adapters.sheets import PAPER_MM, paper_name
from multicad_mcp.core import CADBusyError, CADOperationError

logger = logging.getLogger(__name__)

PAPER_SIZES = tuple(PAPER_MM)
DEFAULT_PAPER = "A3"
PLOT_TIMEOUT = 60.0  # Seconds. Printers write the file in the background.
_PDF_PLOTTERS = (
    "dwg to pdf.pc3",  # AutoCAD
    "dwg to pdf.pc5",  # ZWCAD
    "print as pdf.pc3",  # BricsCAD
    "microsoft print to pdf",
)
_BACKUP = "_multicad_backup"
_MILLIMETRES = 1
_PLOT_EXTENTS, _PLOT_LAYOUT = 1, 5
_SCALE_TO_FIT, _SCALE_1_1 = 0, 16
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


def _pdf_plotter(layout: Any) -> str:
    devices = {name.lower(): name for name in layout.GetPlotDeviceNames()}
    for plotter in _PDF_PLOTTERS:
        if plotter in devices:
            return str(devices[plotter])
    raise CADOperationError("plot_pdf", "the CAD has no PDF plotter")


class PlotMixin:
    """Mixin for plotting."""

    if TYPE_CHECKING:

        def _get_document(self, operation: str = "operation") -> Any: ...

    def _plot_pdf(self, document: Any, target: Path, paper: str) -> None:
        """Plot the active layout to a PDF.

        With a paper, everything in the layout is fitted to it. Without it, a layout is
        plotted with its own page setup, at its real scale, and the model fitted to A3.

        The page setup of the drawing is left as it was, and an existing file is only
        replaced when the new one is complete.

        Args:
            document: COM document to plot.
            target: File to write.
            paper: Paper size, from A4 to A0, or an empty text.

        Raises:
            CADBusyError: If the CAD stays busy.
            CADOperationError: If the PDF cannot be written.
        """
        paper = paper.upper()
        if paper and paper not in PAPER_SIZES:
            known = ", ".join(PAPER_SIZES)
            raise CADOperationError(
                "plot_pdf", f"unknown paper '{paper}'. Use: {known}"
            )

        busy_before = busy_timeouts()
        draft = target.with_name(f"{target.stem}.{time.time_ns()}.tmp.pdf")
        try:
            layout = document.ActiveLayout
            as_it_is = not paper and not layout.ModelType
            document.Regen(1)  # Updates the extents
            low, high = document.GetVariable("EXTMIN"), document.GetVariable("EXTMAX")
            if low[0] > high[0] and not as_it_is:
                raise CADOperationError("plot_pdf", "the drawing is empty")
            wide = high[0] - low[0] >= high[1] - low[1]

            backup = document.PlotConfigurations.Add(_BACKUP, layout.ModelType)
            backup.CopyFrom(layout)
            background = document.GetVariable("BACKGROUNDPLOT")
            try:
                document.SetVariable("BACKGROUNDPLOT", 0)
                if as_it_is:
                    self._use_pdf_plotter(layout)
                else:
                    self._set_up_page(layout, paper or DEFAULT_PAPER, wide)
                document.Plot.QuietErrorMode = True
                document.Plot.PlotToFile(str(draft))
                self._wait_for_pdf(draft)
            finally:
                layout.CopyFrom(backup)
                backup.Delete()
                document.SetVariable("BACKGROUNDPLOT", background)
            draft.replace(target)
        except (pythoncom.com_error, AttributeError, OSError, ValueError) as e:
            if busy_timeouts() > busy_before:
                raise CADBusyError("plot_pdf") from e
            raise CADOperationError("plot_pdf", str(e)) from e
        finally:
            draft.unlink(missing_ok=True)

    def _use_pdf_plotter(self, layout: Any) -> None:
        """Plot a layout to PDF as it is, although its page setup is for a printer."""
        if layout.ConfigName.lower() == _pdf_plotter(layout).lower():
            return
        before = read_sheet(layout)
        paper = paper_name(before)
        if paper is None:
            size = f"{before.width:g} x {before.height:g} mm"
            reason = f"its sheet, of {size}, is not A4 to A0. Say the paper to fit it"
            raise CADOperationError("plot_pdf", reason)
        self._choose_paper(layout, paper, before.width >= before.height)
        if layout.PlotType != _PLOT_LAYOUT:  # Such as a window, with its own origin
            return
        after = read_sheet(layout)
        # The margins of each plotter move the origin
        layout.PlotOrigin = com_numbers(
            [after.left - before.left, after.bottom - before.bottom]
        )

    def _set_up_sheet(self, layout: Any, paper: str, wide: bool) -> None:
        """Give a new layout a whole sheet of a PDF plotter, at its real scale.

        A new layout already plots its sheet, with PlotType. If it is changed and restored,
        the CADs keep a hidden origin and everything is plotted out of place.
        """
        self._choose_paper(layout, paper, wide)
        layout.PaperUnits = _MILLIMETRES
        layout.UseStandardScale = True
        layout.StandardScale = _SCALE_1_1

    def _set_up_page(self, layout: Any, paper: str, wide: bool) -> None:
        """Fit everything in a layout to a paper."""
        self._choose_paper(layout, paper, wide)
        layout.PlotType = _PLOT_EXTENTS
        layout.UseStandardScale = True
        layout.StandardScale = _SCALE_TO_FIT
        layout.CenterPlot = True

    def _choose_paper(self, layout: Any, paper: str, wide: bool) -> None:
        plotter = _pdf_plotter(layout)
        layout.ConfigName = plotter
        layout.RefreshPlotDeviceInfo()
        media = _choose_media(list(layout.GetCanonicalMediaNames()), paper, wide)
        if not media:
            raise CADOperationError("plot_pdf", f"'{plotter}' has no {paper} paper")
        layout.CanonicalMediaName = media
        width, height = layout.GetPaperSize()
        layout.PlotRotation = 0 if (width >= height) == wide else _ROTATE_90

    def _wait_for_pdf(self, path: Path) -> None:
        deadline = time.monotonic() + PLOT_TIMEOUT
        while not _is_complete_pdf(path):
            if time.monotonic() > deadline:
                raise CADOperationError("plot_pdf", "the CAD did not write the PDF")
            time.sleep(0.1)
