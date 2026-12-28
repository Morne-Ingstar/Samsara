"""Display text and delivery state for History rows."""
import re

UNVERIFIED_LABEL = 'Not confirmed'  # PLACEHOLDER COPY (1533)
UNVERIFIED_WARNING = 'Could not confirm where the words were typed.'


def recoverable(row):
    return row.get('privacy_reason') == 'unverified_target' and bool(
        str(row.get('display_text') or row.get('raw_text') or '').strip())


def text_is_withheld(row):
    return bool(row.get('privacy_reason')) and not recoverable(row)


def _normalise_words(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text.casefold()).strip()


def is_corrected(row: dict) -> bool:
    """Whether post-processing changed the recognised words of a visible dictation."""
    if row.get('entry_type') != 'dictation' or text_is_withheld(row):
        return False
    raw = str(row.get('raw_text') or '')
    shown = str(row.get('display_text') or '')
    if not raw.strip() or not shown.strip():
        return False
    return _normalise_words(raw) != _normalise_words(shown)


def display_text(row, text, no_speech):
    if text_is_withheld(row):
        # PLACEHOLDER COPY (1042): explain redaction without exposing any words.
        return ('Text hidden for a password field' if row['privacy_reason'] == 'password_field'
                else 'Text hidden because the target could not be verified')
    if no_speech:
        return 'No speech detected'
    if text.startswith('[FAILED] '):
        return 'Transcription failed: ' + text[len('[FAILED] '):]
    return ' '.join(text.split()) or 'No text was saved for this recording'
