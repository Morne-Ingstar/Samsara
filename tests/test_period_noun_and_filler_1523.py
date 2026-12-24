"""Regression coverage for spoken period and filler-only draft chunks."""

from unittest.mock import Mock

import pytest

from samsara import draft_reread
from samsara.formatting_tokens import apply_formatting_tokens
from samsara.session_modes import HandsFreeCommandMatch, PendingTextPolicy, UtteranceSignals
from tests.test_draft_delivery_text_814 import make_session


SENTENCE = "there's a period after let's and clean up didn't remove that period"


@pytest.mark.parametrize('prefix', (
    'a', 'the', 'that', 'this', 'one', 'every', 'each', 'another', 'no',
    'single', 'long', 'short', 'same', 'first', 'last',
))
def test_noun_period_stays_a_word(prefix):
    source = f'{prefix.upper()} Period.'
    assert apply_formatting_tokens(source) == source


@pytest.mark.parametrize('source, expected', (
    pytest.param(SENTENCE, SENTENCE, id='reported-noun-sentence'),
    ('period', '.'),
    ('the report period', 'the report.'),
    ('done, period', 'done.'),
    ('a period in quotes', '"a period"'),
    ('open quote a period close quote', '"a period"'),
    ('periods', 'periods'),
))
def test_period_and_wraps_are_idempotent(source, expected):
    assert apply_formatting_tokens(source) == expected
    assert apply_formatting_tokens(expected) == expected


@pytest.mark.parametrize('split', [False, True])
def test_draft_preserves_both_nouns_through_delivery(monkeypatch, split):
    app, manager, _, _ = make_session(monkeypatch, single_line=False)
    app._apply_formatting_tokens.side_effect = apply_formatting_tokens
    before, after = SENTENCE.split('period', 1)
    chunks = (before.rstrip(), 'period' + after) if split else (SENTENCE,)
    for chunk in chunks:
        assert manager._stage_dictate_chunk(chunk).kind == 'dictate_staged'
    expected = (SENTENCE if split else SENTENCE.capitalize()) + '.'
    assert manager.draft_document.text == expected
    assert manager.commit_pending_dictation().kind == 'dictate_committed'
    assert app._paste_preserving_clipboard.call_args.args[0] == manager.stage_buffer == expected


@pytest.mark.parametrize('chunk', ['Um.', 'Uh...'])
def test_filler_chunk_leaves_draft_audio_and_undo_untouched(monkeypatch, chunk):
    monkeypatch.setattr(draft_reread, 'speech_pcm', Mock(return_value=None))
    app, manager, _, smart = make_session(monkeypatch, single_line=False)
    assert manager._stage_dictate_chunk(SENTENCE).kind == 'dictate_staged'
    draft = manager.draft_document
    text, revision = draft.text, draft.revision
    audio = list(manager._dictate_pending_audio)
    undo = list(manager._stack.items_newest_first())
    app._apply_formatting_tokens.reset_mock()
    smart.reset_mock()

    assert manager._stage_dictate_chunk(chunk, audio_ref=object()).kind == 'empty'
    assert manager.draft_document is draft
    assert (draft.text, draft.revision) == (text, revision)
    assert manager._dictate_pending_audio == audio
    assert list(manager._stack.items_newest_first()) == undo
    app._apply_formatting_tokens.assert_not_called()
    smart.assert_not_called()


@pytest.mark.parametrize('chunk,config', [('...', {}), ('Uh...', {'cleanup_mode': 'verbatim'})])
def test_punctuation_only_decoder_output_and_verbatim_still_stage(monkeypatch, chunk, config):
    _, manager, _, _ = make_session(monkeypatch, config=config)
    assert manager._stage_dictate_chunk(chunk).kind == 'dictate_staged'
    assert manager.draft_document.text == chunk


@pytest.mark.parametrize('decoded, expected', (
    ('Period.', '.'), ('Comma.', ','), ('Question mark.', '?'), ('New line.', '\n'),
))
def test_standalone_spoken_formatting_still_edits_draft(monkeypatch, decoded, expected):
    _, manager, _, _ = make_session(monkeypatch)
    assert manager._stage_dictate_chunk("there's a").kind == 'dictate_staged'
    text = manager.draft_document.text
    phrase = decoded.lower().rstrip('.')
    manager._hands_free_command_probe_fn = lambda _: HandsFreeCommandMatch(
        decoded, phrase, PendingTextPolicy.PRESERVE)
    signals = UtteranceSignals(has_contiguous_speech=True, compression_ratios=(1.0,))
    assert manager.dispatch_utterance(decoded, signals).kind == 'hands_free_command_executed'
    assert manager.draft_document.text == text + expected
