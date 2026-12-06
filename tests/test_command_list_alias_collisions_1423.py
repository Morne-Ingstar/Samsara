"""1423: characterize current command-list neighbors without adding an alias."""

from types import SimpleNamespace

import pytest

from samsara.command_registry import DispatchState
from samsara.command_scope import MatchContext
from samsara.dictation_commands import command_payload
from samsara.handsfree_wake_prefix import HandsFreeWakePrefix
from samsara.session_modes import UtteranceSignals
from tests.test_hands_free_exact_363 import lane, production, registered_executor

# A literal substring scan includes listening/playlist. The three reference
# destinations include their synonyms. The focused help command is included
# because it can open the scoped reference through a different handler.
# Each group gives canonical phrase, arguments, default pack availability,
# and the scanned spellings. None records an existing catalogue/matcher gap.
GROUPS = (
    ('read alarms', False, True, (
        'list alarms',
    )),
    ('command palette', False, False, (
        'command palette',
    )),
    ('samsara command list', False, True, (
        'go to commands',
        'open commands',
        'open samsara command list',
        'samsara command list',
    )),
    ('samsara command reference', False, True, (
        'open samsara command reference',
        'samsara command reference',
    )),
    ('samsara listening display', False, True, (
        'open samsara listening display',
        'open samsara listening indicator',
        'samsara listening display',
        'samsara listening indicator',
        'show listening display',
    )),
    ('show commands', False, True, (
        'command reference',
        'show commands',
    )),
    ('what can i say', True, True, (
        'help',
        'help me',
        'how can i',
        'how do i',
        'is there a way to',
        'what are my commands',
        'what can i say',
        'what commands do i have',
        'what is the command to',
        'where do i',
    )),
    ('start listening', False, True, (
        'start listening',
    )),
    ('add favorite', True, True, (
        'add this to quick list',
        'add to quick list',
    )),
    ('favorites font size', True, True, (
        'quick list font size',
    )),
    ('favorites window size', True, True, (
        'quick list window size',
    )),
    ('hide favorites', False, True, (
        'close quick list',
        'hide quick list',
    )),
    ('remove favorite', True, True, (
        'remove from quick list',
    )),
    ('show favorites', False, True, (
        'list favorites',
        'quick list',
        'show quick list',
    )),
    ('list print files', False, False, (
        'list print files',
    )),
    ('list effects', False, False, (
        'list effects',
    )),
    ('find the listening indicator', False, True, (
        'bring back listening display',
        'bring back listening indicator',
        'bring back the listening display',
        'bring back the listening indicator',
        'find listening display',
        'find listening indicator',
        'find the listening display',
        'find the listening indicator',
        'i lost listening display',
        'i lost listening indicator',
        'i lost the listening display',
        'i lost the listening indicator',
        'show me listening display',
        'show me listening indicator',
        'show me the listening indicator',
        'where is listening display',
        'where is listening indicator',
        'where is the listening indicator',
    )),
    (None, False, False, (
        'wheres listening display',
        'wheres listening indicator',
        'wheres the listening indicator',
    )),
    ('reset the listening indicator', False, True, (
        'put back listening display',
        'put back listening indicator',
        'put back the listening display',
        'put back the listening indicator',
        'reset listening display',
        'reset listening indicator',
        'reset the listening display',
        'reset the listening indicator',
    )),
    ('import my spotify playlists', False, True, (
        'import my spotify playlists',
        'import spotify playlists',
    )),
    ('play playlist', True, True, (
        'play playlist',
        'playlist',
    )),
    ('open memos', False, False, (
        'memo list',
    )),
    ('read reminders', False, False, (
        'list reminders',
    )),
    ('open snippets', False, True, (
        'snippet list',
    )),
    ('make that a bulleted list', False, True, (
        'make that a bulleted list',
    )),
    ('number that', False, True, (
        'make that a numbered list',
    )),
    ('add to list', True, True, (
        'add to list',
        'add to the list',
    )),
    ('hide tasks', False, True, (
        'close task list',
    )),
    ('read tasks', False, True, (
        'list tasks',
    )),
    ('show tasks', False, True, (
        'show task list',
        'task list',
    )),
    ('read windows', True, True, (
        'list all windows',
        'list windows',
    )),
    ('list layouts', False, True, (
        'list layouts',
    )),
    ('bullet list', False, True, (
        'bullet list',
    )),
    ('numbered list', False, True, (
        'numbered list',
    )),
)

@pytest.mark.parametrize(
    'phrase, canonical, takes_argument, default_enabled',
    [pytest.param(phrase, canonical, takes_argument, default_enabled, id=phrase.replace(' ', '-'))
     for canonical, takes_argument, default_enabled, phrases in GROUPS for phrase in phrases],
)
def test_shipped_phrase_routing(registered_executor, monkeypatch, phrase, canonical, takes_argument, default_enabled):
    executor, _ = registered_executor
    app = SimpleNamespace(config={}, command_executor=executor)
    monkeypatch.setattr(executor._matcher, '_context_provider', lambda: MatchContext.for_app('chrome.exe'))
    assert executor.find_exact_command(phrase) == (canonical if default_enabled else None)
    expected_admission = (default_enabled and not takes_argument) or phrase == 'command palette'
    assert executor.accepts_dictation_command(phrase, app) is expected_admission
    if canonical is not None:
        entry = executor._matcher._entries[canonical]
        assert executor._takes_argument(entry) is takes_argument
        monkeypatch.setattr(executor._matcher, '_enabled_packs', executor._matcher._enabled_packs)
        executor._matcher.set_enabled_packs({entry.pack})
        assert executor.find_exact_command(phrase) == canonical


@pytest.mark.parametrize(
    'text, payload, command_match, hands_free, wake',
    [
        ('command', None, None, 'dictate_staged', 'command_miss'),
        ('list', None, None, 'dictate_staged', 'command_miss'),
        ('command list', 'list', None, 'hands_free_command_failed', 'command_miss'),
        ('Command list!', 'list!', None, 'hands_free_command_failed', 'command_miss'),
        ('command reference', None, 'show commands', 'hands_free_command_executed', 'command_executed'),
        ('command list tasks', 'list tasks', 'read tasks', 'hands_free_command_executed', 'command_executed'),
        ('command list blue widgets', 'list blue widgets', None, 'hands_free_command_failed', 'command_miss'),
        ('the command list is on the desk', None, None, 'dictate_staged', 'command_miss'),
        ('literal command list', None, None, 'dictate_staged', 'command_miss'),
    ],
)
def test_prefix_across_hold_hands_free_and_wake(lane, text, payload, command_match, hands_free, wake):
    app, make, _, _, _ = lane
    executor = app.command_executor
    app.command_matching_enabled = True
    assert command_payload(text, app) == payload
    command_state = DispatchState.COMPLETED if command_match else DispatchState.MISS
    assert executor.process_text(text, app, force_commands=True).state is command_state
    # A regular hold forwards only explicitly prefixed speech to this executor.
    if payload is not None:
        held = executor.process_text(text, app, force_commands=True)
        assert held.state is command_state
        if command_match:
            assert held.result == command_match

    signals = UtteranceSignals(True, (1.0,))
    manager = make()
    assert manager.dispatch_utterance(text, signals).kind == hands_free

    manager = make()
    assert manager.dispatch_command_utterance(text).kind == wake
    manager._handsfree_wake_prefix = HandsFreeWakePrefix(app)
    assert manager.dispatch_utterance(f'jarvis {text}', signals).kind == wake


def test_prefixed_list_can_already_select_a_synthetic_user_command(lane, monkeypatch):
    app, make, _, effects, _ = lane
    executor = app.command_executor
    # A personal command saved to the local command file is loaded with the
    # built-ins. Add an equivalent record in memory and retain the real matcher.
    command = {'type': 'method', 'method': 'synthetic_list'}
    monkeypatch.setitem(executor.commands, 'list', command)
    monkeypatch.setattr(executor, '_matcher', executor._matcher)
    executor.rebuild_matcher()
    app.command_matching_enabled = True

    assert command_payload('command list', app) == 'list'
    assert executor.process_text('command list', app).result == 'list'
    manager = make()
    assert manager.dispatch_utterance('command list', UtteranceSignals(True, (1.0,))).kind == (
        'hands_free_command_executed'
    )
    assert manager.dispatch_command_utterance('command list').kind == 'command_executed'
    assert effects == [('builtin', command)] * 3
