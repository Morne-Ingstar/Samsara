"""Explicit History choice is a single request, not a confirmed insertion."""
from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from samsara import paste_again as repeat
from samsara.history import HistoryManager
from samsara.ui.history_unverified_qt import prepare_paste_again


@pytest.fixture
def choice(tmp_path, monkeypatch):
    db = HistoryManager(tmp_path / 'synthetic.db')
    db.add('raw example', 'chosen example', status='failed', privacy_reason='unverified_target')
    row = dict(db.recent()[0])
    app = NS(history_db=db, config={}, _paste_preserving_clipboard=Mock(return_value=False),
             _show_outcome_chip=Mock())
    jobs, focus = [], [42]
    spawn = repeat.thread_registry.spawn
    monkeypatch.setattr(repeat.thread_registry, 'spawn', lambda name, fn, **kw:
                        jobs.append(fn) if name == 'dictation.paste_again' else spawn(name, fn, **kw))
    monkeypatch.setattr(repeat, '_get_foreground_hwnd', lambda: focus[0])
    monkeypatch.setattr(repeat, '_external_target', lambda hwnd: hwnd in (42, 43))
    try:
        yield app, row, jobs, focus
    finally:
        db.close()


@pytest.mark.parametrize('prior', [False, True])
def test_only_the_chosen_row_is_offered_once(choice, prior):
    app, row, jobs, focus = choice
    if prior:
        repeat.remember_sent(app, 'prior example')
    prepare_paste_again(app, row)
    assert not jobs and not app._paste_preserving_clipboard.called
    assert repeat.last_text(app) == 'chosen example'
    assert not getattr(app, '_paste_again_text', '')
    focus[0] = 0
    assert not repeat.request(app)
    focus[0] = 42
    assert repeat.request(app) and not repeat.request(app)
    jobs.pop()()
    assert app._paste_preserving_clipboard.call_args.args == ('chosen example',)
    assert not jobs and not repeat.request(app)
    assert repeat.last_text(app) == ''


@pytest.mark.parametrize('change', ['password', 'deleted', 'edited', 'focus', 'privacy', 'parked'])
def test_invalidation_before_dispatch_never_sends_old_or_selected(choice, change):
    app, row, jobs, focus = choice
    repeat.remember_sent(app, 'prior example')
    prepare_paste_again(app, row)
    assert repeat.request(app)
    if change == 'password':
        app.history_db.conceal_delivery('chosen example', 'password_field')
    elif change == 'deleted':
        app.history_db.delete(row['id'])
    elif change == 'edited':
        app.history_db.update_status(row['id'], 'success', 'replacement')
    elif change == 'focus':
        focus[0] = 43
    elif change == 'privacy':
        repeat.remember_history(app, {'privacy_reason': 'password_field', 'display_text': ''})
    else:
        app._session_mode_manager = NS(has_parked_hold=True, draft_document=NS(text='chosen example '))
    jobs.pop()()
    app._paste_preserving_clipboard.assert_not_called()
    assert 'say “paste that again”' not in app._show_outcome_chip.call_args.args[0].lower()
    assert not repeat.request(app)


def test_stale_card_refuses_without_ready_or_fallback(choice):
    app, row, jobs, _ = choice
    repeat.remember_sent(app, 'prior example')
    app.history_db.delete(row['id'])
    prepare_paste_again(app, row)
    assert not repeat.request(app) and not jobs
    assert 'Entry ready' not in str(app._show_outcome_chip.call_args_list)


def test_late_guard_and_confirmed_transport(choice):
    app, row, jobs, focus = choice
    prepare_paste_again(app, row)
    def transport(text, *, before_paste):
        assert before_paste()
        focus[0] = 43
        assert not before_paste()
        focus[0] = 42
        assert before_paste()
        repeat.remember_sent(app, text)
    app._paste_preserving_clipboard.side_effect = transport
    assert repeat.request(app)
    jobs.pop()()
    assert app._paste_again_text == 'chosen example'
    assert repeat.last_text(app) == 'chosen example'


def test_password_clears_unrelated_confirmed_receipt(choice):
    app, _, _, _ = choice
    repeat.remember_sent(app, 'prior example')
    repeat.remember_history(app, {'privacy_reason': 'password_field', 'display_text': ''})
    assert not repeat.last_text(app)


@pytest.mark.parametrize('change', ['expiry', 'disabled', 'parked', 'closed'])
def test_invalid_choice_is_retired_not_temporarily_hidden(choice, monkeypatch, change):
    app, row, jobs, _ = choice
    prepare_paste_again(app, row)
    assert repeat.last_text(app) == 'chosen example'
    if change == 'expiry':
        monkeypatch.setattr(repeat, 'monotonic', lambda: float('inf'))
    elif change == 'disabled':
        app.config = {'history': {'store_unverified_text': False}}
    elif change == 'parked':
        app._session_mode_manager = NS(has_parked_hold=True, draft_document=NS(text='chosen example'))
    else:
        app.history_db = None
    assert not repeat.request(app) and not jobs
    assert getattr(app, '_paste_again_choice', None) is None
    app.config = {}
    app._session_mode_manager = None
    assert not repeat.request(app)


@pytest.mark.parametrize('phase', ['armed', 'queued'])
def test_other_confirmation_cannot_substitute_for_the_chosen_entry(choice, phase):
    from concurrent.futures import ThreadPoolExecutor
    app, row, jobs, _ = choice
    prepare_paste_again(app, row)
    if phase == 'queued':
        assert repeat.request(app)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(repeat.remember_sent, app, 'unrelated delivery').result(timeout=3)
    if phase == 'armed':
        assert repeat.request(app)
    jobs.pop()()
    assert app._paste_preserving_clipboard.call_args_list
    assert app._paste_preserving_clipboard.call_args.args == ('chosen example',)
    assert not repeat.last_text(app) and not repeat.request(app)


@pytest.mark.parametrize('case', ['normal', 'password', 'unknown', 'focus', 'deleted', 'snapshot_password',
                                  'late_password', 'after_snapshot', 'typed_password',
                                  'typed_focus', 'fallback_password', 'refused'])
def test_history_click_rechecks_before_native_input(choice, case, monkeypatch, qapp, qt_widget_scope):
    from samsara import clipboard, paste, recent_privacy, typed_delivery
    from samsara.ui import history_view as hv
    app, row, jobs, focus = choice
    repeat.remember_sent(app, 'prior example')
    monkeypatch.setattr(hv.HistoryView, '_reload', lambda self: None)
    with qt_widget_scope(hv.HistoryView(None, on_paste_again=lambda r: prepare_paste_again(app, r))) as view:
        view._render_rows([row], append=False)
        widget = view._list.itemWidget(view._list.item(1))
        widget.paste_again_button.click()
        assert not jobs and repeat.last_text(app) == 'chosen example'
    app._foreground_wants_typed_injection = lambda: case.startswith('typed_')
    app._flight_foreground_process_name = lambda: 'fixture'
    app._record_undoable_paste = Mock()
    app.adaptive_learner = Mock()
    monkeypatch.setattr(paste.injection_safety, 'window_integrity', lambda: NS(blocked=False, confirmed_ok=True))
    monkeypatch.setattr(paste.delivery_verify, 'snapshot', lambda: None)
    monkeypatch.setattr(paste.delivery_verify, 'typed_snapshot', lambda *a, **kw: None)
    monkeypatch.setattr(paste.delivery_verify, 'verified_snapshot', lambda *a: None)
    staged, sent, probes, snapshots = [], [], [], []
    def privacy():
        probes.append(True)
        if case in ('focus', 'typed_focus'):
            focus[0] = 43
        if case == 'deleted' and len(probes) == 1:
            app.history_db.delete(row['id'])
        private = (case in ('password', 'typed_password', 'fallback_password')
                   or (case == 'late_password' and staged) or (case == 'snapshot_password' and snapshots))
        return recent_privacy.TargetPrivacy('password_field' if private else 'unverified_target' if case == 'unknown' else '')
    def snapshot():
        snapshots.append(True)
        if case == 'after_snapshot':
            focus[0] = 43
    monkeypatch.setattr(recent_privacy, 'focused_target', privacy)
    monkeypatch.setattr(paste, '_editor_snapshot', snapshot)
    def type_text(text, **kw):
        sent.append(('typed', text))
        return False
    def transport(text, **kw):
        if case == 'fallback_password':
            return kw['incomplete_snapshot_fallback']()
        if kw.get('before_stage') and not kw['before_stage']():
            return False
        staged.append(text)
        if not kw['before_paste']() or case == 'refused':
            return False
        sent.append(('paste', text))
        kw['delivery_observer'](clipboard.DeliveryOutcome.CONFIRMED)
        return True
    app._paste_preserving_clipboard = lambda text, **kw: typed_delivery.deliver(
        paste.paste_preserving_clipboard, app, text, get_foreground_hwnd_fn=lambda: focus[0],
        paste_with_preservation_fn=transport, type_text_unicode_fn=type_text, **kw)
    assert repeat.request(app)
    jobs.pop()()
    assert probes and not jobs
    assert repeat.replay_choice(app) is None
    if case != 'deleted':
        assert app.history_db.matches_recovery(row['id'], 'chosen example')
    if case == 'normal':
        assert sent == [('paste', 'chosen example')]
        assert repeat.last_text(app) == 'chosen example'
    else:
        assert sent == []
        if case not in ('late_password', 'after_snapshot', 'refused', 'snapshot_password'):
            assert not staged
        assert not repeat.request(app) and not jobs


def test_revocation_during_confirmation_cannot_resurrect_the_choice(choice):
    app, row, jobs, _ = choice
    prepare_paste_again(app, row)
    def transport(text, *, before_paste):
        assert before_paste()
        repeat.conceal(app, text)
        repeat.remember_sent(app, text)
    app._paste_preserving_clipboard.side_effect = transport
    assert repeat.request(app)
    jobs.pop()()
    assert not repeat.request(app) and not jobs
    assert repeat.replay_choice(app) is None
