import io
import sys

import pytest

from deskpack.constants import ALLOWED_EXTENSION_ORIGIN
from deskpack.native_messaging import invoked_by_browser, read_frame, write_frame


def test_native_message_round_trip() -> None:
    stream = io.BytesIO()
    write_frame(stream, {"type": "hello", "name": "学习"})
    stream.seek(0)
    assert read_frame(stream) == {"type": "hello", "name": "学习"}


def test_native_message_size_limit() -> None:
    stream = io.BytesIO((16 * 1024 * 1024 + 1).to_bytes(4, "little"))
    with pytest.raises(ValueError):
        read_frame(stream)


def test_chrome_origin_argument_selects_native_host_mode(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["DeskPack.exe", ALLOWED_EXTENSION_ORIGIN, "--parent-window=1"])
    assert invoked_by_browser()
