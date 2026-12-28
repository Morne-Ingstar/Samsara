"""Exercise the visible guide while slow Ollama checks are in flight."""
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest

from samsara import ai_preferences
from samsara.ui import ava_guide_qt as guide


INTERVAL = 50


@pytest.fixture
def window(qapp, monkeypatch, tmp_path):
    monkeypatch.setenv('SAMSARA_HOME_DIR', str(tmp_path))
    monkeypatch.setattr(guide, '_OLLAMA_RECHECK_INTERVAL_MS', INTERVAL)
    monkeypatch.setattr(guide, '_ping_ollama', Mock(return_value=(True, ['qwen2.5:3b'])))
    monkeypatch.setattr(QDesktopServices, 'openUrl', Mock(return_value=True))
    config = {'cloud_llm': {'provider': 'deepseek', 'api_key': 'test-only'}}
    app = SimpleNamespace(config=config, update_config=lambda updates, **_: config.update(updates))
    view = guide._WizardWindow(app)
    view.show()
    qapp.processEvents()
    yield view
    view.close()


def advance_to_setup(window, route):
    window._next_btn.click()
    window._next_btn.click()
    (window._cloud_choice if route == 'cloud' else window._local_choice).click()
    window._next_btn.click()


def assert_navigation_live(window, *, back=True):
    assert window._pages[window._current_step].isEnabled()
    assert window._back_btn.isEnabled()
    assert window._back_btn.isVisible() == back
    assert window._skip_btn.isEnabled() and window._skip_btn.isVisible()


def test_download_then_back_twice_cancels_slow_rechecks(window, monkeypatch):
    probe_started = Event()
    release = Event()

    def slow_probe(**_):
        probe_started.set()
        release.wait(2)
        return True, ['late-model']

    probe = Mock(side_effect=slow_probe)
    monkeypatch.setattr(guide, '_ping_ollama', probe)
    advance_to_setup(window, 'local')
    window._download_ollama_btn.click()
    try:
        for _ in range(8):
            QTest.qWait(INTERVAL // 2)
            if probe_started.is_set():
                break
        assert probe_started.is_set()
        assert_navigation_live(window)
        assert window._ollama_check_btn.isEnabled()
        assert window._model_combo.isEnabled()
        QTest.qWait(3 * INTERVAL)
        probe.assert_called_once()
        window._back_btn.click()
        window._back_btn.click()
        assert window._current_step == window._STEP_CHECK
        assert not window._ollama_recheck_timer.isActive()
    finally:
        release.set()
        QTest.qWait(2 * INTERVAL)
    assert_navigation_live(window)
    probe.assert_called_once()
    assert window._model_combo.findText('late-model') == -1
    window._next_btn.click()
    window._next_btn.click()
    QTest.qWait(2 * INTERVAL)
    probe.assert_called_once()


@pytest.mark.parametrize('route', ['local', 'cloud'])
def test_every_page_forward_and_back(window, monkeypatch, route):
    from time import sleep

    visited = []

    def probe(**_):
        visited.append(window._current_step)
        sleep(INTERVAL * .8 / 1000)
        return len(visited) >= 2, ['qwen2.5:3b']

    monkeypatch.setattr(guide, '_ping_ollama', probe)
    monkeypatch.setattr(guide.hardware_check, 'measure_local', lambda _cfg: 20.0)
    monkeypatch.setattr(guide.cloud_llm, 'send', lambda *a, **k: 'ready')

    def wait_on(step):
        assert window._current_step == step
        for _ in range(8):
            assert_navigation_live(window, back=step != window._STEP_INTRO)
            QTest.qWait(INTERVAL // 4)

    wait_on(window._STEP_INTRO)
    window._next_btn.click()
    wait_on(window._STEP_CHECK)
    window._next_btn.click()
    wait_on(window._STEP_CHOOSE)
    (window._local_choice if route == 'local' else window._cloud_choice).click()
    window._next_btn.click()
    setup = window._STEP_OLLAMA if route == 'local' else window._STEP_CLOUD
    if route == 'local':
        window._download_ollama_btn.click()
        wait_on(setup)
    wait_on(setup)
    window._next_btn.click()
    wait_on(window._STEP_CONSENT)
    window._back_btn.click()
    wait_on(setup)
    window._next_btn.click()
    window._consent_check.click()
    window._next_btn.click()
    wait_on(window._STEP_TEST)
    window._test_btn.click()
    wait_on(window._STEP_TEST)
    window._next_btn.click()
    wait_on(window._STEP_DONE)
    for step in (window._STEP_TEST, setup, window._STEP_CHOOSE, window._STEP_CHECK, window._STEP_INTRO):
        window._back_btn.click()
        wait_on(step)
    assert visited == ([setup, setup] if route == 'local' else [])


def test_manual_check_only_disables_its_button_and_discards_result_on_back(window, monkeypatch):
    queued = []
    monkeypatch.setattr(guide.thread_registry, 'spawn', lambda _name, run, **_: queued.append(run))
    advance_to_setup(window, 'local')
    window._ollama_check_btn.click()
    assert len(queued) == 1
    assert not window._ollama_check_btn.isEnabled()
    assert_navigation_live(window)
    assert window._download_ollama_btn.isEnabled() and window._model_combo.isEnabled()
    window._back_btn.click()
    queued.pop()()
    assert_navigation_live(window)
    assert not window._ollama_running
    assert not window._test_status.text()


def test_background_result_preserves_selection_focus_and_test(window, monkeypatch):
    monkeypatch.setattr(guide.thread_registry, 'spawn', lambda _name, run, **_: run())
    advance_to_setup(window, 'local')
    window._model_combo.setCurrentText('mistral')
    window._model_combo.setFocus()
    window._tested = window._signature()
    window._test_status.setText('Test passed')
    window._download_ollama_btn.click()
    window._auto_recheck_ollama()
    assert window._model_combo.currentText() == 'mistral'
    assert window.focusWidget() is window._model_combo
    assert window._tested == window._signature()
    assert window._test_status.text() == 'Test passed'


def test_manual_check_waits_for_poll_and_probes_current_host(window, monkeypatch):
    queued = []
    monkeypatch.setattr(guide.thread_registry, 'spawn', lambda _name, run, **_: queued.append(run))
    probe = Mock(side_effect=[(True, ['qwen2.5:3b']), (False, [])])
    monkeypatch.setattr(guide, '_ping_ollama', probe)
    advance_to_setup(window, 'local')
    window._download_ollama_btn.click()
    window._auto_recheck_ollama()
    window._app.config['ollama'] = {'host': 'http://remote.example:11434'}
    window._ollama_check_btn.click()
    assert len(queued) == 1
    queued.pop()()
    probe.assert_called_once_with(host=guide._OLLAMA_URL)
    assert not window._ollama_running
    assert not window._ollama_check_btn.isEnabled()
    assert len(queued) == 1
    queued.pop()()
    assert probe.call_count == 2
    probe.assert_called_with(host='http://remote.example:11434')
    assert window._ollama_check_btn.isEnabled()
    assert window._ollama_status_lbl.text() == guide.COPY['ollama_missing']


def test_picker_key_check_disables_its_refresh_only(window, monkeypatch):
    queued = []
    monkeypatch.setattr(guide.thread_registry, 'spawn', lambda _name, run, **_: queued.append(run))
    monkeypatch.setattr(guide.cloud_llm, 'check_available', lambda _app: (True, 'ready'))
    monkeypatch.setattr(guide, '_load_models', lambda *a, **k: guide.openrouter_catalog.Catalogue())
    advance_to_setup(window, 'cloud')
    window._next_btn.click()
    window._consent_check.click()
    window._next_btn.click()
    window._back_btn.click()
    window._picker_btn.click()
    refresh = window._catalogue.refresh
    refresh.click()
    assert len(queued) == 1
    assert not refresh.isEnabled()
    assert window._key_btn.isEnabled() and window._api_key.isEnabled()
    assert_navigation_live(window)
    window._provider.setCurrentIndex(1)
    queued.pop()()
    assert window._accepted is None
    assert 'Settings changed' not in window._cloud_status.text()


@pytest.mark.parametrize('route', ['local', 'cloud'])
def test_finishing_keeps_existing_editing_permission(window, monkeypatch, route):
    monkeypatch.setattr(guide.thread_registry, 'spawn', lambda _name, run, **_: run())
    monkeypatch.setattr(guide.hardware_check, 'measure_local', lambda _cfg: 20.0)
    monkeypatch.setattr(guide.cloud_llm, 'send', lambda *a, **k: 'ready')
    cfg = window._app.config
    provider = ai_preferences.provider_for(cfg, route)
    cfg['ava'] = {'consent': ai_preferences.accept_consent(
        cfg, features=('ava', 'editing'), provider=provider, cloud=route == 'cloud')}
    advance_to_setup(window, route)
    if route == 'local':
        window._ollama_check_btn.click()
    window._next_btn.click()
    window._consent_check.click()
    window._next_btn.click()
    window._test_btn.click()
    window._next_btn.click()
    window._next_btn.click()
    assert not window.isVisible()
    assert ai_preferences.consent_covers(
        cfg['ava']['consent'], features=('ava', 'editing'), provider=provider, cloud=route == 'cloud')
