"""1422b: attribute held text after decode using synthetic segments only."""
import ast
from pathlib import Path
import re
from threading import Event
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from samsara import decode_recovery, failure_reasons, hold_continuation, hold_text, streaming
from samsara.cleanup import clean_text
from samsara.formatting_tokens import apply_formatting_tokens_if_enabled
from samsara.number_format import format_spoken_numbers


@pytest.fixture(scope="module")
def text_methods():
    # The production facade owns these two pure formatting steps. Extract
    # their definitions without importing dictation or booting the app.
    source = Path(__file__).resolve().parents[1] / "dictation.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    app_class = next(node for node in tree.body
                     if isinstance(node, ast.ClassDef) and node.name == "DictationApp")
    names = {"process_transcription", "_apply_formatting_tokens"}
    methods = [node for node in app_class.body
               if isinstance(node, ast.FunctionDef) and node.name in names]
    namespace = {"re": re, "apply_formatting_tokens_if_enabled": apply_formatting_tokens_if_enabled}
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(source), "exec"), namespace)
    return {name: namespace[name] for name in names}


@pytest.fixture
def app(text_methods):
    # Ignore optional trailing delivery space so the punctuation is visible.
    app = NS(model_rate=16000, config={"add_trailing_space": False})
    for name, method in text_methods.items():
        setattr(app, name, method.__get__(app))
    app.dictionary_store = NS(apply_corrections=Mock(side_effect=lambda text: text))
    return app


@pytest.fixture
def stream_final(app, monkeypatch):
    session = NS(app=app, stop_event=Event(), cancel_event=Event(), on_final=Mock())
    worker = streaming.StreamingWorker(session)
    monkeypatch.setattr(worker, "_snapshot_audio", lambda: range(app.model_rate))
    monkeypatch.setattr(failure_reasons, "finish_streaming_if_empty", lambda *_: False)
    monkeypatch.setattr(streaming.diagnostics, "record", Mock())

    def run(chunks):
        def accepted_segments(*_args):
            # Keep production chunk assembly and the final edge guard. The
            # fake decoder supplies no PCM or word timestamps.
            kept = []
            for chunk in chunks:
                hold_text.append_chunk(kept, [NS(text=text) for text in chunk])
            segments = hold_text.guard_segments(app, kept)
            return decode_recovery.DecodedHold(segments=segments, info=NS(language="en"))

        monkeypatch.setattr(decode_recovery, "_transcribe", accepted_segments)
        worker._final_pass()
        session.on_final.assert_called_once()
        return (
            app.dictionary_store.apply_corrections.call_args.args[0],
            session.on_final.call_args.kwargs["raw_text"],  # after prose formatting
            session.on_final.call_args.args[0],
        )

    return run


@pytest.mark.parametrize(
    ("decoded", "formatted", "final"),
    [
        ("4:30", "4:30", "4:30."),
        ("four thirty", "4 30", "4 30."),
        ("4 30", "4 30", "4 30."),
        ("1425 Sunset", "1425 Sunset", "1425 Sunset."),
        ("fourteen twenty five Sunset", "14 25 Sunset", "14 25 Sunset."),
        ("14 25 Sunset", "14 25 Sunset", "14 25 Sunset."),
        ("4:30 p.m.", "4:30 p.m.", "4:30 p. m."),
        ("2031", "2031", "2031."),
        ("4.30", "4.30", "4.30."),
        ("14.25 sunset", "14.25 sunset", "14.25 sunset."),
    ],
    ids=["colon-time", "spoken-time", "spaced-time", "four-digit-address",
         "spoken-address", "spaced-address", "time-with-meridiem", "four-digit-year",
         "dotted-time", "dotted-address"],
)
def test_hold_numbers_keep_internal_punctuation(decoded, formatted, final, stream_final):
    assert format_spoken_numbers(decoded) == formatted
    assert stream_final(((decoded,),)) == (decoded, formatted, final)


@pytest.mark.parametrize(
    ("chunks", "joined", "formatted", "final"),
    [
        ((("we waited", " for the rain"),),
         "we waited for the rain", "We waited for the rain", "We waited for the rain."),
        ((("we waited.", " for the rain"),),
         "we waited. for the rain", "We waited. For the rain", "We waited. For the rain."),
        ((("we waited",), (" for the rain",), (" to stop",)),
         "we waited for the rain to stop", "We waited for the rain to stop",
         "We waited for the rain to stop."),
        ((("we waited.",), (" for the rain.",), (" to stop",)),
         "we waited. for the rain. to stop", "We waited. For the rain. To stop",
         "We waited. For the rain. To stop."),
        ((("we waited,",), (" for the rain",), (" to stop",)),
         "we waited, for the rain to stop", "We waited, for the rain to stop",
         "We waited, for the rain to stop."),
        ((("4.", "30"),), "4.30", "4.30", "4.30."),
    ],
    ids=["two-unpunctuated-segments", "two-with-decoder-period",
         "three-unpunctuated-chunks", "three-with-two-decoder-periods",
         "three-with-decoder-comma", "adjacent-segments-with-decoder-dot"],
)
def test_hold_segment_joins_preserve_internal_boundaries(chunks, joined, formatted, final, stream_final):
    assert stream_final(chunks) == (joined, formatted, final)


@pytest.mark.parametrize(
    ("decoded_holds", "cleaned_holds", "prepared_holds"),
    [
        (("we waited", "for the rain,", "to stop"),
         ("We waited.", "For the rain.", "To stop."),
         ("We waited. ", "For the rain. ", "To stop. ")),
        (("we waited...", "because it rained,"),
         ("We waited...", "Because it rained."),
         ("We waited... ", "because it rained, ")),
    ],
    ids=["completed-releases", "unfinished-release"],
)
def test_batch_continuation_at_release_boundaries(
    decoded_holds, cleaned_holds, prepared_holds, app, monkeypatch,
):
    app.config["add_trailing_space"] = True
    monkeypatch.setattr(hold_continuation, "_target", lambda: (1, (2,)))
    monkeypatch.setattr(hold_continuation, "time", NS(perf_counter=lambda: 100.0))
    for sequence, (decoded, cleaned, prepared) in enumerate(
        zip(decoded_holds, cleaned_holds, prepared_holds), start=1,
    ):
        app._hold_evidence_1121 = NS(hold_seq_id=f"{sequence}-synthetic")
        app._speech_presence_capture = NS(requested_at=100.0)
        text = clean_text(app.process_transcription(decoded))
        assert text == cleaned
        text = app._apply_formatting_tokens(text + " ")
        text = hold_continuation.prepare(app, text, decoded)
        assert text == prepared
        hold_continuation.remember(app, text, delivered=True)

    assert app._hold_continuation_1213.sequence == len(decoded_holds)
