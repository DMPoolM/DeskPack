from deskpack.browser_bridge import _match_browser_windows, _title_similarity


def browser_window(title: str) -> dict:
    return {
        "title": title,
        "bounds": {"left": 0, "top": 0, "width": 2560, "height": 1387},
    }


def hwnd_window(hwnd: int, title: str, desktop_guid: str) -> dict:
    return {
        "hwnd": hwnd,
        "title": title,
        "rect": {"left": -9, "top": -9, "right": 2569, "bottom": 1396},
        "desktop": {"guid": desktop_guid, "name": "", "ordinal": 1},
        "z_order": 1,
    }


def test_title_similarity_strips_browser_suffix() -> None:
    assert _title_similarity("米醋API", "米醋API - Google Chrome") == 1.0


def test_same_bounds_are_matched_by_title_not_response_order() -> None:
    extension_windows = [browser_window("桌面 3 文章"), browser_window("桌面 4 作业")]
    candidates = [
        hwnd_window(4, "桌面 4 作业 - Google Chrome", "desktop-4"),
        hwnd_window(3, "桌面 3 文章 - Google Chrome", "desktop-3"),
    ]

    matches = _match_browser_windows(extension_windows, candidates)

    assert matches[0]["desktop"]["guid"] == "desktop-3"
    assert matches[1]["desktop"]["guid"] == "desktop-4"
