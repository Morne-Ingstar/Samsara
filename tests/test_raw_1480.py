"""Hands-free mode Settings, saved bindings, and visible voice controls."""

from copy import deepcopy

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from samsara import button_voice_reference, help_terms
from samsara.help_search import search
from samsara.ui.button_voice_qt import VisibleActions
from tests.test_dictation_page_1076 import defaults, settings
from tests.test_shortcuts_help_order_1075 import window


def test_hands_free_rows_and_search(window):
    window.show_tab("Shortcuts")
    shortcut = window._rows_by_widget["cmd_tab_button"]
    assert shortcut is window._rows_by_widget["cmd_mode"]
    assert shortcut.heading.text() == "Hands-free mode"
    assert shortcut.config_keys == ("command_mode.button", "command_mode.mode")
    assert "key or mouse button" in shortcut.detail.text()
    assert "Hold listens for commands while pressed." in shortcut.detail.text()
    assert "Toggle starts or stops dictation and commands" in shortcut.detail.text()
    assert "session button" not in shortcut.help_data["why"].casefold()

    picker = window._widgets["cmd_tab_button"]
    behavior = window._widgets["cmd_mode"].parentWidget()
    assert picker.accessibleName() == "Hands-free mode shortcut"
    assert behavior.accessibleName() == "Hands-free mode behavior"
    assert all("Hands-free mode behavior" in button.accessibleDescription()
               for button in behavior.buttons)

    window.show_tab("Dictation")
    switch = window._rows_by_widget["cmd_tab_enabled"]
    assert switch.heading.text() == "Hands-free mode"
    assert switch.config_keys == ("command_mode.enabled",)
    assert "Shortcuts" in switch.detail.text()
    assert window._widgets["cmd_tab_enabled"].accessibleName() == "Hands-free mode"

    window._search_edit.setText("hands-free mode")
    window._apply_search_filter()
    assert window._stack.currentWidget() is window._pages["Dictation"]
    assert not switch.isHidden() and not shortcut.isHidden()
    window.show_tab("Shortcuts")
    assert shortcut.isVisible()


def test_hands_free_binding_round_trip(settings, monkeypatch):
    monkeypatch.setattr("samsara.ui.window_activation.surface_requested", lambda win: win.show())
    config = defaults()
    config["command_mode"].update(button="mouse5", mode="hold", enabled=False)
    open_window, read_saved_config = settings
    window = open_window(config)
    window.show_tab("Shortcuts")
    picker = window._widgets["cmd_tab_button"]
    mode = window._widgets["cmd_mode"]
    assert picker.combo == "mouse5"
    assert mode.currentText() == "hold"
    before = deepcopy(window.app.config)

    QTest.keyClick(picker, Qt.Key.Key_Space)
    assert picker._capturing
    QTest.keyClick(picker, Qt.Key.Key_F8)
    assert picker.combo == "mouse5"
    assert "Dismiss alarm" in picker.accessibleDescription()
    QTest.keyClick(picker, Qt.Key.Key_Space)
    QTest.keyClick(picker, Qt.Key.Key_F9)
    assert picker.combo == "f9"
    mode.parentWidget().buttons[1].click()
    window.show_tab("Dictation")
    window._widgets["cmd_tab_enabled"].click()
    assert window.app.config == before

    window._apply_button.click()
    saved = read_saved_config()
    assert {key: saved["command_mode"][key] for key in ("button", "mode", "enabled")} == {
        "button": "f9", "mode": "toggle", "enabled": True,
    }
    window.hide()
    reopened = open_window(saved)
    assert reopened._widgets["cmd_tab_enabled"].isChecked()
    reopened.show_tab("Shortcuts")
    assert reopened._widgets["cmd_tab_button"].combo == "f9"
    assert reopened._widgets["cmd_mode"].currentText() == "toggle"


def test_both_spoken_names_click_only_the_visible_switch(window, qapp):
    window.show_tab("Dictation")
    row = window._rows_by_widget["cmd_tab_enabled"]
    window._pages["Dictation"].ensureWidgetVisible(row)
    qapp.processEvents()
    switch = window._widgets["cmd_tab_enabled"]
    before = switch.isChecked()
    actions = VisibleActions(qapp, lambda callback: callback())
    try:
        assert actions.dispatch("click hands-free mode")
        assert switch.isChecked() is not before
        assert actions.dispatch("click session button")
        assert switch.isChecked() is before
        assert not actions.dispatch("hands-free mode")
        window.show_tab("Shortcuts")
        actions.refresh()
        assert not actions.dispatch("click session button")
    finally:
        actions.timer.stop()


def test_help_search_and_voice_reference_use_the_new_name():
    body = help_terms.explanation("hands-free").body
    assert "without holding a key" in body
    assert "Hands-free mode in Settings > Dictation" in body
    assert "Settings > Shortcuts" in body
    assert search("hands-free mode")[0].entry.id == "hands-free"
    assert "Hands-free mode" in button_voice_reference.CONTROL_LABELS
    assert "Session button" not in button_voice_reference.CONTROL_LABELS
