"""Ava selection edits require explicit intent in Hands-Free dictation."""
from types import MethodType, SimpleNamespace
from unittest.mock import Mock

import pytest

from samsara.ava_edit import intent, session, targets
from samsara.command_scope import MatchContext
from samsara.session_modes import SessionMode, SessionModeManager, UtteranceSignals
from tests.test_hands_free_exact_363 import production, registered_executor


GOOD = UtteranceSignals(True, (1.0,))
FIRST = 'Called like speaking pace where you can.'


@pytest.fixture(params=[True, False], ids=['literal-only', 'opportunistic'])
def lane(request, production, registered_executor, monkeypatch):
    from samsara import plugin_commands

    executor, registry = registered_executor
    plugin_commands._REGISTRY.update(registry)
    executor._matcher.set_context_provider(lambda: MatchContext.for_app('editor.exe'))
    executor._matcher._last_executions.clear()
    app = SimpleNamespace(
        config={'command_mode': {'dictation_literal_commands_only': request.param}},
        command_executor=executor, command_mode_active=False, command_matching_enabled=True,
        _log_command_dispatch=Mock(), add_to_history=Mock(), _log_history=Mock(),
    )
    app.agent = MethodType(lambda self, text, _: session.handle_utterance(self, text), app)
    for name in ('_probe_media_transport', '_probe_hands_free_command', '_command_dispatch_fn'):
        setattr(app, name, MethodType(production[name], app))
    notices, injected = Mock(), Mock()
    app._speak_session_notice = notices
    app._show_outcome_chip = Mock()
    app.now = 100.0
    monkeypatch.setattr('samsara.delivery_text.focused_single_line', lambda: False)
    monkeypatch.setattr(session.thread_registry, 'spawn', lambda _name, fn, **_: fn())
    monkeypatch.setattr('samsara.ava_edit.selection.capture',
                        Mock(return_value=('Synthetic source.', None)))
    monkeypatch.setattr(targets, 'snapshot', Mock(side_effect=AssertionError('unexpected source capture')))
    manager = SessionModeManager(
        abort_phrases=['cancel dictation'], foreground_exe_resolver=lambda: 'editor.exe',
        foreground_hwnd_resolver=lambda: 123, inject_fn=injected,
        remove_chars_fn=Mock(), speak_fn=notices, clock=lambda: app.now,
        command_dispatch_fn=Mock(wraps=app._command_dispatch_fn), agent_dispatch_fn=app.agent,
        buffer_dictate_until_commit=True, hands_free_command_probe_fn=app._probe_hands_free_command,
        fragment_clear_gap_s=2, live_surface_enabled=True,
    )
    manager.reset(SessionMode.DICTATE)
    app._session_mode_manager = manager
    yield app, manager, notices, injected
    session.clear()


@pytest.mark.parametrize('spoken,gap,first', [
    pytest.param('Change it.', .5, FIRST, id='incident'),
    pytest.param('Change it.', 30, FIRST, id='long-gap'),
    pytest.param('change it', .5, FIRST.rstrip('.'), id='short-gap-mid-sentence'),
    pytest.param('change it', 30, FIRST.rstrip('.'), id='long-gap-mid-sentence'),
    pytest.param('Make it.', .5, FIRST, id='make'),
    pytest.param('Fix that.', .5, FIRST, id='fix'),
    pytest.param('Shorten this.', .5, FIRST, id='shorten'),
    pytest.param('Rewrite that.', .5, FIRST, id='rewrite'),
    pytest.param('Change the selection', .5, FIRST, id='selection'),
    pytest.param('Make it shorter', .5, FIRST, id='complete-edit'),
    pytest.param('Clean this up', 30, FIRST, id='cleanup-with-referent'),
    pytest.param('change it', 30, None, id='empty-draft'),
    pytest.param('Apply', 30, FIRST, id='apply-without-proposal'),
    pytest.param('Discard', 30, FIRST, id='discard-without-proposal'),
    pytest.param('Show the change', 30, FIRST, id='preview-without-proposal'),
])
def test_unprefixed_edit_stays_prose(lane, spoken, gap, first):
    app, manager, notices, injected = lane
    if first:
        assert manager.dispatch_utterance(first, GOOD).kind == 'dictate_staged'
    app.now += gap
    outcome = manager.dispatch_utterance(spoken, GOOD)
    assert outcome.kind == 'dictate_staged'
    assert manager.dictate_pending_buffer.lower() == ' '.join(filter(None, (first, spoken))).lower()
    assert manager.mode is SessionMode.DICTATE
    assert manager._last_dictate_dispatch_at == app.now
    manager._command_dispatch_fn.assert_not_called()
    notices.assert_not_called()
    injected.assert_not_called()
    assert session.pending() is None


@pytest.mark.parametrize('door', ['prefix', 'custom-prefix', 'command-mode', 'held-command', 'ava'])
def test_explicit_bare_edit_uses_existing_instruction_notice(lane, door):
    app, manager, notices, injected = lane
    if door in {'prefix', 'custom-prefix'}:
        manager.dispatch_utterance(FIRST.rstrip('.'), GOOD)
        previous = manager.dictate_pending_buffer
        app.now += .5
        if door == 'custom-prefix':
            app.config['intent'] = {'command_prefix': 'execute'}
        prefix = 'execute' if door == 'custom-prefix' else 'command'
        assert manager.dispatch_utterance(f'{prefix} change it', GOOD).kind == 'hands_free_command_executed'
        assert manager.dictate_pending_buffer == previous
    elif door == 'held-command':
        assert app.command_executor.process_text('change it', app, force_commands=True).claimed
    else:
        manager.reset(SessionMode.COMMAND if door == 'command-mode' else SessionMode.AVA)
        manager.dispatch_utterance('change it', GOOD)
    assert notices.call_args.args[0] == 'Say how to change it. For example: change the selection shorter.'
    injected.assert_not_called()
    assert session.pending() is None


@pytest.mark.parametrize('verb', ['make', 'change', 'edit', 'reformat', 'rewrite', 'reword', 'rephrase'])
def test_edit_parts_keep_bare_referent_and_instruction_distinct(verb):
    for referent in ('this', 'that', 'it'):
        assert intent.selection_edit_parts(f'{verb} {referent}.') == (f'{verb} this', '')
    assert intent.selection_edit_parts(f'{verb} it shorter') == (f'{verb} this', 'shorter')


def test_complete_bare_edit_reaches_proposal_route(lane, monkeypatch):
    app, manager, notices, _ = lane
    propose = Mock()
    monkeypatch.setattr(session, '_propose_off_thread', propose)
    monkeypatch.setattr(session, 'enabled', lambda _: True)
    manager.reset(SessionMode.COMMAND)
    assert manager.dispatch_utterance('make it shorter', GOOD).kind == 'command_executed'
    propose.assert_called_once_with(app, 'make it shorter')
    notices.assert_not_called()


@pytest.mark.parametrize('spoken', ['clean up', 'clean up the draft', 'clean up the last sentence',
                                    'apply', 'discard', 'show the change'])
def test_unprefixed_draft_edit_controls_are_admitted(lane, spoken, monkeypatch):
    app, manager, _, injected = lane
    manager.dispatch_utterance('Synthetic draft', GOOD)
    before = manager.dictate_pending_buffer
    if spoken in {'apply', 'discard', 'show the change'}:
        monkeypatch.setattr(session, 'pending', lambda: object())
    handle = Mock(return_value=True)
    monkeypatch.setattr(session, 'handle_utterance', handle)
    assert manager.dispatch_utterance(spoken, GOOD).kind == 'ava_edit_handled'
    handle.assert_called_once_with(app, spoken)
    assert manager.dictate_pending_buffer == before
    injected.assert_not_called()


def test_cleanup_referent_stays_prose_with_exact_matching_off(lane):
    app, manager, notices, _ = lane
    app.config['hands_free'] = {'exact_commands': False}
    manager.dispatch_utterance('Synthetic draft.', GOOD)
    assert manager.dispatch_utterance('clean it up', GOOD).kind == 'dictate_staged'
    assert manager.dictate_pending_buffer.lower().endswith('clean it up')
    notices.assert_not_called()
