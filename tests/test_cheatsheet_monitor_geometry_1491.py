"""Floating Command Reference stays usable across mixed-DPI work areas."""

import json
from contextlib import ExitStack

import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from samsara.ui.command_cheatsheet_qt import _CheatSheetWindow


class Screen(QObject):
    availableGeometryChanged = Signal(QRect)
    logicalDotsPerInchChanged = Signal(float)

    def __init__(self, name, area, dpr):
        super().__init__()
        self.screen_name = name
        self.area = area
        self.dpr = dpr

    def name(self):
        return self.screen_name

    def availableGeometry(self):
        return self.area

    def devicePixelRatio(self):
        return self.dpr


class WindowHandle(QObject):
    screenChanged = Signal(object)

    def __init__(self, screen):
        super().__init__()
        self.current_screen = screen

    def screen(self):
        return self.current_screen

    def move_to(self, screen):
        self.current_screen = screen
        self.screenChanged.emit(screen)


@pytest.fixture
def monitors(qapp, monkeypatch):
    middle = Screen("middle", QRect(0, 0, 1920, 1032), 2.0)
    right = Screen("right", QRect(5760, -496, 3840, 2112), 1.0)
    left = Screen("left", QRect(-1920, 224, 1920, 1032), 1.0)
    screens = [middle, right, left]
    monkeypatch.setattr(QApplication, "screens", lambda: screens)
    monkeypatch.setattr(QApplication, "primaryScreen", lambda: middle)
    monkeypatch.setattr(QApplication, "screenAt", lambda p: next(
        (screen for screen in screens if screen.area.contains(p)), None))
    monkeypatch.setattr(_CheatSheetWindow, "_foreground_screen", lambda self: middle)
    return middle, right, left


@pytest.fixture
def open_reference(qapp, qt_widget_scope, tmp_path, monkeypatch):
    path = tmp_path / "command_palette.json"

    with ExitStack() as windows:
        def open_window(screen, saved=None):
            if saved is not None:
                path.write_text(json.dumps({"geometry": saved}), encoding="utf-8")
            win = windows.enter_context(qt_widget_scope(
                _CheatSheetWindow(lambda _: None, lambda: [], path)))
            handle = WindowHandle(screen)
            monkeypatch.setattr(win, "windowHandle", lambda: handle)
            monkeypatch.setattr(win, "screen", handle.screen)
            win.show()
            qapp.processEvents()
            return win, handle, path

        yield open_window


def assert_reachable(win, screen):
    area = screen.availableGeometry()
    assert area.contains(win.frameGeometry())
    for widget in (win._title_bar, win._resize_grip):
        assert widget.isVisible()
        assert area.contains(widget.mapToGlobal(widget.rect().bottomRight()))


def saved_geometry(path):
    return json.loads(path.read_text(encoding="utf-8"))["geometry"]


@pytest.mark.parametrize("height", [1300, 10**40], ids=["oversize", "corrupt-scale"])
def test_legacy_oversize_is_repaired_on_open_and_stays_repaired(monitors, open_reference, height):
    middle, _, _ = monitors
    win, _, path = open_reference(middle, {"x": 20, "y": 50, "w": 640, "h": height})
    repaired = {"x": 20, "y": 0, "w": 640, "h": 1032}
    assert_reachable(win, middle)
    assert saved_geometry(path) == repaired  # Persisted before any close or other interaction.
    win.close()
    reopened, _, _ = open_reference(middle)
    assert_reachable(reopened, middle)
    assert reopened.geometry().getRect() == (20, 0, 640, 1032)


def test_screen_change_caps_size_and_keeps_logical_dimensions_when_they_fit(monitors, open_reference, qapp):
    middle, right, left = monitors
    # The two work areas have similar physical heights, but the 200% display
    # exposes roughly half as many logical pixels to the window.
    assert middle.area.height() * middle.devicePixelRatio() > 2000
    assert right.area.height() * right.devicePixelRatio() > 2000
    win, handle, _ = open_reference(right, {"x": 5800, "y": -440, "w": 750, "h": 1400})
    assert_reachable(win, right)
    assert win.size().toTuple() == (750, 1400)

    for screen in (middle, left, right):
        win.move(screen.area.topLeft() + QPoint(60, 80))
        handle.move_to(screen)
        qapp.processEvents()
        assert_reachable(win, screen)
        assert win.size().toTuple() == (750, 1032)


def test_title_drag_fits_and_saves_on_drop_even_before_screen_signal(monitors, open_reference, qapp):
    middle, right, _ = monitors
    win, _, path = open_reference(right, {"x": 5800, "y": -440, "w": 750, "h": 1400})
    local = QPointF(20, 20)
    button = Qt.MouseButton.LeftButton
    press = QMouseEvent(QEvent.Type.MouseButtonPress, local,
                        QPointF(win.pos()) + local, button, button, Qt.KeyboardModifier.NoModifier)
    drop = QMouseEvent(QEvent.Type.MouseButtonRelease, local,
                       QPointF(950, 90), button, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    win._title_bar.mousePressEvent(press)
    win.move(930, 70)
    qapp.processEvents()
    assert win.height() == 1400
    win._title_bar.mouseReleaseEvent(drop)
    assert_reachable(win, middle)
    assert saved_geometry(path) == {"x": 930, "y": 0, "w": 750, "h": 1032}


@pytest.mark.parametrize("notification", ["work-area", "logical-dpi", "window-dpr", "late-resize"])
def test_changes_on_the_current_screen_refit_and_cap_width_floor(
    notification, monitors, open_reference, monkeypatch, qapp,
):
    _, _, left = monitors
    win, handle, path = open_reference(left, {"x": -1720, "y": 280, "w": 640, "h": 620})
    monkeypatch.setattr(win, "_content_width_floor", lambda: 700)
    left.area = QRect(-1920, 224, 560, 480)
    if notification == "work-area":
        left.availableGeometryChanged.emit(left.area)
    elif notification == "logical-dpi":
        left.logicalDotsPerInchChanged.emit(120.0)
    elif notification == "window-dpr":
        left.dpr = 2.0
        qapp.sendEvent(handle, QEvent(QEvent.Type.DevicePixelRatioChange))
    else:
        qapp.sendEvent(handle, QEvent(QEvent.Type.Resize))
    qapp.processEvents()
    assert_reachable(win, left)
    assert win.minimumWidth() == win.maximumWidth() == left.area.width()
    assert saved_geometry(path) == {"x": -1920, "y": 224, "w": 560, "h": 480}
