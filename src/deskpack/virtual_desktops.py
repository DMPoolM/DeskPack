from __future__ import annotations

from typing import Dict, List, Optional

from .models import DesktopSnapshot


def _guid_string(value: object) -> str:
    return str(value).strip("{}").lower()


class VirtualDesktopService:
    def __init__(self) -> None:
        try:
            from pyvda import AppView, VirtualDesktop, get_virtual_desktops
            self._AppView = AppView
            self._VirtualDesktop = VirtualDesktop
            self._get_virtual_desktops = get_virtual_desktops
            self.available = True
        except (ImportError, OSError):
            self.available = False

    def desktops(self) -> List[DesktopSnapshot]:
        if not self.available:
            return [DesktopSnapshot(guid="", name="", ordinal=1)]
        result = []
        for index, desktop in enumerate(self._get_virtual_desktops(), 1):
            name = ""
            try:
                name = desktop.name or ""
            except Exception:
                pass
            guid = _guid_string(getattr(desktop, "id", ""))
            result.append(DesktopSnapshot(guid=guid, name=name, ordinal=index))
        return result

    def desktop_for_window(self, hwnd: int) -> Optional[DesktopSnapshot]:
        if not self.available:
            return self.desktops()[0]
        try:
            desktop = self._AppView(hwnd=hwnd).desktop
            guid = _guid_string(getattr(desktop, "id", ""))
            return next((item for item in self.desktops() if item.guid == guid), None)
        except Exception:
            return None

    def current(self) -> DesktopSnapshot:
        if self.available:
            try:
                desktop = self._VirtualDesktop.current()
                guid = _guid_string(getattr(desktop, "id", ""))
                match = next((item for item in self.desktops() if item.guid == guid), None)
                if match:
                    return match
            except Exception:
                pass
        return self.desktops()[0]

    def resolve(self, guid: str, ordinal: int) -> Optional[DesktopSnapshot]:
        desktops = self.desktops()
        if guid:
            return next((item for item in desktops if item.guid == guid.lower()), None)
        return next((item for item in desktops if item.ordinal == ordinal), None)

    def move_window(self, hwnd: int, desktop: DesktopSnapshot) -> bool:
        if not self.available or not desktop.guid:
            return True
        try:
            target = next(
                item for item in self._get_virtual_desktops()
                if _guid_string(getattr(item, "id", "")) == desktop.guid
            )
            self._AppView(hwnd=hwnd).move(target)
            return True
        except Exception:
            return False
