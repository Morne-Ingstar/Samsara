"""Offline manual coverage through the real Help and command entry points."""
from copy import deepcopy
import socket
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit, QListWidget, QPushButton, QTextBrowser

from samsara import execution_policy, help_intents, help_search
from samsara.command_registry import DispatchState
from samsara.ui import context_help_qt, qt_runtime, window_activation
from tests._theme_stub_app import StubApp
from tests.test_help_intents_943 import executor, loaded_registry, rig


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('Offline help tried to use the network or open a browser')

    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.setattr(socket, 'getaddrinfo', forbidden)
    monkeypatch.setattr(QDesktopServices, 'openUrl', forbidden)


@pytest.fixture
def browser_tab_search(executor, monkeypatch):
    from samsara import command_scope, plugin_commands

    # Keep the browser alias live even when the desktop plugin cannot load.
    search_tab = Mock(return_value=True)

    def find_tab(app, remainder):
        return search_tab(remainder)

    entry = {'phrase': 'find tab', 'func': find_tab, 'aliases': ['where is'],
             'pack': 'browsers', 'risk_class': 'ui',
             'param_schema': {'query': {'type': 'text', 'required': False}}}
    registry = {key: value for key, value in executor._plugin_registry.items()
                if value['phrase'] != 'find tab'}
    registry.update({'find tab': entry, 'where is': entry})
    monkeypatch.setattr(executor, '_plugin_registry', registry)
    monkeypatch.setattr(plugin_commands, '_REGISTRY', registry)
    monkeypatch.setattr(executor, '_matcher', executor._matcher)
    monkeypatch.setattr(executor, '_capability_generation', executor._capability_generation)
    monkeypatch.setattr(executor, '_grammar_cached', None, raising=False)
    matcher = executor.rebuild_matcher()
    matcher.set_context_provider(lambda: command_scope.MatchContext.for_app('chrome.exe'))
    return search_tab


@pytest.mark.parametrize(('question', 'chapter'), [
    ('I need help with dictating', 'dictation'),
    ('How do I dictate without holding a key?', 'hands-free'),
    ('Where is the personal dictionary?', 'dictionary'),
    ('How do I search the manual?', 'help'),
    ('How do I pause longer?', 'pauses'),
])
def test_natural_voice_help_opens_a_chapter_and_leaves_dictation_literal(
        rig, monkeypatch, browser_tab_search, question, chapter):
    command_executor, app, places = rig
    opener = Mock()
    monkeypatch.setattr(context_help_qt, 'open_help_entry', opener)

    literal = command_executor.process_text(question)
    assert literal.state is DispatchState.MISS and literal.result == question
    assert not opener.called

    outcome = command_executor.process_text(question, force_commands=True)
    assert outcome.succeeded
    browser_tab_search.assert_not_called()
    entry = opener.call_args.args[1]
    assert (entry.kind, entry.id) == ('chapter', chapter)
    assert not places
    assert app.audio_coordinator.speak.called


def test_weak_voice_help_opens_local_choices(rig, monkeypatch):
    command_executor, app, places = rig
    opener = Mock()
    monkeypatch.setattr(context_help_qt, 'open_help_entry', opener)
    question = 'I need help with dictation and audio'
    assert command_executor.process_text(question, force_commands=True).succeeded
    entry = opener.call_args.args[1]
    assert entry.kind == 'chapter_search'
    assert {'dictation', 'audio'} <= {
        hit.entry.id for hit in help_search.search(entry.body, chapters=True)
    }
    assert not places


def test_existing_navigation_precedes_chapters_and_help_links_stay_local(
        rig, monkeypatch, browser_tab_search):
    command_executor, app, places = rig
    opener = Mock()
    monkeypatch.setattr(context_help_qt, 'open_help_entry', opener)
    assert command_executor.process_text('how do I change my mic', force_commands=True).succeeded
    assert places == ['general'] and not opener.called

    assert command_executor.process_text(
        'where is the documentation', force_commands=True).succeeded
    browser_tab_search.assert_not_called()
    assert places == ['general']
    assert opener.call_args.args[1].id == 'help'

    opener.reset_mock()
    assert command_executor.process_text('where is Slack', force_commands=True).succeeded
    browser_tab_search.assert_called_once_with('Slack')
    opener.assert_not_called()


def test_an_exact_registered_command_keeps_its_phrase(executor, monkeypatch):
    phrase = 'i need help with dictating'
    monkeypatch.setitem(executor._matcher._entries, phrase, object())
    assert help_intents.route_request(
        executor, phrase, None, command_mode=True,
        route=execution_policy.Route.EXACT, generation=0) is None


def test_chapter_index_is_complete_and_config_examples_are_current(tmp_path, monkeypatch):
    from samsara.help_terms import CHAPTERS, chapter_text

    # Lookup works from an empty installed-app working directory without Docs.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(socket, 'create_connection', lambda *a, **kw: pytest.fail('network'))
    assert {
        'dictation', 'text-delivery', 'pauses', 'hands-free', 'wake-word', 'commands', 'ava',
        'ava-edit', 'settings', 'help', 'display', 'history', 'dictionary', 'snippets',
        'microphone', 'audio', 'updates', 'support', 'plugins', 'game-mode', 'windows',
        'integrations', 'memos', 'stats', 'music', 'alarms', 'home',
    } <= set(CHAPTERS)
    for key, (title, _, aliases) in CHAPTERS.items():
        assert aliases and len(chapter_text(key, {}).split('\n\n')) >= 2
        assert help_search.search(title, chapters=True)[0].entry.id == key

    config = {'hotkey': 'f8', 'mode': 'hold',
              'wake_word_config': {'phrase': 'hello samsara'}}
    saved = deepcopy(config)
    assert 'f8' in chapter_text('dictation', config)
    assert 'hello samsara' in chapter_text('wake-word', config)
    assert help_search.search('dictat', chapters=True)[0].entry.id == 'dictation'
    pause = help_search.search("It stops listening before I've finished when I pause", chapters=True)[0]
    assert pause.entry.id == 'pauses'
    assert 'Held dictation lasts until you release' in chapter_text('pauses', config)
    assert config == saved


def test_settings_manual_keyboard_search_and_voice_destination(monkeypatch, qapp, qt_widget_scope):
    from samsara.ui.settings_qt import SettingsQt

    monkeypatch.setattr(qt_runtime, 'post', lambda fn: fn())
    monkeypatch.setattr(window_activation, 'surface_requested', lambda window: window.show())
    app = StubApp({'hotkey': 'f8', 'mode': 'hold'})
    app._settings_qt = settings = SettingsQt(app)
    settings._show_preferences('Help')
    with qt_widget_scope(settings._window):
        button = settings._window._widgets['openOfflineManualButton']
        QTest.keyClick(button, Qt.Key.Key_Space)
        manual = app._offline_manual
        with qt_widget_scope(manual):
            search = manual.findChild(QLineEdit, 'manualSearch')
            index = manual.findChild(QListWidget, 'manualChapters')
            body = manual.findChild(QTextBrowser, 'manualChapterText')
            assert manual.isVisible()
            QTest.keyClicks(search, 'dictating')
            QTest.keyClick(search, Qt.Key.Key_Return)
            assert index.currentItem().text() == 'Dictation'
            assert 'f8' in body.toPlainText()
            QTest.keyClick(body, Qt.Key.Key_Escape)
            assert not manual.isVisible()

            entry = help_search.search('personal dictionary', chapters=True)[0].entry
            assert context_help_qt.open_help_entry(app, entry)
            assert manual.isVisible() and index.currentItem().text() == entry.title
            assert 'Dictionary' in body.toPlainText()

            before = deepcopy(app.config)
            entry = help_search.search('pause longer', chapters=True)[0].entry
            assert context_help_qt.open_help_entry(app, entry)
            QTest.keyClick(manual.findChild(QPushButton, 'manualPauseSetting'), Qt.Key.Key_Space)
            qapp.processEvents()
            assert not manual.isVisible()
            assert settings._window._stack.currentWidget().title == 'Dictation'
            assert app.config == before


def test_manual_web_docs_requires_online_status_and_an_explicit_click(
        monkeypatch, qapp, qt_widget_scope):
    from samsara.support_feedback import DOCUMENTATION_URL
    from samsara.ui import offline_manual

    reachability = offline_manual.QNetworkInformation.Reachability
    backend = SimpleNamespace(reachability=Mock(return_value=reachability.Disconnected),
                              reachabilityChanged=Mock())
    monkeypatch.setattr(offline_manual, 'QNetworkInformation', SimpleNamespace(
        instance=lambda: backend, Reachability=reachability))
    opened = []
    monkeypatch.setattr(QDesktopServices, 'openUrl', lambda url: opened.append(url.toString()))

    manual = offline_manual.OfflineManual(StubApp({}))
    with qt_widget_scope(manual):
        manual.show()
        manual.show_result('dictation', '')
        web_button = manual.findChild(QPushButton, 'manualWebDocs')
        assert web_button.isHidden() and opened == []
        backend.reachability.return_value = reachability.Online
        change_status = backend.reachabilityChanged.connect.call_args.args[0]
        change_status(reachability.Online)
        assert web_button.isVisible() and opened == []
        QTest.keyClick(web_button, Qt.Key.Key_Space)
        assert opened == [DOCUMENTATION_URL]
