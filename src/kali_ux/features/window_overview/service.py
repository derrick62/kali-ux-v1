"""Window overview shares SwipeSwitch's libwnck-backed Task View implementation."""

from __future__ import annotations

from collections import defaultdict

from kali_ux.features.window_switcher.engine.task_view import TaskView
from kali_ux.services.windows import WindowInfo


def filter_windows(windows: list[WindowInfo], query: str = "") -> list[WindowInfo]:
    """Filter WindowInfo items by WM_CLASS or optional title without GTK."""
    needle = query.casefold().strip()
    if not needle:
        return list(windows)
    return [
        win
        for win in windows
        if needle in win.wm_class.casefold()
        or (win.title is not None and needle in win.title.casefold())
    ]


def group_by_workspace(windows: list[WindowInfo]) -> dict[int, list[WindowInfo]]:
    """Group WindowInfo items by workspace index in ascending order."""
    grouped: dict[int, list[WindowInfo]] = defaultdict(list)
    for win in windows:
        grouped[win.desktop].append(win)
    return dict(sorted(grouped.items()))


__all__ = ["TaskView", "filter_windows", "group_by_workspace"]
