"""Live interface size through the real Settings window."""

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QFont, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QLineEdit, QMessageBox, QStyle, QStyleOptionComboBox

from samsara.commands import CommandExecutor
from samsara.command_registry import DispatchState
from samsara.ui import qt_runtime, theme
from samsara.ui.interface_scale_qt import install_interface_zoom
from samsara.ui.settings.calm_controls import SegmentedChoice
from samsara.ui_scale import runtime_ui_scale
from tests.test_friendlier_settings_595 import window
from tests.test_settings_apply_close_1078 import saves


CTRL = Qt.KeyboardModifier.ControlModifier


@pytest.fixture(autouse=True)
def reset_runtime_zoom(qapp):
    yield
    if hasattr(qapp, '_interface_zoom_input'):
        zoom = qapp._interface_zoom_input
        qapp.removeEventFilter(zoom)
        del qapp._interface_zoom_input
        zoom.deleteLater()
    theme.apply_interface_scale(1.0)


def choose_size(window, label):
    combo = window._widgets['ui_scale_combo']
    combo.setCurrentText(label)
    combo.activated.emit(combo.currentIndex())


def test_130_scales_the_open_window_and_survives_reopen(window, saves, qapp):
    page = window._stack.currentWidget()
    size = page.heading.fontMetrics().height()
    combo = window._widgets['ui_scale_combo']
    control_height = combo.height()

    assert combo.accessibleName() == 'Interface size'
    rows = window._rows_by_widget
    mic, language, scale = (rows[key] for key in ('mic_combo', 'lang_combo', 'ui_scale_combo'))
    assert mic.y() < language.y() < scale.y()
    assert window._stack.y() == window._sidebar_panel.y()

    QTest.keyClick(combo, Qt.Key.Key_End)
    qapp.processEvents()
    assert window.isVisible() and window._stack.currentWidget() is page
    assert window.app.config['ui_scale'] == 1.30
    saves.assert_called_once_with()
    zoomed_height = page.heading.fontMetrics().height()
    assert zoomed_height > size
    assert combo.height() > control_height

    window.close()
    assert not window.isVisible()
    window.show_tab('General')
    qapp.processEvents()
    reopened = window._stack.currentWidget()
    assert {'General'} == set(window._pages)
    assert reopened.heading.fontMetrics().height() == zoomed_height
    assert window._widgets['ui_scale_combo'].currentText() == 'Extra large (130%)'

    window.show_tab('Audio')
    qapp.processEvents()
    lazy_title = window._stack.currentWidget().heading
    assert lazy_title.fontMetrics().height() == zoomed_height
    window.show_tab('General')
    choose_size(window, 'Standard (100%)')
    qapp.processEvents()
    assert window.app.config['ui_scale'] == 1.0
    assert reopened.heading.fontMetrics().height() == lazy_title.fontMetrics().height() == size
    assert window._widgets['ui_scale_combo'].height() == control_height


def test_dropdown_saves_only_size_and_keeps_other_edits_pending(window, saves):
    original = window.app.config['hints_enabled']
    hints = window._widgets['hints_enabled']
    hints.toggle()
    choose_size(window, 'Extra large (130%)')
    assert window.app.config['hints_enabled'] is original
    assert hints.isChecked() is not original
    saves.assert_called_once_with()

    window.close()
    dialog = next(box for box in window.findChildren(QMessageBox) if box.isVisible())
    next(button for button in dialog.buttons() if button.text() == 'Discard changes').click()
    window.show_tab('General')
    assert window._widgets['hints_enabled'].isChecked() is original
    assert window._widgets['ui_scale_combo'].currentText() == 'Extra large (130%)'
    saves.assert_called_once_with()


def test_keyboard_shortcuts_zoom_from_another_qt_window(window, saves, qapp, monkeypatch, tmp_path):
    scheduled = []
    monkeypatch.setattr(qt_runtime, 'is_alive', lambda: True)
    monkeypatch.setattr(qt_runtime, 'post', scheduled.append)
    CommandExecutor(app=window.app, plugins_dir=tmp_path)
    assert len(scheduled) == 1
    scheduled[0]()

    other = QLineEdit()
    other.setText('Keep this text')
    other.show()
    other.activateWindow()
    qapp.processEvents()
    saved = []
    saves.side_effect = lambda: saved.append(window.app.config['ui_scale'])
    for key, expected in (
        (Qt.Key.Key_Equal, 1.15),
        (Qt.Key.Key_Equal, 1.30),
        (Qt.Key.Key_Equal, 1.30),
        (Qt.Key.Key_Minus, 1.15),
        (Qt.Key.Key_0, 1.0),
        (Qt.Key.Key_Minus, 1.0),
    ):
        QTest.keyClick(other, key, CTRL)
        assert window.app.config['ui_scale'] == expected
    assert saved == [1.15, 1.30, 1.15, 1.0]
    assert other.text() == 'Keep this text'
    assert window._widgets['ui_scale_combo'].currentText() == 'Standard (100%)'
    other.close()


def test_ctrl_wheel_zooms_only_in_settings(window, saves, qapp):
    install_interface_zoom(window.app)
    other = QLabel()

    def wheel(target, delta, modifiers=CTRL):
        point = QPointF(12, 12)
        event = QWheelEvent(
            point, target.mapToGlobal(point), QPoint(), QPoint(0, delta),
            Qt.MouseButton.NoButton, modifiers, Qt.ScrollPhase.NoScrollPhase, False,
        )
        qapp.sendEvent(target, event)

    wheel(other, 120)
    target = window._stack.currentWidget().viewport()
    wheel(target, 120, Qt.KeyboardModifier.NoModifier)
    wheel(target, 60)
    saves.assert_not_called()
    wheel(target, 60)
    assert window.app.config['ui_scale'] == 1.15
    wheel(target, 120)
    assert window.app.config['ui_scale'] == 1.30
    wheel(target, -240)
    assert window.app.config['ui_scale'] == 1.0
    assert saves.call_count == 3


def test_failed_selection_restores_the_saved_size_and_can_retry(window, saves, monkeypatch):
    before = window.app.config.copy()
    saves.side_effect = OSError('test save failure')
    errors = []
    monkeypatch.setattr(window, '_show_settings_save_error', lambda: errors.append(True))
    choose_size(window, 'Extra large (130%)')

    assert window.app.config == before
    assert window._widgets['ui_scale_combo'].currentText() == 'Standard (100%)'
    assert theme.interface_scale_factor() == 1.0
    assert errors == [True]

    saves.side_effect = None
    choose_size(window, 'Extra large (130%)')
    assert window.app.config['ui_scale'] == 1.30
    assert theme.interface_scale_factor() == 1.30


def test_small_window_can_scroll_to_the_complete_size_control(window, saves, qapp):
    window.resize(window.minimumSize())
    sidebar_row_height = window._sidebar.sizeHintForRow(0)
    choose_size(window, 'Extra large (130%)')
    qapp.processEvents()
    assert window.screen().availableGeometry().contains(window.frameGeometry())
    assert window._sidebar.sizeHintForRow(0) > sidebar_row_height
    search = window._search_edit
    assert search.fontMetrics().horizontalAdvance(search.placeholderText()) < search.contentsRect().width()
    for widget in (window._apply_button, window._close_button):
        assert widget.visibleRegion().boundingRect().size() == widget.rect().size()
    page = window._stack.currentWidget()
    assert page.verticalScrollBar().maximum() > 0
    combo = window._widgets['ui_scale_combo']
    page.ensureWidgetVisible(combo)
    qapp.processEvents()
    assert combo.visibleRegion().boundingRect().size() == combo.rect().size()
    assert combo.width() < page.viewport().width()
    for choice in (combo, window._widgets['mic_combo'], window._widgets['adv_indicator_pos']):
        option = QStyleOptionComboBox()
        choice.initStyleOption(option)
        field = choice.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option,
            QStyle.SubControl.SC_ComboBoxEditField, choice,
        )
        assert choice.fontMetrics().horizontalAdvance(choice.currentText()) <= field.width()

    segments = window._rows_by_widget['listening_display'].findChild(SegmentedChoice)
    for button in segments.buttons:
        text_width = button.fontMetrics().horizontalAdvance(button.text())
        assert text_width <= button.width() - 2 * button.horizontal_padding - button.check_slot



def test_early_130_needs_only_a_relative_runtime_change(monkeypatch, qapp):
    from samsara import ui_scale

    monkeypatch.setattr(ui_scale, '_EARLY_UI_SCALE', 1.30)
    base = qapp.font().pointSizeF()
    label = QLabel('Explicit font')
    font = QFont('Segoe UI')
    font.setPixelSize(20)
    label.setFont(font)
    assert runtime_ui_scale(1.30) == 1.0
    theme.apply_interface_scale(1.30)
    assert qapp.font().pointSizeF() == base
    theme.apply_interface_scale(1.0)
    assert qapp.font().pointSizeF() == pytest.approx(base / 1.30, abs=0.05)
    assert label.font().pixelSize() == round(20 / 1.30)
    theme.apply_interface_scale(1.30)
    assert label.font().pixelSize() == 20


def test_voice_zoom_uses_canonical_policy_and_qt_queue(window, saves, tmp_path, monkeypatch):
    from samsara import execution_policy

    executor = CommandExecutor(app=window.app, plugins_dir=tmp_path)
    window.app.command_executor = executor
    window.app.command_matching_enabled = True
    scheduled = []
    monkeypatch.setattr(qt_runtime, 'is_alive', lambda: True)
    monkeypatch.setattr(qt_runtime, 'post', scheduled.append)
    invocations = []
    authorize = execution_policy.authorize

    def record(invocation, **kwargs):
        invocations.append(invocation)
        return authorize(invocation, **kwargs)

    monkeypatch.setattr(execution_policy, 'authorize', record)
    # A Jarvis wake prefix enters the forced command lane with its payload.
    for phrase, forced, canonical in (
        ('Zoom in.', True, 'make the text bigger'),
        ('make the text bigger', False, 'make the text bigger'),
        ('Zoom out.', True, 'make the text smaller'),
        ('make the text smaller', False, 'make the text smaller'),
    ):
        outcome = executor.process_text(phrase, force_commands=forced)
        assert outcome.state is DispatchState.QUEUED
        assert invocations[-1].command_id == canonical
    for callback, expected in zip(scheduled, (1.15, 1.30, 1.15, 1.0), strict=True):
        callback()
        assert window.app.config['ui_scale'] == expected
    assert saves.call_count == 4
    assert executor.commands['zoom in']['pack'] == 'accessibility'
    assert executor.process_text('make the text bigger in the browser').state is DispatchState.MISS
