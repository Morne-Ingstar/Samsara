"""Audio Settings order, microphone entry points and staged controls."""

from unittest.mock import Mock

from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox, QMessageBox, QPushButton

from plugins.commands.mic_score_voice import check_my_mic
from samsara.ui.settings.calm_layout import GroupHeading
from samsara.ui.settings.presentation import SettingRow
from tests.test_settings_apply_close_1078 import saves, window  # pytest fixtures


def _titles(layout):
    return [
        row.title for index in range(layout.count())
        if isinstance(row := layout.itemAt(index).widget(), SettingRow)
    ]


def test_audio_places_voice_controls_before_sound_tuning(window):
    window.show_tab("Audio")
    page = window._pages["Audio"]
    assert _titles(page.base) == [
        "Microphone", "Output device", "Voice feedback", "Voice", "Speech speed",
        "Speech volume", "Speech engine", "Ava captions", "Mute Ava's voice",
        "Feedback sounds", "Sound volume", "Sound theme", "While recording",
    ]
    assert not page.advanced.toggle.isChecked()
    page.advanced.reveal()
    assert _titles(page.advanced.rows) == [
        "Session-end sound", "Speech during feedback", "Spoken reply limit", "Ducked volume",
        "Hands-free playback reduction", "Hands-free capture volume",
    ]
    voice_groups = [group for group in page.findChildren(GroupHeading) if group.text() == "Voice"]
    assert {tuple(row.title for row in group.rows) for group in voice_groups} == {
        ("Speech engine", "Ava captions", "Mute Ava's voice"),
        ("Speech during feedback", "Spoken reply limit"),
    }
    assert window._rows_by_widget["cmd_tts_char_limit"].description == (
        "Limit spoken command acknowledgements. For AI app replies, see Integrations > Spoken replies."
    )


def test_microphone_check_and_score_have_distinct_keyboard_and_voice_targets(
    window, qapp, monkeypatch,
):
    check = Mock()
    score = Mock()
    monkeypatch.setattr("samsara.ui.mic_check_qt.open_mic_check", check)
    monkeypatch.setattr("samsara.ui.mic_score_qt.open_mic_score", score)
    window.show_tab("Audio")
    page = window._pages["Audio"]
    row = page.findChild(SettingRow, "microphoneSetupGuide")
    assert "General > Microphone" in page.subtitle.text()
    assert not row.findChildren(QComboBox)
    check_button, score_button = row.findChildren(QPushButton)
    for button, name in ((check_button, "Check mic"), (score_button, "Mic score")):
        interface = QAccessible.queryAccessibleInterface(button)
        assert interface.text(QAccessible.Text.Name) == name

    qapp.processEvents()
    check_button.setFocus()
    QTest.keyClick(check_button, Qt.Key.Key_Space)
    QTest.keyClick(check_button, Qt.Key.Key_Tab)
    assert score_button.hasFocus()
    QTest.keyClick(score_button, Qt.Key.Key_Space)
    score.assert_called_once_with(window.app)
    check.assert_called_once_with(window.app)
    assert check_my_mic(window.app)
    assert check.call_count == 2


def test_search_keeps_the_single_picker_and_speech_volume_destinations(window):
    window.show_tab("Audio")
    window._search_edit.setText("Microphone")
    window._apply_search_filter()
    mic_row = window._rows_by_widget["mic_combo"]
    assert window._stack.currentWidget() is window._pages["General"]
    assert mic_row.isVisible()
    assert window._widgets["mic_combo"].currentText() == "System default"
    assert "audio_mic_combo" not in window._widgets

    window._search_edit.setText("Speech volume")
    window._apply_search_filter()
    volume_row = window._rows_by_widget["tts_volume_slider"]
    assert window._stack.currentWidget() is window._pages["Audio"]
    assert volume_row.isVisible()
    assert volume_row.disclosure is None


def test_audio_apply_then_discard_keeps_last_saved_speech_volume(window, saves):
    window.show_tab("Audio")
    volume = window._widgets["tts_volume_slider"]
    original = window.app.config["tts"]["volume"]
    volume.setValue(37)
    assert window.app.config["tts"]["volume"] == original
    saves.assert_not_called()

    window._apply_button.click()
    saves.assert_called_once_with()
    assert window.app.config["tts"]["volume"] == 0.37
    assert window._stack.currentWidget() is window._pages["Audio"]

    volume.setValue(54)
    window._close_button.click()
    dialog = window.findChild(QMessageBox)
    next(button for button in dialog.buttons() if button.text() == "Discard changes").click()
    window.show_tab("Audio")
    assert window._widgets["tts_volume_slider"].value() == 37
    assert window.app.config["tts"]["volume"] == 0.37
    saves.assert_called_once_with()
