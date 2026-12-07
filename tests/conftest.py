import pytest

from o3in import merge, quality


@pytest.fixture(autouse=True)
def _desktop_limits(monkeypatch):
    """Each test starts as the desktop app. The Android bridge switches on the phone's limits
    (MP4 only, its own muxer) for the whole process, so they're put back after every test."""
    monkeypatch.setattr(quality, "_CONTAINER_SUPPORT", quality._CONTAINER_SUPPORT)
    monkeypatch.setattr(quality, "_MUX_LIMITED", quality._MUX_LIMITED)
    monkeypatch.setattr(merge, "MUXER", merge.MUXER)
