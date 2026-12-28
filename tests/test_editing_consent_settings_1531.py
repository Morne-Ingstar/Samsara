"""Ava Settings extends consent for the active editing destination."""
from copy import deepcopy

import pytest
from PySide6.QtWidgets import QDialog, QLabel, QPushButton

from samsara import ai_preferences as ai, ava_readiness
from samsara.ui import ava_consent_qt as consent
from samsara.ui.settings_qt import _SettingsWindow
from tests.test_ava_route_master_343 import _config
from tests.test_settings_pages import _StubApp


@pytest.fixture
def make_window(qapp, monkeypatch):
    from samsara import autostart, listening_display
    from samsara.ui import qt_runtime
    from samsara.ui.first_run_qt import ComponentsPage

    monkeypatch.setattr(autostart, 'sync_run_entry', lambda *a, **k: None)
    monkeypatch.setattr(ComponentsPage, 'refresh_async', lambda self: None)
    monkeypatch.setattr(ava_readiness, 'recheck_after_settings', lambda *a: None)
    monkeypatch.setattr(listening_display, 'run_display', lambda *a: None)
    monkeypatch.setattr(listening_display, 'request_restart_once', lambda *a: None)
    monkeypatch.setattr(qt_runtime, 'post', lambda *a: None)
    windows = []

    def make(policy='cloud', *, complete=False, credential=True, editing=True):
        cloud = policy == 'cloud'
        cfg = _config()
        cfg['cloud_llm'].update(enabled=cloud, model='deepseek-flash')
        cfg['ollama']['enabled'] = not cloud
        cfg['ava_command_session']['backend'] = 'cloud' if cloud else 'ollama'
        cfg['ava']['provider_policy'] = policy
        if not credential:
            cfg['cloud_llm']['api_key'] = ''
        cfg['ava_edit']['enabled'] = editing
        cfg['ava']['consent'] = consent.accepted_consent(
            cfg, cloud_enabled=cloud, features=('ava', 'editing') if complete else ('ava',))
        if cloud:
            cfg['ava']['consent']['memory_cloud_accepted'] = True
        window = _SettingsWindow(_StubApp(cfg))
        monkeypatch.setattr(window, '_replace_tts_runtime', lambda *a, **k: None)
        window.show_tab('Ava')
        windows.append(window)
        return window

    yield make
    for window in windows:
        window.hide()
        window.deleteLater()


def answer_dialog(monkeypatch, choice):
    dialogs = []

    def execute(dialog):
        labels = [label.text() for label in dialog.findChildren(QLabel)]
        buttons = {button.text(): button for button in dialog.findChildren(QPushButton)}
        dialogs.append((labels, list(buttons)))
        if choice == 'window close':
            dialog.close()
        elif choice == 'accept':
            next(button for name, button in buttons.items() if name.startswith('I understand')).click()
        else:
            buttons[choice].click()
        return dialog.result()

    monkeypatch.setattr(consent.AvaConsentDialog, 'exec', execute)
    return dialogs


@pytest.mark.parametrize('entry', ['review', 'apply', 'read'])
@pytest.mark.parametrize('policy', ['cloud', 'local'])
def test_approval_extends_saved_grant_without_changing_ava(make_window, monkeypatch, qapp, entry, policy):
    window = make_window(policy)
    cfg = window.app.config
    original = deepcopy(cfg)
    assert ai.runtime_state(cfg, 'editing').status == 'setup-pending'
    assert not window._widgets['ava_edit_approve'].isHidden()
    dialogs = answer_dialog(monkeypatch, 'accept')
    writes = []
    update = window.app.update_config

    def capture(changes, *args, **kwargs):
        update(changes, *args, **kwargs)
        writes.append(ai.runtime_state(cfg, 'ava').allowed)

    monkeypatch.setattr(window.app, 'update_config', capture)
    monkeypatch.setattr(window.app, 'save_config', lambda: writes.append(ai.runtime_state(cfg, 'ava').allowed))
    if entry == 'apply':
        assert window._apply()
    else:
        window._widgets['ava_edit_approve' if entry == 'review' else 'ava_consent_button'].click()
    labels, buttons = dialogs.pop()
    sentence = ('Voice editing also sends the text being edited to DeepSeek.' if policy == 'cloud'
                else 'Voice editing keeps the text being edited on this PC.')
    assert any(sentence in text for text in labels)
    assert 'I understand, allow voice editing' in buttons
    assert not dialogs
    assert cfg['ava']['consent']['features'] == ['ava', 'editing']
    assert ai.runtime_state(cfg, 'editing').allowed
    assert writes and all(writes)
    assert cfg['ava']['provider_policy'] == original['ava']['provider_policy']
    for field in ('provider', 'api_key', 'model'):
        assert cfg['cloud_llm'][field] == original['cloud_llm'][field]
    if policy == 'cloud':
        assert cfg['ava']['consent']['memory_cloud_accepted']
    qapp.processEvents()
    assert window._widgets['ava_edit_approve'].isHidden()


@pytest.mark.parametrize('choice', ['Not now', 'window close'])
def test_decline_leaves_grant_and_editing_switch_and_applies_other_fields(make_window, monkeypatch, choice):
    window = make_window()
    cfg = window.app.config
    grant = deepcopy(cfg['ava']['consent'])
    dialogs = answer_dialog(monkeypatch, choice)
    window._widgets['ava_edit_approve'].click()
    assert len(dialogs) == 1 and cfg['ava']['consent'] == grant
    window._widgets['ava_edit_timeout'].setValue(42)
    assert window._apply()
    assert cfg['ava_edit']['timeout_seconds'] == 42
    assert cfg['ava_edit']['enabled']
    assert cfg['ava']['consent'] == grant
    assert not ai.runtime_state(cfg, 'editing').allowed


def test_complete_grant_replays_read_only_and_apply_does_not_prompt(make_window, monkeypatch):
    window = make_window(complete=True)
    dialogs = answer_dialog(monkeypatch, 'Close')
    assert window._widgets['ava_edit_approve'].isHidden()
    assert window._apply()
    assert not dialogs
    window._widgets['ava_consent_button'].click()
    assert [buttons for _, buttons in dialogs] == [['Close']]


def test_provider_change_requires_explicit_editing_grant_and_keeps_other_grants(make_window, monkeypatch):
    window = make_window(complete=True)
    cfg = window.app.config
    original = deepcopy(cfg['ava']['consent'])
    combo = window._widgets['cloud_provider']
    answer_dialog(monkeypatch, 'Not now')
    combo.setCurrentText('OpenAI')
    assert combo.currentText() == 'DeepSeek (default)'
    assert cfg['ava']['consent'] == original
    dialogs = answer_dialog(monkeypatch, 'accept')
    combo.setCurrentText('OpenAI')
    record = cfg['ava']['consent']
    provider = ai.provider_for(cfg, 'cloud')
    assert len(dialogs) == 1
    assert any('Voice editing also sends the text being edited to OpenAI.' in text for text in dialogs[0][0])
    assert provider.identity == 'openai'
    assert ai.consent_covers(record, features=('ava', 'editing'), provider=provider, cloud=True)
    assert original in record['previous_grants']


def test_changing_route_also_requests_enabled_editing(make_window, monkeypatch):
    window = make_window('local', complete=True)
    dialogs = answer_dialog(monkeypatch, 'accept')
    route = window._widgets['providerRoute']
    route.setCurrentIndex(route.findData('cloud'))
    cfg = window.app.config
    assert cfg['ava']['provider_policy'] == 'cloud'
    assert ai.runtime_state(cfg, 'editing').allowed
    assert len(dialogs) == 1
    assert any('Voice editing also sends the text being edited to DeepSeek.' in text
               for text in dialogs[0][0])


def test_toggling_editing_on_prompts_on_apply_without_granting_on_toggle(make_window, monkeypatch, qapp):
    window = make_window()
    switch = window._widgets['ava_edit_enabled']
    switch.click()
    assert window._widgets['ava_edit_approve'].isHidden()
    switch.click()
    assert not window._widgets['ava_edit_approve'].isHidden()
    assert window.app.config['ava']['consent']['features'] == ['ava']
    dialogs = answer_dialog(monkeypatch, 'accept')
    assert window._apply()
    qapp.processEvents()
    assert len(dialogs) == 1
    assert ai.runtime_state(window.app.config, 'editing').allowed


@pytest.mark.parametrize('setup', [{'credential': False}, {'editing': False}])
def test_apply_skips_consent_until_editing_is_on_and_cloud_has_a_key(make_window, monkeypatch, setup):
    window = make_window(**setup)
    cfg = window.app.config
    grant = deepcopy(cfg['ava']['consent'])
    dialogs = answer_dialog(monkeypatch, 'Not now')
    window._widgets['ava_edit_timeout'].setValue(42)

    assert window._apply()
    assert not dialogs
    assert cfg['ava']['consent'] == grant
    assert cfg['ava_edit']['timeout_seconds'] == 42
