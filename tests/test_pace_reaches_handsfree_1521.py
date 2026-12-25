"""The saved pace slider reaches the real Hands-Free Dictate endpoint."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from samsara import config_schema, speech_pace, wake_setup
from samsara.audio_engine import wake_consumer as wake
from samsara.config_migrations import migrate_loaded_config
from samsara.session_modes import SessionMode
from tests.test_wake_consumer_hotkey_deafness import _loud_frame, _make_wc


def saved_config(pace, pause_s, chunk_s=0.65):
    return {
        'accessibility': {'speech_pace': pace, 'speech_pause_s': pause_s},
        'command_mode': {'mode': 'toggle', 'dictate_utterance_silence_s': chunk_s},
        'silence_threshold': pause_s,
    }


@pytest.fixture
def loaded_app(monkeypatch):
    # Keep unrelated migrations out of the save count.
    monkeypatch.setattr(wake_setup, 'normalize_wake_phrase', lambda _: False)
    monkeypatch.setattr(config_schema, 'migrate_removed_settings', lambda _: False)

    def make_app(config):
        app = Mock(config=config, writes=[])

        def save():
            if app._config_migration_batch:
                app._config_migration_pending = True
            else:
                app.writes.append(deepcopy(app.config))

        app.save_config.side_effect = save
        return app

    return make_app


def assert_capture_boundary(monkeypatch, config, threshold):
    consumer, _, app = _make_wc(command_mode_active=True, cm_mode='toggle')
    app.config = config
    app._session_mode_manager = SimpleNamespace(mode=SessionMode.DICTATE, buffer_dictate_until_commit=True)
    app._streaming_session = app._dictate_preview = None
    app._vad_is_speech.return_value = False
    app.is_speaking = True
    app.silence_start = 100.0
    consumer._utterance_frames = [np.ones(16000, dtype=np.float32) * 0.05]
    consumer._last_voice_ns = 100_000_000_000
    consumer._flush = Mock()
    now = [100 + threshold - 0.01]
    monkeypatch.setattr(wake, 'time', SimpleNamespace(
        time=lambda: now[0], monotonic=lambda: now[0], perf_counter=lambda: now[0],
        perf_counter_ns=lambda: int(now[0] * 1e9),
    ))
    frame = _loud_frame()
    frame.pcm[:] = 0

    consumer._process_frame(frame)
    consumer._flush.assert_not_called()
    assert app.is_speaking
    now[0] += 0.02
    consumer._process_frame(frame)
    consumer._flush.assert_called_once()
    assert not app.is_speaking


@pytest.mark.parametrize('pace,pause_s,chunk_s,gap_s', [
    ('relaxed', 5.0, 1.8, 2.7),
    ('unhurried', 8.0, 3.0, 4.5),
])
def test_reopened_profile_reaches_hands_free_capture(monkeypatch, loaded_app, pace, pause_s, chunk_s, gap_s):
    before = saved_config(pace, pause_s)
    app = loaded_app(deepcopy(before))
    expected = deepcopy(before)
    expected['command_mode']['dictate_utterance_silence_s'] = pytest.approx(chunk_s)

    migrate_loaded_config(app, {})
    assert app.config == expected
    assert app.writes == [expected]
    assert_capture_boundary(monkeypatch, app.config, chunk_s)
    assert speech_pace.clear_gap_s(app.config) == pytest.approx(gap_s)

    migrate_loaded_config(app, {})
    assert app.config == expected
    assert app.writes == [expected]


@pytest.mark.parametrize('pause_s,chunk_s,gap_s', [(2.0, 0.65, 1.0), (5.0, 1.8, 2.7), (8.0, 3.0, 4.5)])
def test_slider_save_reaches_hands_free_capture(monkeypatch, pause_s, chunk_s, gap_s):
    config = speech_pace.with_pause(saved_config('standard', 2.0), pause_s)
    assert_capture_boundary(monkeypatch, config, chunk_s)
    assert speech_pace.clear_gap_s(config) == pytest.approx(gap_s)


def test_migration_interpolates_a_saved_in_between_position(loaded_app):
    app = loaded_app(saved_config('custom', 3.5))
    migrate_loaded_config(app, {})
    assert app.config['command_mode']['dictate_utterance_silence_s'] == pytest.approx(1.225)
    assert speech_pace.clear_gap_s(app.config) == pytest.approx(1.8375)


@pytest.mark.parametrize('variant', ['anchored', 'hand-tuned', 'standard', 'legacy', 'missing-chunk'])
def test_migration_preserves_other_saved_profiles(loaded_app, variant):
    config = saved_config('relaxed', 5.0)
    if variant == 'anchored':
        config['accessibility']['speech_pause_anchor'] = {'pause_s': 5.0, 'values': {}}
    elif variant == 'hand-tuned':
        config['command_mode']['dictate_utterance_silence_s'] = 0.9
    elif variant == 'standard':
        config = saved_config('standard', 2.0)
    elif variant == 'legacy':
        del config['accessibility']['speech_pause_s']
    else:
        del config['command_mode']['dictate_utterance_silence_s']
    app = loaded_app(deepcopy(config))

    migrate_loaded_config(app, {})
    migrate_loaded_config(app, {})
    assert app.config == config
    app.save_config.assert_not_called()
