"""Hands-Free routing uses the pause between captured utterances."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from samsara import execution_policy, tutorial_capture
from samsara.session_modes import (
    CommandDispatchResult, HandsFreeCommandMatch, PendingTextPolicy,
    SessionMode, SessionModeManager, UtteranceSignals,
)


SIGNALS = UtteranceSignals(True, (1.0,))
SECOND = 1_000_000_000


@pytest.fixture
def lane(monkeypatch):
    clock = [100.0]
    effects = []

    class App:
        config = {'accessibility': {'speech_pace': 'relaxed'}}

        def agent(self, *_):
            raise AssertionError('unexpected Ava dispatch')

        def probe(self, text):
            if text in {'snap left', 'command snap left'}:
                return HandsFreeCommandMatch('snap left', 'snap left', PendingTextPolicy.PRESERVE)
            return None

    def dispatch(text):
        effects.append(text)
        return CommandDispatchResult(True, text)

    monkeypatch.setattr('samsara.delivery_text.focused_single_line', lambda: False)
    app = App()
    manager = SessionModeManager(
        abort_phrases=['cancel dictation'], foreground_exe_resolver=lambda: 'editor.exe',
        foreground_hwnd_resolver=lambda: 123, inject_fn=Mock(return_value=True),
        remove_chars_fn=Mock(return_value=True), command_dispatch_fn=dispatch,
        agent_dispatch_fn=app.agent, buffer_dictate_until_commit=True,
        hands_free_command_probe_fn=app.probe, fragment_clear_gap_s=1,
        clock=lambda: clock[0],
    )
    manager.reset(SessionMode.DICTATE)

    def captured(text, *, start, end, dispatch_at, newer_onset=False):
        execution_policy.note_speech_onset(app)

        def after_decode(*, speech_start_ns, last_voice_ns):
            if newer_onset:
                execution_policy.note_speech_onset(app)
            clock[0] = dispatch_at
            return manager.dispatch_utterance(text, SIGNALS).kind

        return tutorial_capture.run(
            [], after_decode, speech_start_ns=round(start * SECOND), last_voice_ns=round(end * SECOND),
        )

    return SimpleNamespace(app=app, captured=captured, effects=effects, manager=manager, clock=clock)


@pytest.mark.parametrize('pause,expected', [(1.9, False), (2.6, False), (2.7, True), (4, True)])
@pytest.mark.parametrize('decode_s', [0.1, 5])
@pytest.mark.parametrize('previous', ['A sample sentence', 'A sample sentence.'])
def test_real_pause_decides_command(lane, pause, expected, decode_s, previous):
    assert lane.captured(previous, start=99, end=100, dispatch_at=102) == 'dictate_staged'
    spoken_at = 100 + pause
    outcome = lane.captured('snap left', start=spoken_at, end=spoken_at + 0.2,
                            dispatch_at=max(102, spoken_at + 0.2 + decode_s))
    assert outcome == ('hands_free_command_executed' if expected else 'dictate_staged')
    assert lane.effects == (['snap left'] if expected else [])
    assert ('snap left' in lane.manager.dictate_pending_buffer) is not expected


def test_newer_onset_during_decode_does_not_steal_the_pause(lane):
    # The next utterance can already be talking when the previous fragment is dispatched.
    lane.captured('A sample sentence.', start=99, end=100, dispatch_at=104, newer_onset=True)
    assert lane.captured('snap left', start=102.6, end=103, dispatch_at=109,
                         newer_onset=True) == 'dictate_staged'
    assert not lane.effects


def test_staged_command_words_become_the_previous_fragment(lane):
    lane.captured('A sample sentence.', start=99, end=100, dispatch_at=102)
    assert lane.captured('snap left', start=102, end=102.2, dispatch_at=107) == 'dictate_staged'
    assert lane.captured('snap left', start=104.5, end=104.7, dispatch_at=109) == 'dictate_staged'
    assert lane.captured('snap left', start=108.7, end=109, dispatch_at=111) == 'hands_free_command_executed'
    assert lane.effects == ['snap left']


def test_live_pace_changes_the_next_decision(lane):
    lane.app.config = {'accessibility': {'speech_pace': 'standard'}}
    lane.captured('A sample sentence.', start=99, end=100, dispatch_at=102)
    lane.app.config = {'accessibility': {'speech_pace': 'relaxed'}}
    assert lane.captured('snap left', start=101.9, end=102.1, dispatch_at=105) == 'dictate_staged'
    assert not lane.effects


def test_explicit_command_bypasses_short_pause(lane):
    lane.captured('A sample sentence.', start=99, end=100, dispatch_at=102)
    assert lane.captured('command snap left', start=101.9, end=102.1,
                         dispatch_at=102.2) == 'hands_free_command_executed'
    assert lane.effects == ['snap left']


def test_missing_capture_uses_dispatch_gap_with_terminal_punctuation(lane):
    lane.manager.dispatch_utterance('A sample sentence.', SIGNALS)
    lane.clock[0] += 2.6
    assert lane.manager.dispatch_utterance('snap left', SIGNALS).kind == 'dictate_staged'
    assert not lane.effects
