"""Streaming final -> guarded transport -> parked draft -> original SQLite row."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from samsara import clipboard, mic_score, paste, recent_privacy, streaming, typed_delivery
from samsara.clipboard_snapshot import Unsaveable, UnsaveableKind
from samsara.history import HistoryManager
from tests.test_hold_park_220 import TestStreamingParkDelivery as _Park, make_manager


@pytest.mark.parametrize('case', ['timeout', 'changed', 'same_text_neighbor', 'confirmed',
                                  'unverified', 'exception', 'bare_false', 'different_draft',
                                  'no_row', 'redacted', 'deleted', 'changed_status', 'db_error',
                                  'cold_timeout', 'cold_withheld', 'cold_password_change'])
def test_final_history_status(monkeypatch, tmp_path, case):
    text = 'Synthetic final. '
    store = HistoryManager(tmp_path / 'fixture.db')
    manager, _, _ = make_manager()
    app = SimpleNamespace(config={'auto_paste': True}, history_db=store,
                          _session_mode_manager=manager, _ensure_session_mode_manager=lambda: manager,
                          _dictation_consumer=None, _get_foreground_app=lambda: 'fixture',
                          _flight_foreground_process_name=lambda: 'fixture',
                          _foreground_wants_typed_injection=lambda: False,
                          _record_undoable_paste=Mock(), adaptive_learner=Mock(),
                          _notify_main_window=Mock(), add_to_history=Mock())
    app._log_history = lambda **kw: mic_score.log_history(app, **kw)
    session = _Park()._session(app)
    session._target_hwnd = 41
    monkeypatch.setattr(streaming, '_user32', SimpleNamespace(GetForegroundWindow=lambda: 41))
    monkeypatch.setattr(paste.injection_safety, 'window_integrity',
                        lambda *_: SimpleNamespace(blocked=False, confirmed_ok=True))
    monkeypatch.setattr(clipboard, '_paste_target', lambda: (41, 41))
    monkeypatch.setattr(paste, 'has_image_format', lambda _: False)
    monkeypatch.setattr(paste, 'rich_text_source', lambda _: None)
    monkeypatch.setattr(paste.delivery_verify, 'verified_snapshot', lambda *_: None)
    monkeypatch.setattr(paste, 'flight_foreground_process_name', lambda: 'fixture')
    reason = 'password_field' if case == 'redacted' else 'unverified_target' if case.startswith('cold_') else ''
    if case == 'cold_withheld':
        app.config['history'] = {'store_unverified_text': False}
    monkeypatch.setattr(recent_privacy, 'focused_target', lambda: recent_privacy.TargetPrivacy(reason, 'fixture'))
    if case == 'different_draft':
        stage = manager.stage_parked_hold
        monkeypatch.setattr(manager, 'stage_parked_hold', lambda *a, **kw: stage('Other.', **kw))
    if case == 'no_row':
        app._log_history(raw_text=text, display_text=text.strip(), mode='streaming')
        app._log_history = Mock()
    calls = []
    def transport(value, **kw):
        calls.append((value, kw['clipboard_fence']))
        if case == 'cold_password_change':
            store.conceal_delivery(value, 'password_field', 'fixture')
        if case == 'same_text_neighbor':
            store.add(text, text.strip(), mode='streaming')
        if case == 'deleted':
            store._conn.execute('DELETE FROM history')
            store._conn.commit()
        if case == 'changed_status':
            store.update_status(1, 'failed')
        if case == 'db_error':
            store.close()
        if case == 'exception':
            raise RuntimeError('unknown dispatch')
        if case == 'bare_false':
            return False
        if case in ('confirmed', 'unverified'):
            kw['delivery_observer'](clipboard.DeliveryOutcome(case))
            return True
        return Unsaveable(UnsaveableKind.CHANGED if case == 'changed' else UnsaveableKind.TIMEOUT,
                          preflight_refusal=case != 'changed')
    app._paste_preserving_clipboard = lambda value, **kw: typed_delivery.deliver(
        paste.paste_preserving_clipboard, app, value, paste_with_preservation_fn=transport,
        type_text_unicode_fn=Mock(side_effect=AssertionError('unexpected typing')),
        get_foreground_hwnd_fn=lambda: 41, **kw)
    try:
        mic_score.deliver_with_history(session, session._deliver_final, text, None, 1., 0)
        assert calls == [(text, True)]
        if case in ('confirmed', 'unverified'):
            assert not manager.has_parked_hold
        else:
            assert manager.has_parked_hold
            assert manager.draft_document.text == ('Other.' if case == 'different_draft' else text)
            assert not getattr(app, '_paste_again_text', '')
        if case == 'db_error':
            return
        rows = sorted(store.recent(), key=lambda row: row['id'])
        if case == 'deleted':
            assert not rows
            return
        expected = 'recovered' if case in ('timeout', 'changed', 'same_text_neighbor', 'cold_timeout') else (
            'failed' if case == 'changed_status' else 'success')
        assert [(r['id'], r['status']) for r in rows] == [(1, expected)] + (
            [(2, 'success')] if case == 'same_text_neighbor' else [])
        hidden = case in ('redacted', 'cold_withheld', 'cold_password_change')
        assert rows[0]['display_text'] == ('' if hidden else text.strip())
        if case.startswith('cold_'):
            assert rows[0]['privacy_reason'] == ('password_field' if case == 'cold_password_change' else reason)
            if hidden:
                assert not rows[0]['raw_text']
    finally:
        if case != 'db_error':
            store.close()


def test_reconcile_only_status_of_retained_row(tmp_path):
    store = HistoryManager(tmp_path / 'fixture.db')
    try:
        def snapshot():
            return {r['id']: dict(r) for r in store.recent()}
        for _ in range(2):
            store.add('Synthetic raw', 'Synthetic.', mode='streaming', privacy_reason='unverified_target')
        hidden = store.add('', '', mode='streaming', privacy_reason='unverified_target', store_unverified_text=False)
        before = snapshot()
        assert not store.mark_stream_recovered(hidden, '')
        assert not store.mark_stream_recovered(1, 'Another.')
        assert store.mark_stream_recovered(1, 'Synthetic.')
        assert not store.mark_stream_recovered(1, 'Synthetic.')
        before[1]['status'] = 'recovered'
        assert snapshot() == before
    finally:
        store.close()
