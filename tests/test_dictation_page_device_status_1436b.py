import threading
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPushButton

from tests._theme_stub_app import StubApp


@pytest.fixture
def open_dictation(qapp, monkeypatch):
    from samsara.ui import theme
    from samsara.ui.settings_qt import _SettingsWindow

    callbacks = []
    windows = []
    original_theme = theme.active_theme()
    monkeypatch.setattr("samsara.autostart.sync_run_entry", lambda *args, **kwargs: None)
    monkeypatch.setattr("samsara.ui.window_activation.surface_requested", lambda *_: None)
    monkeypatch.setattr("samsara.cuda_detect.request_cuda_status", callbacks.append)

    def open_page(preference="auto", device="cpu", model=None):
        app = StubApp({"device": preference})
        app.model = object() if model is None else model
        app.device_type = device
        window = _SettingsWindow(app)
        windows.append(window)
        window.show_tab("Dictation")
        window.resize(1100, 850)
        window.show()
        qapp.processEvents()
        model_row = window._rows_by_widget["model_combo"]
        return SimpleNamespace(
            window=window, app=app, callbacks=callbacks,
            status=model_row.findChild(QLabel, "speechDeviceStatus"),
            detail=model_row.findChild(QLabel, "speechDeviceDetail"),
            button=model_row.findChild(QPushButton, "getGpuSpeed"),
        )

    yield open_page
    for window in windows:
        window.hide()
        window.deleteLater()
    qapp.processEvents()
    theme.set_theme(original_theme, refresh=False)


def reply(view, pack):
    for callback in view.callbacks:
        callback(pack, "Technical details from the runtime probe")


def wait_for(predicate):
    for _ in range(100):
        if predicate():
            return
        QTest.qWait(10)
    assert predicate()


def test_cpu_without_nvidia(open_dictation, monkeypatch):
    monkeypatch.setattr("samsara.ui.first_run_qt.nvidia_gpu_present", lambda: False)
    view = open_dictation()
    reply(view, False)
    QTest.qWait(50)
    assert view.status.text() == "Speech runs on: CPU"
    assert view.detail.isHidden()
    assert view.button.isHidden()


def test_nvidia_button_lands_on_the_pack_after_catalog_load(open_dictation, monkeypatch):
    monkeypatch.setattr("samsara.ui.first_run_qt.nvidia_gpu_present", lambda: True)
    view = open_dictation()
    reply(view, False)
    wait_for(view.button.isVisible)
    assert "more accurate models" in view.detail.text()
    assert not view.window._pages["Dictation"].advanced.toggle.isChecked()
    components = view.window._components_page
    monkeypatch.setattr(components, "_loader", lambda: pytest.fail("Unexpected catalog fetch"))

    view.button.click()
    assert view.window._stack.currentWidget() is view.window._tool_pages["Components"]
    wait_for(components._check_btn.hasFocus)
    assert components._manifest_generation == 0

    monkeypatch.setattr(components, "_gpu_probe", lambda: True)
    manifest = {"components": [{
        "id": "cuda-pack", "name": "CUDA pack", "kind": "acceleration",
        "requires": ["nvidia_gpu"], "available": True, "install_dir": "_internal/ctranslate2",
    }]}
    components._finish_manifest_refresh(0, manifest, None)
    pack = components._rows["cuda-pack"]["get"]
    wait_for(pack.hasFocus)


def test_loaded_gpu_wins_over_saved_cpu(open_dictation, monkeypatch):
    from samsara.gpu_fallback import ResilientSpeechModel

    monkeypatch.setattr("samsara.ui.first_run_qt.nvidia_gpu_present", lambda: True)
    model = ResilientSpeechModel(None, object(), None, device="cuda")
    view = open_dictation(preference="cpu", device="cpu", model=model)
    reply(view, True)
    assert view.status.text() == "Speech runs on: NVIDIA GPU"
    assert view.detail.isHidden()
    assert view.button.isHidden()


def test_cpu_fallback_updates_while_settings_is_open(open_dictation, monkeypatch):
    from samsara.gpu_fallback import ResilientSpeechModel

    monkeypatch.setattr("samsara.ui.first_run_qt.nvidia_gpu_present", lambda: True)
    view = open_dictation(preference="cuda", device="cuda")
    assert view.status.text() == "Speech runs on: NVIDIA GPU"
    reply(view, False)
    view.app.model = ResilientSpeechModel(view.app, object(), None, device="cpu")
    view.status.parentWidget().findChild(QTimer).timeout.emit()
    wait_for(view.button.isVisible)
    assert view.status.text() == "Speech runs on: CPU"
    assert view.detail.text().startswith("Your NVIDIA GPU isn't being used because the GPU add-on")
    assert "CUDA" not in view.detail.text()


def test_cached_pack_status_does_not_make_hardware_probe_block_qt(open_dictation, monkeypatch):
    started = threading.Event()
    release = threading.Event()
    threads = []

    def hardware():
        threads.append(threading.get_ident())
        started.set()
        return release.wait(3)

    monkeypatch.setattr("samsara.ui.first_run_qt.nvidia_gpu_present", hardware)
    monkeypatch.setattr("samsara.cuda_detect.request_cuda_status", lambda callback: callback(False, ""))
    try:
        view = open_dictation()
        assert started.wait(1)
        assert len(threads) == 1 and threads[0] != threading.get_ident()
        assert view.status.text() == "Speech runs on: CPU"
        assert view.button.isHidden()
        release.set()
        wait_for(view.button.isVisible)
    finally:
        release.set()
