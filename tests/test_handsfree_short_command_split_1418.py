"""1418: compare real silence closes with a deterministic synthetic decoder."""

from unittest.mock import Mock

import numpy as np
import pytest

from samsara.audio_engine.frame import FRAME_SIZE, SAMPLE_RATE
from samsara.session_modes import DICTATE_COMMIT_PHRASE, SessionMode, UtteranceSignals
from tests.test_hands_free_exact_363 import lane, production, registered_executor
from tests.test_handsfree_deaf_after_hold_1286 import listener


def frames(count, amplitude=0):
    return np.full(count * FRAME_SIZE, amplitude, dtype=np.float32)


@pytest.mark.parametrize('model_label', ['base.en', 'small.en'])
@pytest.mark.parametrize('split', [False, True], ids=['intact', 'split'])
@pytest.mark.parametrize(
    'second_word, intact_outcome',
    [('list', 'hands_free_command_failed'), ('reference', 'hands_free_command_executed')],
    ids=['command-list', 'registered-reference'],
)
def test_short_command_across_silence_closes(
    monkeypatch, lane, record_property, model_label, split, second_word, intact_outcome,
):
    # The model labels identify incident confounds. The same fake decodes both.
    # Keep synthetic draft audio available without loading the re-read VAD.
    monkeypatch.setattr('samsara.draft_reread.speech_pcm', lambda *_: None)
    monkeypatch.setattr('samsara.delivery_text.focused_single_line', lambda: False)
    capture = listener(monkeypatch)
    app, make, clock, effects, injected = lane
    manager = make()
    capture.app._session_mode_manager = manager
    app.command_mode_active = True

    # Distinct PCM levels encode the two fake words. The listener decides
    # which markers reach each capture. Each level is active for 300 ms.
    capture.feed(frames(2))
    capture.feed(frames(3, .2))
    if split:
        capture.feed(frames(7))
        assert not capture.captures
        capture.feed(frames(1))
        assert len(capture.captures) == 1
    capture.feed(frames(3, .4))
    capture.feed(frames(8))

    expected_text = f'command {second_word}'
    expected_decodes = ['command', second_word] if split else [expected_text]
    assert len(capture.captures) == len(expected_decodes)
    if not split:
        assert len(capture.captures[0][1]) / SAMPLE_RATE == pytest.approx(1.6)

    decodes = []
    outcomes = []
    for capture_time, pcm in capture.captures:
        clock[0] = capture_time
        heard = ' '.join(word for amplitude, word in ((.2, 'command'), (.4, second_word))
                         if np.any(np.isclose(pcm, amplitude, atol=1 / 32767)))
        decodes.append(heard)
        app._current_utterance_duration_s = len(pcm) / SAMPLE_RATE
        signals = UtteranceSignals(True, (1.0,), audio_ref=pcm)
        outcomes.append(manager.dispatch_utterance(heard, signals).kind)

    record_property('synthetic_model_label', model_label)
    record_property('close_outcomes', ','.join(outcomes))
    assert decodes == expected_decodes
    assert outcomes == (['dictate_staged', 'dictate_staged'] if split else [intact_outcome])
    assert manager.mode is SessionMode.DICTATE
    assert not injected
    assert len(effects) == (1 if intact_outcome == 'hands_free_command_executed' and not split else 0)

    if split:
        assert manager.dictate_pending_buffer == expected_text

        # Even a re-decode that produces an exact registered command is
        # delivered as draft text. The fixture disables open-span management.
        redecode = Mock(return_value='command reference')
        manager._commit_redecode_fn = redecode
        outcome = manager.dispatch_utterance(DICTATE_COMMIT_PHRASE, UtteranceSignals(True, (1.0,)))
        record_property('commit_outcome', outcome.kind)
        assert outcome.kind == 'dictate_committed'
        redecode.assert_called_once()
        staged_text, refs = redecode.call_args.args
        assert staged_text == expected_text
        assert len(refs) == 2
        assert all(ref is pcm for ref, (_, pcm) in zip(refs, capture.captures))
        assert injected == ['command reference']
        assert not effects
    else:
        assert not manager.dictate_pending_buffer
