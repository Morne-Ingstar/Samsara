"""1459: Home support, command examples, Dictionary and version."""

import pytest
from PySide6.QtWidgets import QLabel

from samsara import __version__, command_catalog
from samsara.ui import home_qt, main_window_qt, theme
from tests.test_home_uncrowded_1014 import host, isolate, settle


@pytest.mark.parametrize(("height", "compact"), [(740, False), (590, True)])
def test_home_support_and_version_placement(qapp, height, compact):
    win, home = host(qapp, width=1080, height=height)
    try:
        assert home._compact_layout is compact
        footer = home._footer
        assert footer.support is home._support_text
        assert footer.support.isVisibleTo(home)
        assert footer.creed.geometry().bottom() < footer.links.geometry().top()
        assert footer.creed.geometry().bottom() < footer.support.geometry().top()
        assert footer.links.geometry().right() < footer.support.geometry().left()
        assert abs(footer.links.geometry().center().y() - footer.support.geometry().center().y()) <= 1
        assert home._scroll.verticalScrollBar().maximum() == 0
        assert not home._identity.isAncestorOf(footer.support)
        assert [label for label in home.findChildren(QLabel)
                if label.text() == home_qt.SUPPORT_LINE] == [footer.support]
        assert {label: button.accessibleDescription() for label, button in home._links.items()} == {
            "Website and docs": "https://morneis.com/samsara/docs/",
            "GitHub": "https://github.com/Morne-Ingstar/Samsara",
            "Ko-fi": "https://ko-fi.com/morneingstar",
        }

        version, = win.findChildren(QLabel, "runningVersion")
        wordmark = win.findChild(QLabel, "hubWordmark")
        row = wordmark.parentWidget().layout().itemAt(2).layout()
        assert [row.itemAt(i).widget() for i in range(row.count())] == [wordmark, version]
        assert version.text() == __version__
        assert version.geometry().left() > wordmark.geometry().right()
        assert version.y() == wordmark.y()
    finally:
        win.close()
        win.deleteLater()
        settle(qapp)


def test_shown_examples_resolve_to_default_catalog_entries(qapp):
    win, _ = host(qapp, width=1080, height=740)
    try:
        records = command_catalog.load_catalog_json()
        canonical_ids = {
            command_catalog.canonical_phrase(record): record["canonical_id"]
            for record in records
        }
        strip = win._example_strip
        assert strip.phrases == list(main_window_qt.HOME_COMMAND_EXAMPLES)
        assert [canonical_ids[phrase] for phrase in strip.phrases] == [
            "core_utils.what_can_i_say",
            "show_numbers.show_numbers",
            "scroll.scroll_down",
            "builtin.switch_window",
            "builtin.open_settings",
        ]
        for phrase in strip.phrases:
            assert strip.phrase == phrase
            strip.next()
        assert strip.phrase == strip.phrases[0]
    finally:
        win.close()
        win.deleteLater()
        settle(qapp)


def test_dictionary_button_uses_the_book(qapp):
    win, _ = host(qapp)
    try:
        assert home_qt.ICON_GLYPHS["dictionary"] == "\U0001f4d8"
        button = win._nav_btns["Dictionary"]
        expected = home_qt.glyph_icon("dictionary", theme.TEXT_SECONDARY, main_window_qt.NAV_ICON_PX)
        actual = button.icon().pixmap(button.iconSize()).toImage()
        assert actual == expected.pixmap(button.iconSize()).toImage()
        assert any(actual.pixelColor(x, y).alpha()
                   for x in range(actual.width()) for y in range(actual.height()))
    finally:
        win.close()
        win.deleteLater()
        settle(qapp)
