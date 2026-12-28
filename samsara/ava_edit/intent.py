"""How the user asks for an edit, and how they apply one.

Selection requests match the whole utterance after leading fillers, in Ava
or command mode. Explicit selection words use the teaching vocabulary. Bare
references use the shared selection-first resolver.
Other staged edit instructions retain detect_stage_reference's existing rule:
an opening edit verb plus a reference to the staged dictation.

Requiring both is what keeps this off ordinary Ava turns: "what did I just
say" refers to the text but is not an edit; "make me a coffee" opens with an
edit verb but refers to nothing.

"apply" is whole-utterance only, like every other control word in this
codebase (is_scratch_that, classify_reply, the switch words). "I'll apply
for the job" is dictation, not a command, and a quoted "apply" is payload.
"""

from __future__ import annotations

import re

from samsara.session_modes import detect_stage_reference

#: Opening verbs that mean "change the text I just dictated". Single-verb
#: only -- v1 does not do compound multi-step instructions (see the prompt's
#: explicit exclusions), and this list is the shape of that limit.
EDIT_VERBS = frozenset({
    "make", "fix", "change", "rewrite", "reword", "rephrase", "shorten",
    "lengthen", "correct", "tidy", "clean", "capitalise", "capitalize",
    "simplify", "formalise", "formalize", "punctuate", "trim", "tighten",
    "polish", "expand", "edit", "reformat",
})

#: Stripped before the first word is read, so "um, make that shorter" and
#: "ava, fix that" both open with their verb. Same family of fillers
#: session_modes strips for its own whole-utterance matching.
_LEADING_FILLERS = frozenset({
    "um", "uh", "er", "ah", "so", "ok", "okay", "now", "please", "ava",
    "hey", "and", "then",
})

#: The whole utterance that applies a staged proposal. "apply" alone is the
#: word the chip names; the longer forms are what people actually say.
APPLY_UTTERANCES = frozenset({
    "apply", "apply it", "apply that", "apply the edit", "apply the change",
    "apply the changes", "do it", "make it so",
})

#: The whole utterance that throws a staged proposal away. "scratch that"
#: is deliberately NOT here: while a proposal is staged, "scratch that"
#: still means the session's scratch-that, and nothing has been applied for
#: it to undo -- so discarding must have its own words.
DISCARD_UTTERANCES = frozenset({
    "no", "nope", "no thanks", "never mind", "nevermind", "cancel",
    "discard", "discard the edit", "forget it", "leave it", "don't", "do not",
})

#: chr(), not literals: this repo keeps sources pure ASCII because
#: non-ASCII literals have caused encoding trouble on this machine
#: (same reason session_modes.py builds its chip glyphs with chr()).
_QUOTES = "\"`" + "".join(chr(c) for c in
                          (0x2018, 0x2019, 0x201C, 0x201D, 0x00AB, 0x00BB))
_TRIM = ".,!?;: \t\r\n"
_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)


def _normalize(text: str) -> str:
    return " ".join((text or "").lower().split()).strip(_TRIM)


def _without_politeness(whole):
    while True:
        head, separator, tail = whole.rpartition(" ")
        if not separator or tail not in {"please", "thanks"}:
            return whole
        whole = head.rstrip(_TRIM)


def _selection_sources():
    from samsara.teach_patterns import _SOURCE_KEYWORD_TO_KIND
    return tuple(dict.fromkeys(
        [key for key, kind in _SOURCE_KEYWORD_TO_KIND.items() if kind == "selection"]
        + ["paragraph", "passage", "text", "highlighted"]
    ))


def _is_quoted(text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return False
    return any(q in raw for q in _QUOTES) or raw[:1] == "'" or raw[-1:] == "'"


def _first_word(text: str) -> str:
    for word in _WORD_RE.findall((text or "").lower()):
        if word not in _LEADING_FILLERS:
            return word
    return ""


def is_edit_request(text: str) -> bool:
    """True when this Ava utterance asks for an edit to the staged text.

    Both conditions, never one: an edit verb in first position (after
    fillers) AND session_modes' own stage-reference test.
    """
    if not (text or "").strip() or _is_quoted(text):
        return False
    # Reading captures the selection but is not an edit request.
    if selection_instruction(text) == "read selection":
        return False
    if selection_request(text) is not None or selection_edit_parts(text) is not None:
        return True
    # Cleanup aliases are whole requests. The broad stage-reference rule must
    # not reclaim a rejected suffix such as "clean this up later" (1036b).
    return (_first_word(text) in EDIT_VERBS - {"clean", "tidy", "punctuate"}
            and detect_stage_reference(text))


def selection_phrases() -> dict[str, tuple[str, ...]]:
    """Whole requests grouped by instruction; reuse the teaching vocabulary."""
    sources = _selection_sources()
    articles = ("", "the ", "this ", "that ")
    groups = {}
    for verb in sorted(EDIT_VERBS):
        explicit = [f"{verb} {article}{source}{tail}"
                    for source in sources for article in articles
                    for tail in ("", " up") if not tail or verb in {"clean", "tidy", "fix"}]
        if verb in {"clean", "tidy"}:
            explicit += [f"{verb} up {article}{source}"
                         for source in sources for article in articles]
        groups[f"{verb} selection"] = tuple(explicit)
        bare = [f"{verb} {ref}{tail}" for ref in ("this", "that", "it")
                for tail in ("", " up") if not tail or verb in {"clean", "tidy", "fix"}]
        if verb in {"clean", "tidy"}:
            bare += [f"{verb} up {ref}" for ref in ("this", "that", "it")]
            bare += [f"{verb} up"]
        groups[f"{verb} this"] = tuple(bare)
    groups["clean up the draft"] = (
        "clean up the draft", "clean up everything", "clean up the whole draft",
    )
    groups["clean up the last sentence"] = ("clean up the last sentence", "clean up last sentence")
    groups.update(selection_verb_phrases())
    return groups


LANGUAGES = dict(zip(
    "english spanish french german italian portuguese dutch polish japanese chinese korean russian arabic".split(),
    "en es fr de it pt nl pl ja zh ko ru ar".split(),
))


def selection_verb_phrases() -> dict[str, tuple[str, ...]]:
    sources = [f"{article}{key}" for key in _selection_sources()
               for article in ("", "the ", "this ", "that ")]
    refs = sources + ["this"]
    groups = {
        "read selection": tuple(f"read {ref}" for ref in refs) + ("read that back",),
        "translate selection": tuple(f"translate {ref}" for ref in refs),
        "summarize selection": tuple(f"summarize {ref}" for ref in refs) + ("sum this up",),
        "summarize and replace": ("summarize and replace",) + tuple(
            f"summarize {ref} and replace" for ref in refs),
    }
    for language in LANGUAGES:
        groups[f"translate selection to {language}"] = tuple(
            f"translate {ref} to {language}" for ref in refs)
    return groups


def selection_action(text: str) -> "tuple[str, str] | None":
    """Only the three selection operations; never a staged-draft edit."""
    instruction = selection_instruction(text)
    if instruction == "read selection":
        return "read", ""
    if instruction and instruction.startswith("translate selection"):
        return "translate", instruction.partition(" to ")[2]
    if instruction in {"summarize selection", "summarize and replace"}:
        return "summarize", "replace" if instruction.endswith("replace") else "below"
    return None


def selection_request(text: str) -> "str | None":
    """Explicit selection or bare referent, with no trailing payload."""
    instruction = selection_instruction(text)
    if instruction in {"clean up the draft", "clean up the last sentence"}:
        return "draft"
    if instruction is not None:
        if instruction in selection_verb_phrases():
            return "selection"
        if instruction.endswith(" this"):
            parts = selection_edit_parts(text)
            if parts and parts[1]:
                return None  # A complete pronoun edit keeps the automatic target.
        return "selection" if instruction.endswith(" selection") else "bare"
    return None


def draft_cleanup_scope(text: str, *, allow_bare_referents=True) -> "str | None":
    """Only whole cleanup requests; embedded or quoted instructions stay text."""
    instruction = selection_instruction(text)
    if instruction not in {"clean this", "clean up the draft", "clean up the last sentence"}:
        return None
    if not allow_bare_referents and instruction == "clean this" and _unadorned_request(text) != "clean up":
        return None
    return "last sentence" if "last sentence" in _normalize(text) else "everything"


def _unadorned_request(text):
    words = _normalize(text).split()
    while words and words[0].strip(_TRIM) in _LEADING_FILLERS:
        words.pop(0)
    return _without_politeness(" ".join(words))


def selection_instruction(text: str) -> "str | None":
    """Canonical instruction for a whole request, after leading fillers."""
    if _is_quoted(text):
        return None
    whole = _unadorned_request(text)
    for instruction, phrases in selection_phrases().items():
        if whole in phrases:
            return instruction
    # A whole translation request with an unsupported language still asks once.
    head, separator, language = whole.partition(" to ")
    if separator and language and head in selection_verb_phrases()["translate selection"]:
        return "translate selection"
    dynamic = selection_edit_parts(text)
    return dynamic[0] if dynamic else None


def selection_edit_parts(text):
    """A leading edit verb, text referent and optional trailing instruction.

    Only verbs needing a complement accept arbitrary suffixes. Cleanup stays
    whole-request only, so an embedded 'clean this up later' stays dictation.
    """
    if _is_quoted(text):
        return None
    whole = _unadorned_request(text)
    if whole in APPLY_UTTERANCES:
        return None
    for instruction, aliases in selection_phrases().items():
        verb = instruction.split()[0]
        if verb not in {"make", "change", "edit", "reformat", "rewrite", "reword", "rephrase"}:
            continue
        for alias in sorted(aliases, key=len, reverse=True):
            if whole == alias or whole.startswith(alias + " "):
                return instruction, whole[len(alias):].strip()
    return None


def is_apply_utterance(text: str) -> bool:
    """Whole-utterance only, and never inside quotation marks."""
    if _is_quoted(text):
        return False
    return _without_politeness(_normalize(text)) in APPLY_UTTERANCES


def is_discard_utterance(text: str) -> bool:
    """Whole-utterance only, and never inside quotation marks."""
    if _is_quoted(text):
        return False
    whole = _normalize(text)
    return whole in DISCARD_UTTERANCES or _without_politeness(whole) in DISCARD_UTTERANCES


def explicit_target(text):
    """Target words only; this does not broaden deterministic edit matching."""
    normalized = _normalize(text)
    if re.search(r'\blast sentence\b', normalized):
        return 'last_sentence'
    if re.search(r'\b(what i just said|last dictation|just dictated)\b', normalized):
        return 'last_dictation'
    if re.search(r'\b(draft|whole draft|everything)\b', normalized):
        return 'draft'
    if selection_request(text) == "selection":
        return 'selection'
    # Generic nouns such as "text" only denote a selection in the whole
    # grammar above. Preserve the existing explicit conversational references.
    from samsara.teach_patterns import _SOURCE_KEYWORD_TO_KIND
    if any(re.search(r'\b' + re.escape(key) + r'\b', normalized)
           for key, kind in _SOURCE_KEYWORD_TO_KIND.items() if kind == 'selection'):
        return 'selection'
    return None


def edit_target(text):
    return explicit_target(text) or 'auto'


def cleanup_instruction(text):
    """One conservative normalizer. Specific instructions stay verbatim.

    Only the bounded cleanup aliases may use 747's homophone/pause floor.
    Punctuation-only/tone/translation instructions must never inherit it.
    """
    canonical = selection_instruction(text)
    cleanup = (canonical is not None and _first_word(text) in {'clean', 'tidy', 'fix', 'correct', 'punctuate'}
               and selection_edit_parts(text) is None)
    if not cleanup:
        return False, text
    from samsara.ava_edit.selection import DEFAULT_INSTRUCTION
    return True, DEFAULT_INSTRUCTION
