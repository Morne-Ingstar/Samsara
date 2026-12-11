import json
from pathlib import Path
from unittest.mock import Mock

import pytest

import samsara
from samsara import components
from samsara.runtime_manifest import OWW_MODEL_FILENAMES
from samsara.ui import first_run_qt as fq


def pack(cid, name, *, kind="feature", size=8 * 1024, requires=()):
    return {
        "id": cid,
        "name": name,
        "description": f"Purpose of {name}",
        "kind": kind,
        "source": "built",
        "available": True,
        "default": False,
        "filename": f"{cid}.zip",
        "install_dir": f"_internal/{cid}",
        "requires": list(requires),
        "url": f"https://example.invalid/{cid}.zip",
        "size_bytes": size,
        "sha256": "a" * 64,
        "min_disk_bytes": 2 * size,
    }


@pytest.fixture
def catalog(tmp_path):
    release = {
        "schema_version": 1,
        "app_version": samsara.__version__,
        "release_tag": f"v{samsara.__version__}",
        "components": [
            pack("cuda-pack", "NVIDIA CUDA acceleration", kind="acceleration", requires=("nvidia_gpu",)),
            pack("gesture-control", "Gesture control"),
            pack("wake-word-models", "Wake-word models", kind="model"),
        ],
    }
    (tmp_path / "components-catalog.json").write_text(json.dumps(release), encoding="utf-8")
    return dict(release, build_date="2026-12-10", git_sha="b" * 40)


@pytest.fixture
def open_components(qapp, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QWidget

    network = Mock(side_effect=AssertionError("Unexpected catalog request"))
    monkeypatch.setattr(components, "load_release_manifest", network)
    host = QWidget()

    def open_page(*, gpu=True, threaded=False):
        return fq.ComponentsPage(
            host, on_later=lambda: None, app_root=tmp_path,
            downloads_dir=tmp_path / "downloads", gpu_probe=lambda: gpu,
            include_installed=True, show_later=False, run_in_thread=threaded,
        )

    yield open_page, network
    host.close()


def test_bundled_packs_are_visible_on_open_without_network(catalog, open_components, tmp_path):
    from PySide6.QtWidgets import QLabel

    wake_pack = catalog["components"][2]
    models = tmp_path / wake_pack["install_dir"]
    models.mkdir(parents=True)
    for name in OWW_MODEL_FILENAMES:
        (models / name).write_bytes(b"synthetic model")

    open_page, network = open_components
    page = open_page()
    assert set(page._rows) == {"cuda-pack", "gesture-control", "wake-word-models"}
    assert page._rows["wake-word-models"]["get"].text() == "Installed"
    gesture = page._rows["gesture-control"]
    assert gesture["note"].text() == "Not installed"
    assert gesture["get"].text() == "Get Gesture control"
    texts = [label.text() for label in page.widget.findChildren(QLabel)]
    assert "Gesture control  (8.0 KB)" in texts
    assert fq.COMPONENT_BENEFITS["gesture-control"] in texts
    network.assert_not_called()


@pytest.mark.parametrize(("gpu", "detail", "enabled"), [
    (True, "Installing this pack makes dictation faster.", True),
    (False, "Requires an NVIDIA GPU.", False),
    (None, "Requires an NVIDIA GPU.", True),
])
def test_cuda_copy_and_action_follow_hardware(catalog, open_components, gpu, detail, enabled):
    open_page, network = open_components
    cuda = open_page(gpu=gpu)._rows["cuda-pack"]
    assert cuda["note"].text() == f"Not installed. {detail}"
    assert cuda["get"].isEnabled() is enabled
    network.assert_not_called()


def test_gpu_probe_runs_after_rows_are_built(catalog, open_components, qapp, monkeypatch):
    workers = []
    monkeypatch.setattr(fq.thread_registry, "spawn", lambda name, work, **_: workers.append((name, work)))
    open_page, network = open_components
    page = open_page(threaded=True)
    assert [name for name, _ in workers] == ["components.gpu"]
    assert "cuda-pack" in page._rows
    workers[0][1]()
    qapp.processEvents()
    assert "makes dictation faster" in page._rows["cuda-pack"]["note"].text()
    network.assert_not_called()


def test_check_refreshes_even_with_cache_and_preserves_rows_on_failure(
        catalog, open_components, tmp_path):
    cached = json.loads(json.dumps(catalog))
    cached["components"][1]["size_bytes"] = 4096
    fq._cache_manifest(cached, tmp_path / "downloads")
    open_page, network = open_components
    page = open_page()
    assert page._rows["gesture-control"]["component"]["size_bytes"] == 4096
    network.assert_not_called()

    network.side_effect = [catalog, OSError("offline")]
    page._check_btn.click()
    network.assert_called_once_with(samsara.__version__)
    assert page._rows["gesture-control"]["component"]["size_bytes"] == 8192
    assert open_page()._rows["gesture-control"]["component"]["size_bytes"] == 8192

    page._check_btn.click()
    assert network.call_count == 2
    assert "Couldn't refresh" in page._status.text()
    assert page._rows["gesture-control"]["get"].isEnabled()
    assert page._rows["gesture-control"]["component"]["size_bytes"] == 8192


@pytest.mark.parametrize("cache_type", ["corrupt", "wrong version"])
def test_bad_cache_falls_back_to_the_bundled_catalog(catalog, open_components, tmp_path, cache_type):
    cache = tmp_path / "downloads" / "manifest.json"
    cache.parent.mkdir()
    cache.write_text(
        "{broken" if cache_type == "corrupt" else json.dumps(dict(catalog, app_version="0.1")),
        encoding="utf-8",
    )
    open_page, network = open_components
    assert len(open_page().listed) == 3
    network.assert_not_called()


def test_unavailable_pack_stays_visible_without_an_install_action(catalog, open_components, tmp_path):
    cuda = catalog["components"][0]
    cuda.update(available=False, url=None, size_bytes=None, sha256=None, min_disk_bytes=None)
    fq._cache_manifest(catalog, tmp_path / "downloads")
    open_page, network = open_components
    page = open_page()
    assert page._rows["cuda-pack"]["get"].text() == "Download unavailable"
    page.start_fetch("cuda-pack")
    network.assert_not_called()


def test_get_starts_the_pack_download_without_refresh(catalog, open_components, monkeypatch):
    fetch = Mock()
    monkeypatch.setattr(fq, "fetch_and_install", fetch)
    open_page, network = open_components
    page = open_page()
    fetch.assert_not_called()
    page._rows["gesture-control"]["get"].click()
    fetch.assert_called_once()
    assert fetch.call_args.args[0]["url"] == "https://example.invalid/gesture-control.zip"
    assert isinstance(fetch.call_args.args[1], Path)
    assert page._rows["gesture-control"]["get"].text() == "Installed"
    assert page._check_btn.isEnabled()
    assert page._close_hooked is page.widget.window()
    network.assert_not_called()
