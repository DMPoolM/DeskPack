from __future__ import annotations

from difflib import SequenceMatcher
import re
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

import pywintypes
import win32file
import win32pipe

from .models import BrowserGroup, BrowserTab, BrowserWindowResource, CaptureScope, Rect, RestoreItemResult
from .native_messaging import PIPE_NAME, _pipe_read, _pipe_write, current_user_security_attributes
from .platform_win import enumerate_monitors, enumerate_windows, monitor_for_window, place_window, rect_to_dip, rect_to_physical
from .virtual_desktops import VirtualDesktopService


_BROWSER_TITLE_SUFFIX = re.compile(
    r"\s+-\s+(?:Google Chrome|Microsoft Edge)(?:\s+\([^)]*\))?$", re.IGNORECASE
)


def _normalized_title(value: str) -> str:
    return " ".join(_BROWSER_TITLE_SUFFIX.sub("", value).casefold().split())


def _title_similarity(extension_title: str, hwnd_title: str) -> float:
    extension = _normalized_title(extension_title)
    hwnd = _normalized_title(hwnd_title)
    if not extension or not hwnd:
        return 0.0
    if extension == hwnd:
        return 1.0
    if extension in hwnd or hwnd in extension:
        return 0.95
    return SequenceMatcher(None, extension, hwnd).ratio()


def _match_browser_windows(
    extension_windows: List[Dict[str, Any]], candidates: List[Dict[str, Any]]
) -> Dict[int, Dict[str, Any]]:
    """Globally match windows so identical bounds on virtual desktops cannot steal a match.

    扩展侧 bounds 是 DIP,候选窗口 rect 是物理像素;比较前按候选窗口所在显示器的
    DPI 把物理像素换算成 DIP,避免高分屏下几何分数整体失真。
    """
    pairs = []
    for extension_index, item in enumerate(extension_windows):
        bounds = item.get("bounds", {})
        extension_rect = Rect(
            left=int(bounds.get("left", 0)), top=int(bounds.get("top", 0)),
            right=int(bounds.get("left", 0) + bounds.get("width", 800)),
            bottom=int(bounds.get("top", 0) + bounds.get("height", 600)),
        )
        for candidate_index, candidate in enumerate(candidates):
            candidate_rect = rect_to_dip(
                Rect.model_validate(candidate["rect"]), int(candidate.get("dpi", 96) or 96)
            )
            overlap = BrowserBridge._overlap(extension_rect, candidate_rect)
            union = extension_rect.width * extension_rect.height + candidate_rect.width * candidate_rect.height - overlap
            geometry_score = overlap / union if union else 0.0
            title_score = _title_similarity(str(item.get("title", "")), str(candidate.get("title", "")))
            focus_score = 0.1 if item.get("focused") and candidate.get("z_order") == 0 else 0.0
            pairs.append((title_score * 10 + geometry_score + focus_score, title_score, extension_index, candidate_index))

    matches: Dict[int, Dict[str, Any]] = {}
    used_extensions = set()
    used_candidates = set()
    for _, title_score, extension_index, candidate_index in sorted(pairs, reverse=True):
        if extension_index in used_extensions or candidate_index in used_candidates:
            continue
        # A title is the only reliable discriminator when virtual desktops share bounds.
        if title_score < 0.45 and len(candidates) > 1:
            continue
        matches[extension_index] = candidates[candidate_index]
        used_extensions.add(extension_index)
        used_candidates.add(candidate_index)
    return matches


class _Client:
    def __init__(self, handle, hello: Dict[str, Any]) -> None:
        self.handle = handle
        self.browser = str(hello.get("browser", ""))
        self.installation_id = str(hello.get("installationId", ""))
        self.profile_label = str(hello.get("profileLabel", ""))
        self.lock = threading.Lock()

    def request(self, message: Dict[str, Any], timeout: Optional[float] = None) -> Optional[Dict[str, Any]]:
        with self.lock:
            request_id = str(uuid.uuid4())
            _pipe_write(self.handle, dict(message, requestId=request_id))
            response = _pipe_read(self.handle, timeout=timeout)
            if response is None:
                return None
            if response.get("requestId") != request_id:
                raise RuntimeError("浏览器响应标识不匹配")
            return response


class BrowserBridge:
    REQUEST_TIMEOUT = 10.0

    def __init__(self) -> None:
        self._clients: List[_Client] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @property
    def available(self) -> bool:
        with self._lock:
            return bool(self._clients)

    def _snapshot_clients(self) -> List[_Client]:
        with self._lock:
            unique = {}
            for client in self._clients:
                unique[(client.browser, client.installation_id)] = client
            return list(unique.values())

    @property
    def clients(self) -> List[str]:
        return [
            f"{item.browser} - {item.profile_label or item.installation_id[:8]}"
            for item in self._snapshot_clients()
        ]

    def _drop_client(self, client: _Client) -> None:
        with self._lock:
            if client in self._clients:
                self._clients.remove(client)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._serve, name="DeskPackBrowserPipe", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        try:
            handle = win32file.CreateFile(PIPE_NAME, 0, 0, None, 3, 0, None)
            win32file.CloseHandle(handle)
        except pywintypes.error:
            pass

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                pipe = win32pipe.CreateNamedPipe(
                    PIPE_NAME,
                    win32pipe.PIPE_ACCESS_DUPLEX,
                    win32pipe.PIPE_TYPE_BYTE | win32pipe.PIPE_READMODE_BYTE | win32pipe.PIPE_WAIT,
                    win32pipe.PIPE_UNLIMITED_INSTANCES,
                    16 * 1024 * 1024, 16 * 1024 * 1024, 0,
                    current_user_security_attributes(),
                )
                try:
                    win32pipe.ConnectNamedPipe(pipe, None)
                except pywintypes.error as exc:
                    if exc.winerror != 535:
                        raise
                if self._stop.is_set():
                    win32file.CloseHandle(pipe)
                    break
                threading.Thread(target=self._accept, args=(pipe,), daemon=True).start()
            except pywintypes.error:
                if not self._stop.is_set():
                    self._stop.wait(0.5)

    def _accept(self, pipe) -> None:
        client = None
        try:
            hello = _pipe_read(pipe)
            if not hello or hello.get("type") != "hello":
                return
            client = _Client(pipe, hello)
            with self._lock:
                self._clients.append(client)
            self._stop.wait()
        except (pywintypes.error, OSError, ValueError):
            pass
        finally:
            if client:
                with self._lock:
                    if client in self._clients:
                        self._clients.remove(client)
            try:
                win32file.CloseHandle(pipe)
            except pywintypes.error:
                pass

    @staticmethod
    def _overlap(a: Rect, b: Rect) -> int:
        return max(0, min(a.right, b.right) - max(a.left, b.left)) * max(0, min(a.bottom, b.bottom) - max(a.top, b.top))

    def capture(
        self, hwnds: List[Dict[str, Any]], scope: CaptureScope, current_desktop_guid: str = ""
    ) -> List[BrowserWindowResource]:
        captured: List[BrowserWindowResource] = []
        clients = self._snapshot_clients()
        used_hwnds = set()
        for client in clients:
            try:
                response = client.request({"type": "capture"}, timeout=self.REQUEST_TIMEOUT)
            except Exception:
                self._drop_client(client)
                continue
            if response is None:
                self._drop_client(client)
                continue
            candidates = [
                item for item in hwnds
                if item.get("browser") == client.browser and item.get("hwnd") not in used_hwnds
            ]
            extension_windows = response.get("windows", [])
            matches = _match_browser_windows(extension_windows, candidates)
            for extension_index, item in enumerate(extension_windows):
                match = matches.get(extension_index)
                if not match:
                    continue
                desktop = match.get("desktop", {})
                if scope == CaptureScope.CURRENT_DESKTOP and (
                    not current_desktop_guid or desktop.get("guid") != current_desktop_guid
                ):
                    continue
                used_hwnds.add(match.get("hwnd"))
                rect = Rect.model_validate(match["rect"])
                dip_rect = rect_to_dip(rect, int(match.get("dpi", 96) or 96))
                captured.append(BrowserWindowResource(
                    browser=client.browser, installation_id=client.installation_id,
                    profile_label=client.profile_label, title=str(item.get("title", "")),
                    rect=dip_rect, state=str(item.get("state", "normal")),
                    desktop_guid=str(desktop.get("guid", "")), desktop_name=str(desktop.get("name", "")),
                    desktop_ordinal=int(desktop.get("ordinal", 1)),
                    tabs=[BrowserTab.model_validate(tab) for tab in item.get("tabs", [])],
                    groups=[BrowserGroup.model_validate(group) for group in item.get("groups", [])],
                ))
        return captured

    def restore(self, windows: List[BrowserWindowResource]) -> List[RestoreItemResult]:
        results = []
        clients = self._snapshot_clients()
        for client in clients:
            selected = [item for item in windows if item.browser == client.browser and item.installation_id == client.installation_id and item.enabled]
            if not selected:
                continue
            executable_name = "msedge.exe" if client.browser == "edge" else "chrome.exe"
            old_hwnds = {
                item.hwnd for item in enumerate_windows()
                if item.executable.lower().endswith(executable_name)
            }
            try:
                response = client.request({"type": "restore_windows", "windows": [item.model_dump(mode="json") for item in selected]}, timeout=self.REQUEST_TIMEOUT)
            except Exception as exc:
                self._drop_client(client)
                ok, detail = False, str(exc)
                response = None
            if response is None:
                ok, detail = False, "浏览器未响应"
            else:
                ok = bool(response.get("ok"))
                detail = str(response.get("error", ""))
            for item in selected:
                results.append(RestoreItemResult(resource_id=item.resource_id, label=item.title or item.browser, status="opened" if ok else "failed", detail=detail))
            if ok:
                created_ids = set(response.get("createdResourceIds", []))
                candidates = []
                for _ in range(30):
                    time.sleep(0.1)
                    candidates = [
                        item for item in enumerate_windows()
                        if item.hwnd not in old_hwnds and item.executable.lower().endswith(executable_name)
                    ]
                    if len(candidates) >= len(created_ids):
                        break
                virtual = VirtualDesktopService()
                monitors = enumerate_monitors()

                def hwnd_dpi(hwnd: int) -> int:
                    monitor = monitor_for_window(hwnd, monitors)
                    return monitor.dpi if monitor else 96

                for saved in (item for item in selected if item.resource_id in created_ids):
                    live = max(
                        candidates,
                        key=lambda item: self._overlap(saved.rect, rect_to_dip(item.rect, hwnd_dpi(item.hwnd))),
                        default=None,
                    )
                    if not live:
                        continue
                    candidates.remove(live)
                    desktop = virtual.resolve(saved.desktop_guid, saved.desktop_ordinal)
                    if desktop:
                        virtual.move_window(live.hwnd, desktop)
                    place_window(live.hwnd, rect_to_physical(saved.rect, hwnd_dpi(live.hwnd)), saved.state)
        return results

    def close(self, windows: List[BrowserWindowResource]) -> List[RestoreItemResult]:
        results = []
        clients = self._snapshot_clients()
        for client in clients:
            selected = [item for item in windows if item.browser == client.browser and item.installation_id == client.installation_id and item.enabled]
            if not selected:
                continue
            try:
                response = client.request({"type": "close_windows", "windows": [item.model_dump(mode="json") for item in selected]}, timeout=self.REQUEST_TIMEOUT)
            except Exception as exc:
                self._drop_client(client)
                ok, detail = False, str(exc)
                response = None
            if response is None:
                ok, detail = False, "浏览器未响应"
            else:
                ok = bool(response.get("ok"))
                detail = str(response.get("error", ""))
            for item in selected:
                results.append(RestoreItemResult(resource_id=item.resource_id, label=item.title or item.browser, status="closed" if ok else "failed", detail=detail))
        return results
