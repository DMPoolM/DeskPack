from deskpack.models import MonitorSnapshot, NormalizedRect, Rect
from deskpack.platform_win import denormalize_rect, normalize_rect


def test_monitor_rect_round_trip() -> None:
    monitor = MonitorSnapshot(
        device_id="test",
        bounds=Rect(left=-1920, top=0, right=0, bottom=1080),
        work_area=Rect(left=-1920, top=0, right=0, bottom=1040),
    )
    source = Rect(left=-1800, top=100, right=-800, bottom=800)
    normalized = normalize_rect(source, monitor)
    assert denormalize_rect(normalized, monitor) == source


def test_denormalize_keeps_title_bar_reachable() -> None:
    monitor = MonitorSnapshot(
        device_id="test",
        bounds=Rect(left=0, top=0, right=1920, bottom=1080),
        work_area=Rect(left=0, top=0, right=1920, bottom=1040),
    )
    rect = denormalize_rect(NormalizedRect(left=4, top=3, width=0.5, height=0.5), monitor)
    assert rect.left <= 1840
    assert rect.top <= 1000
