"""Release pack catalog and distribution layout with synthetic artifacts."""
import hashlib
import json
import zipfile
from pathlib import Path

from tools import gen_release_manifest as generator


ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.43.0"
TAG = f"v{VERSION}"


def _write_pack(directory, filename, member, content):
    path = directory / filename
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(member, content)
    return path


def _stage_new_packs(directory, monkeypatch, tag=TAG):
    model = b"synthetic model"
    monkeypatch.setattr(generator, "OWW_MODELS", {"wake.onnx": hashlib.sha256(model).hexdigest()})
    return {
        "wake-word-models": _write_pack(
            directory, f"Samsara-WakeWord-Models-{tag}.zip", "wake.onnx", model,
        ),
        "gesture-control": _write_pack(
            directory, f"Samsara-GestureControl-{tag}.zip", "gesture.bin", b"synthetic gesture pack",
        ),
    }


def test_catalog_cli_resolves_pack_metadata_before_app_artifacts(tmp_path, monkeypatch):
    packs = _stage_new_packs(tmp_path, monkeypatch)
    app = tmp_path / "dist" / "Samsara"
    app.mkdir(parents=True)
    output = app / generator.CATALOG_FILENAME
    arguments = ["--artifacts-dir", str(tmp_path), "--tag", TAG, "--app-version", VERSION,
                 "--catalog-output", str(output)]
    assert generator.main(arguments) == 0
    original = output.read_bytes()
    catalog = json.loads(original)
    assert set(catalog) == {"schema_version", "release_tag", "app_version", "components"}
    assert (catalog["schema_version"], catalog["release_tag"], catalog["app_version"]) == (1, TAG, VERSION)
    entries = {row["id"]: row for row in catalog["components"]}
    assert set(entries) == {*packs, "cuda-pack", "command-model"}
    for component_id, path in packs.items():
        row = entries[component_id]
        assert row["available"] is True
        assert row["name"] and row["description"] and "\n" not in row["description"]
        assert (row["release_tag"], row["filename"]) == ("addons", path.name)
        assert row["url"] == generator.asset_url(generator.DEFAULT_REPO, "addons", path.name)
        assert row["size_bytes"] == path.stat().st_size
        assert row["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    for component_id in ("cuda-pack", "command-model"):
        row = entries[component_id]
        assert row["available"] is False
        assert all(row[key] is None for key in ("release_tag", "url", "size_bytes", "sha256"))

    # Use the application tree as the common input selected by both packagers.
    portable = tmp_path / f"Samsara-Windows-{TAG}.zip"
    with zipfile.ZipFile(portable, "w") as archive:
        for path in app.iterdir():
            archive.write(path, path.name)
    with zipfile.ZipFile(portable) as archive:
        assert archive.read(generator.CATALOG_FILENAME) == original

    (tmp_path / f"SamsaraSetup-{VERSION}.exe").write_bytes(b"synthetic installer")
    assert generator.main(arguments) == 0
    assert output.read_bytes() == original


def test_catalog_reuses_approved_remote_packs_and_prefers_new_builds(tmp_path, monkeypatch):
    prior = tmp_path / "prior"
    prior.mkdir()
    old_tag = "v0.42.3"
    old_packs = _stage_new_packs(prior, monkeypatch, tag=old_tag)
    _write_pack(prior, f"Samsara-Windows-{old_tag}.zip", "Samsara.exe", b"old build")
    approved = generator.build_manifest(
        artifacts_dir=prior, tag=old_tag, repo=generator.DEFAULT_REPO, app_version="0.42.3",
        git_sha="a" * 40, build_date="2026-01-01T00:00:00Z",
    )
    new_gesture = _write_pack(
        tmp_path, f"Samsara-GestureControl-{TAG}.zip", "gesture.bin", b"new gesture pack",
    )
    catalog = generator.build_components_catalog(
        artifacts_dir=tmp_path, tag=TAG, repo=generator.DEFAULT_REPO,
        app_version=VERSION, reuse_manifest=approved,
    )
    entries = {row["id"]: row for row in catalog["components"]}
    wake = entries["wake-word-models"]
    assert wake["release_tag"] == "addons"
    assert wake["filename"] == old_packs["wake-word-models"].name
    assert wake["sha256"] == hashlib.sha256(old_packs["wake-word-models"].read_bytes()).hexdigest()
    assert entries["gesture-control"]["filename"] == new_gesture.name
    assert entries["gesture-control"]["sha256"] == hashlib.sha256(new_gesture.read_bytes()).hexdigest()


def test_release_paths_feed_both_packagers_from_catalog_stage():
    workflow = (ROOT / ".github/workflows/release-build.yml").read_text(encoding="utf-8")
    docs = (ROOT / "RELEASING.md").read_text(encoding="utf-8")
    installer = (ROOT / "installer/samsara.iss").read_text(encoding="utf-8")
    wrapper = (ROOT / "tools/build_installer.cmd").read_text(encoding="utf-8")
    catalog_flag = "--catalog-output dist/Samsara/components-catalog.json"

    assert workflow.index("Stage gesture-control component") < workflow.index(catalog_flag)
    assert workflow.index(catalog_flag) < workflow.index(r'Compress-Archive -Path "dist\Samsara\*"')
    assert workflow.index(catalog_flag) < workflow.index(r"run: tools\build_installer.cmd")
    assert workflow.index(r"run: tools\build_installer.cmd") < workflow.index("Generate release manifest")
    assert docs.index(catalog_flag) < docs.index("Compress-Archive -Path 'dist/Samsara/*'")
    assert docs.index(catalog_flag) < docs.index(r"tools\build_installer.cmd")
    assert docs.index(r"tools\build_installer.cmd") < docs.index("--publish-plan")
    assert r'/DDistDir=%REPO%\dist\Samsara' in wrapper
    files = installer.split("[Files]", 1)[1].split("[Icons]", 1)[0]
    assert r'Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs' in files
