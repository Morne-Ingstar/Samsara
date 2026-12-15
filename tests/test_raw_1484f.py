"""Help Settings keeps local learning, troubleshooting and web actions distinct."""

from unittest.mock import Mock

from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QListWidget, QPushButton

from samsara import help_intents, help_search
from samsara.support_feedback import DOCUMENTATION_URL
from samsara.ui import qt_runtime, window_activation
from samsara.ui.settings.calm_layout import GroupHeading
from samsara.ui.settings.presentation import SettingRow
from tests.test_settings_apply_close_1078 import _choose, saves, window  # pytest fixtures


def test_help_puts_local_actions_first_and_groups_external_links(window):
    window.show_tab('Help')
    page = window._pages['Help']
    rows = window._rows_by_widget
    words = page.findChild(QLabel, 'featureWords')

    assert [row.widget_keys[0] for row in page.base_rows] == [
        'openOfflineManualButton', 'setupGuides', 'supportChoices',
        'openDocumentationButton', 'communityActions', 'backupChoices', 'checkForUpdatesButton',
    ]
    assert 0 <= page.base.indexOf(rows['setupGuides']) < page.base.indexOf(words)
    assert page.base.indexOf(words) < page.base.indexOf(rows['supportChoices'])
    groups = {group.text(): group for group in page.findChildren(GroupHeading)}
    assert [row.widget_keys[0] for row in groups['Online resources'].rows] == [
        'openDocumentationButton', 'communityActions',
    ]
    assert [row.widget_keys[0] for row in groups['Backup and updates'].rows] == [
        'backupChoices', 'checkForUpdatesButton',
    ]
    assert 'browser' in rows['openDocumentationButton'].description
    assert 'Quick Reference' in rows['setupGuides'].description
    assert 'Troubleshoot' in rows['supportChoices'].description


def test_help_search_lands_on_existing_rows_and_reveals_diagnostics(window, qapp):
    for query, key in (
        ('Offline manual', 'openOfflineManualButton'),
        ('Quick Reference', 'setupGuides'),
        ('Troubleshoot a problem', 'supportChoices'),
        ('Documentation', 'openDocumentationButton'),
        ('Stage timing', 'diagnostics_stage_timing'),
    ):
        window._search_edit.clear()
        window.show_tab('General')
        window._search_edit.setText(query)
        window._apply_search_filter()
        qapp.processEvents()
        page = window._pages['Help']
        assert window._stack.currentWidget() is page, query
        assert window._rows_by_widget[key].isVisible()
        groups = {group.text(): group for group in page.findChildren(GroupHeading)}
        assert groups['Online resources'].isVisible() == (key == 'openDocumentationButton')
        assert not groups['Backup and updates'].isVisible()
    assert page.advanced.toggle.isChecked()


def test_keyboard_and_voice_open_the_local_manual_without_a_browser(window, qapp, qt_widget_scope, monkeypatch):
    browser = Mock(return_value=True)
    monkeypatch.setattr(QDesktopServices, 'openUrl', browser)
    monkeypatch.setattr(qt_runtime, 'post', lambda callback: callback())
    monkeypatch.setattr(window_activation, 'surface_requested', lambda widget: widget.show())

    window.show_tab('Help')
    window.activateWindow()
    manual_button = window._widgets['openOfflineManualButton']
    guide_button = window._widgets['setupGuides']
    manual_button.setFocus()
    qapp.processEvents()
    QTest.keyClick(manual_button, Qt.Key.Key_Tab)
    assert guide_button.hasFocus()
    assert [action.text() for action in guide_button.menu().actions() if not action.isSeparator()] == [
        'Interactive tutorial', 'Microphone setup', 'Ava setup', 'Quick Reference', 'Offline explanations',
    ]
    QTest.keyClick(guide_button, Qt.Key.Key_Backtab)
    assert manual_button.hasFocus()
    QTest.keyClick(manual_button, Qt.Key.Key_Space)

    with qt_widget_scope(window.app._offline_manual) as manual:
        assert manual.isVisible()
        QTest.keyClick(manual, Qt.Key.Key_Escape)
        assert not manual.isVisible()
        phrase = 'I need help with dictating'
        intent = help_intents.match_help(phrase, command_mode=True)
        assert help_search.answer_request(window.app, help_intents.normalize(phrase), intent)
        assert manual.isVisible()
        assert manual.findChild(QListWidget, 'manualChapters').currentItem().text() == 'Dictation'
        browser.assert_not_called()
        manual.reject()

    docs_row = window._rows_by_widget['openDocumentationButton']
    docs_button = docs_row.findChild(QPushButton, 'openDocumentationButton')
    QTest.keyClick(docs_button, Qt.Key.Key_Space)
    assert browser.call_args.args[0].toString() == DOCUMENTATION_URL
    browser.assert_called_once()


def test_help_advanced_preserves_controls_and_apply_then_discard(window, saves):
    window.show_tab('Help')
    page = window._pages['Help']
    assert not page.advanced.toggle.isChecked()
    page.advanced.reveal()
    controls = [page.advanced.rows.itemAt(i).widget() for i in range(page.advanced.rows.count())]
    assert [row.config_keys for row in controls if isinstance(row, SettingRow)] == [
        ('diagnostics.stage_timing',), ('diagnostics.write_jsonl',), ('benchmark.collect_samples',),
    ]
    assert [button.text() for button in controls[1].findChildren(QPushButton)] == ['Open folder', 'Clear']

    update_checks = window._widgets['automatic_update_checks']
    stage_timing = window._widgets['diagnostics_stage_timing']
    update_checks.setChecked(True)
    stage_timing.setChecked(True)
    saves.assert_not_called()
    window._apply_button.click()
    saves.assert_called_once_with()
    assert window._stack.currentWidget() is page
    assert window.app.config['updates']['automatic_checks'] is True
    assert window.app.config['diagnostics']['stage_timing'] is True

    update_checks.setChecked(False)
    stage_timing.setChecked(False)
    window._close_button.click()
    _choose(window, 'Discard changes')
    window.show_tab('Help')
    assert window._widgets['automatic_update_checks'].isChecked()
    assert window._widgets['diagnostics_stage_timing'].isChecked()
    saves.assert_called_once_with()
