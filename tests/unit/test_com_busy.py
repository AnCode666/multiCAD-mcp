"""Rejected COM calls are retried, using a real object in another apartment."""

import ctypes
import gc
import queue
import threading
import time
from unittest.mock import MagicMock

import pythoncom
import pytest
import win32com.client
import win32com.server.util

from adapters import AutoCADAdapter, com_busy
from adapters.mixins import export_mixin
from core import CADBusyError


class _Circle:
    _public_methods_ = ["Read"]
    _public_attrs_ = ["ObjectName"]
    ObjectName = "AcDbCircle"

    def Read(self):
        return 42


@pytest.fixture
def busy():
    """A COM object whose thread rejects every call until ``busy["until"]``.

    faulthandler prints each rejection as a "fatal exception"; it is harmless.
    """
    busy = {"until": 0.0, "rejected": 0, "circle": None}
    streams, stop = queue.Queue(), threading.Event()

    def incoming(_this, _type, _caller, _elapsed, _info):
        if time.monotonic() < busy["until"]:
            busy["rejected"] += 1
            return 2  # SERVERCALL_RETRYLATER
        return 0

    method = ctypes.WINFUNCTYPE(
        ctypes.c_ulong, *[ctypes.c_void_p, ctypes.c_ulong] * 2, ctypes.c_void_p
    )(incoming)
    vtable = (ctypes.c_void_p * 6)(*com_busy._VTABLE)
    vtable[3] = ctypes.cast(method, ctypes.c_void_p).value
    busy_filter = ctypes.c_void_p(ctypes.addressof(vtable))

    def serve():
        pythoncom.CoInitialize()
        com_busy._register(ctypes.byref(busy_filter), None)
        obj = win32com.server.util.wrap(_Circle())
        streams.put(
            pythoncom.CoMarshalInterThreadInterfaceInStream(
                pythoncom.IID_IDispatch, obj
            )
        )
        while not stop.is_set():
            pythoncom.PumpWaitingMessages()
            time.sleep(0.005)
        com_busy._register(None, None)
        pythoncom.CoUninitialize()

    server = threading.Thread(target=serve, daemon=True)
    server.start()
    pythoncom.CoInitialize()
    com_busy._register(None, None)  # Other tests may have left the filter on
    busy["circle"] = win32com.client.dynamic.Dispatch(
        pythoncom.CoGetInterfaceAndReleaseStream(
            streams.get(timeout=5), pythoncom.IID_IDispatch
        )
    )
    yield busy
    com_busy._register(None, None)
    busy.clear()  # Release the proxy while its apartment is still alive
    gc.collect()
    stop.set()
    server.join(5)


def test_without_the_filter_a_rejected_call_loses_the_value(busy):
    busy["until"] = time.monotonic() + 0.5
    assert getattr(busy["circle"], "ObjectName", "Unknown") == "Unknown"


def test_rejected_calls_are_retried(busy):
    com_busy.retry_while_busy()
    before = com_busy.busy_timeouts()
    busy["until"] = time.monotonic() + 0.5

    assert busy["circle"].ObjectName == "AcDbCircle"
    assert busy["circle"].Read() == 42
    assert busy["rejected"] > 1
    assert com_busy.busy_timeouts() == before


def test_gives_up_and_records_it_when_busy_for_too_long(busy, monkeypatch):
    monkeypatch.setattr(com_busy, "BUSY_TIMEOUT_MS", 300)
    com_busy.retry_while_busy()
    before = com_busy.busy_timeouts()
    busy["until"] = time.monotonic() + 2

    with pytest.raises((AttributeError, pythoncom.com_error)):
        busy["circle"].ObjectName
    assert com_busy.busy_timeouts() > before


@pytest.mark.parametrize("export", ["extract_drawing_data", "export_to_excel"])
def test_export_fails_instead_of_returning_wrong_data(monkeypatch, export):
    adapter = AutoCADAdapter("autocad")
    timeouts = iter([0, 0, 0, 1])  # The CAD stops answering at the second entity
    monkeypatch.setattr(export_mixin, "busy_timeouts", lambda: next(timeouts))
    monkeypatch.setattr(adapter, "_validate_connection", lambda: None)
    monkeypatch.setattr(adapter, "_get_document", MagicMock())
    monkeypatch.setattr(
        adapter, "_get_entities_to_process", lambda *_: [MagicMock()] * 3
    )

    with pytest.raises(CADBusyError, match="busy"):
        getattr(adapter, export)()
