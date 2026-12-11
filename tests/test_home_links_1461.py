"""Home links remain recognizable in both layouts and palettes."""

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtTest import QTest

from samsara.support_feedback import DOCUMENTATION_URL
from samsara.ui import home_qt, theme
from tests.test_home_uncrowded_1014 import host, isolate, settle


@pytest.mark.parametrize(("height", "compact"), [(740, False), (590, True)])
@pytest.mark.parametrize("palette", list(theme.PALETTES))
def test_home_link_treatment(qapp, monkeypatch, height, compact, palette):
    theme.set_theme(palette, refresh=False)
    monkeypatch.setattr(home_qt, "catalog_records", lambda app: None)
    opened = []
    monkeypatch.setattr(home_qt, "open_url", opened.append)
    win, home = host(qapp, width=1080, height=height)
    try:
        win.activateWindow()
        settle(qapp)
        assert home._compact_layout is compact
        accent = QColor(theme.ACCENT)
        body_ink = home._support_text.palette().color(QPalette.ColorRole.WindowText)
        assert tuple(home._links) == ("Website and docs", "GitHub", "Ko-fi")
        for link in home._links.values():
            link.clearFocus()
            assert link.isVisibleTo(home)
            assert link.property("homeLink")
            assert link.palette().color(QPalette.ColorRole.ButtonText) == accent != body_ink
            assert link.font().weight() == QFont.Weight.Bold
            assert link.cursor().shape() == Qt.CursorShape.PointingHandCursor
            border_pixel = QPoint(link.width() // 2, 0)
            assert link.grab().toImage().pixelColor(border_pixel) != accent
            link.setFocus(Qt.FocusReason.TabFocusReason)
            settle(qapp)
            assert link.hasFocus()
            assert link.grab().toImage().pixelColor(border_pixel) == accent

        note = home._catalog_note
        assert note.isVisibleTo(home)
        assert note.property("homeLink")
        assert f"color: {theme.ACCENT}; font-weight: 700;" in note.text()
        assert note.palette().color(QPalette.ColorRole.WindowText) != accent
        image = note.grab().toImage()
        link_pixel = next(QPoint(x, y) for y in range(1, image.height())
                          for x in range(image.width()) if image.pixelColor(x, y) == accent)
        QTest.mouseMove(note, link_pixel)
        settle(qapp)
        assert note.cursor().shape() == Qt.CursorShape.PointingHandCursor
        assert f"color: {theme.ACCENT_HOVER};" in note.text()
        QTest.mouseMove(note, QPoint(1, link_pixel.y()))
        settle(qapp)
        assert f"color: {theme.ACCENT};" in note.text()
        note.setFocus(Qt.FocusReason.TabFocusReason)
        settle(qapp)
        assert note.hasFocus()
        assert note.grab().toImage().pixelColor(note.width() // 2, 0) == accent
        QTest.keyClick(note, Qt.Key.Key_Return)
        assert opened == [DOCUMENTATION_URL]
        QTest.mouseClick(note, Qt.MouseButton.LeftButton, pos=link_pixel)
        assert opened == [DOCUMENTATION_URL] * 2

        assert theme.contrast_ratio(theme.ACCENT, theme.BG1) >= 4.5
        assert theme.contrast_ratio(theme.ACCENT, theme.BG0) >= 4.5
        assert theme.contrast_ratio(theme.ACCENT_HOVER, theme.BG2) >= 4.5
        assert theme.contrast_ratio(theme.ACCENT_HOVER, theme.BG0) >= 4.5
    finally:
        win.close()
        win.deleteLater()
        settle(qapp)
