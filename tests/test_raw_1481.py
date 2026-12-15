"""Shared Settings help dismisses without taking over the surrounding controls."""
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QLineEdit, QMenu, QPushButton, QVBoxLayout
from shiboken6 import isValid

from samsara.ui.settings.presentation import SettingRow


@pytest.fixture
def settings(qapp):
    window = QDialog()
    layout = QVBoxLayout(window)
    help_data = {"why": "An explanation of this setting.", "docs": "https://example.invalid/help"}
    rows = []
    for title in ("First setting", "Second setting"):
        row = SettingRow(title, "Edit this setting.", [QLineEdit()], help_data)
        layout.addWidget(row)
        rows.append(row)
    layout.addStretch()
    editor = QLineEdit()
    layout.addWidget(editor)
    # Settings search already owns a WidgetShortcut that clears its contents.
    clear = QShortcut(QKeySequence(Qt.Key.Key_Escape), editor)
    clear.setContext(Qt.ShortcutContext.WidgetShortcut)
    clear.activated.connect(editor.clear)
    button = QPushButton("Other action")
    layout.addWidget(button)
    window.resize(850, 540)
    window.show()
    window.activateWindow()
    qapp.processEvents()
    yield window, *rows, editor, button
    if isValid(window):
        window.hide()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_outside_click_reaches_the_edit_and_other_action(settings):
    window, first, _, editor, button = settings
    editor.setText("unsaved value")
    clicks = []
    button.clicked.connect(lambda: clicks.append(True))
    QTest.mouseClick(first.help, Qt.MouseButton.LeftButton)
    assert first.help_panel.isVisible()

    target = editor.mapTo(window, editor.rect().center())
    QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton, pos=target)
    assert first.help_panel.isHidden()
    assert editor.hasFocus()
    assert editor.text() == "unsaved value"

    first.help.click()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert first.help_panel.isHidden()
    assert clicks == [True]
    assert window.isVisible()


def test_escape_dismisses_before_other_shortcuts_or_dialog_close(settings):
    window, first, _, editor, _ = settings
    editor.setText("unsaved value")
    first.help.click()
    editor.setFocus()
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    assert first.help_panel.isHidden()
    assert first.help.hasFocus()
    assert editor.text() == "unsaved value"
    assert window.isVisible()

    editor.setFocus()
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    assert editor.text() == ""
    assert window.isVisible()

    first.help.click()
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert first.help_panel.isHidden()
    assert first.help.hasFocus()
    assert window.isVisible()


def test_inside_link_explicit_close_and_switching_cards(settings):
    _, first, second, _, _ = settings
    first.help.setFocus()
    QTest.keyClick(first.help, Qt.Key.Key_Space)
    assert first.help_panel.isVisible()
    QTest.mouseClick(first.help_copy, Qt.MouseButton.LeftButton)
    assert first.help_panel.isVisible()

    opened = []
    assert first.help_link.openExternalLinks()
    first.help_link.setOpenExternalLinks(False)
    first.help_link.linkActivated.connect(opened.append)
    QTest.mouseClick(first.help_link, Qt.MouseButton.LeftButton,
                     pos=QPoint(45, first.help_link.height() // 2))
    assert opened == [first.help_data["docs"]]
    assert first.help_panel.isVisible()

    QTest.mouseClick(second.help, Qt.MouseButton.LeftButton)
    assert first.help_panel.isHidden()
    assert second.help_panel.isVisible()
    close = second.help_panel.findChild(QPushButton)
    QTest.mouseClick(close, Qt.MouseButton.LeftButton)
    assert second.help_panel.isHidden()
    assert second.help.hasFocus()

    QTest.keyClick(second.help, Qt.Key.Key_Return)
    assert second.help_panel.isVisible()
    QTest.keyClick(second.help_link, Qt.Key.Key_Escape)
    assert second.help_panel.isHidden()
    assert second.help.hasFocus()


def test_popup_keeps_its_escape_and_receives_outside_click(settings, qapp):
    window, first, _, _, button = settings
    menu = QMenu(button)
    action = menu.addAction("Choose item")
    selected = []
    action.triggered.connect(lambda: selected.append(True))
    position = button.mapToGlobal(button.rect().topLeft())
    first.help.click()
    menu.popup(position)
    qapp.processEvents()
    assert qapp.activePopupWidget() is menu
    QTest.keyClick(menu, Qt.Key.Key_Escape)
    assert menu.isHidden()
    assert first.help_panel.isVisible()

    menu.popup(position)
    qapp.processEvents()
    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    assert selected == [True]
    assert menu.isHidden()
    assert first.help_panel.isHidden()
    assert window.isVisible()


def test_hide_reopen_and_teardown_clear_active_help(settings, qapp):
    window, first, second, _, _ = settings
    first.help.click()
    first.hide()
    assert first.help_panel.isHidden()
    first.show()
    first.help.click()
    window.hide()
    window.show()
    qapp.processEvents()
    assert first.help_panel.isHidden()

    first.help.click()
    panel = first.help_panel
    first.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not isValid(panel)
    second.help.click()
    assert second.help_panel.isVisible()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not isValid(window)
