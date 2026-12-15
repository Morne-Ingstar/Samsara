"""Deterministic offline answers from the help already shipped with Samsara.

Matching is deliberately separate from command-lane admission in help_intents.
No query, profile, catalogue file or network is read or saved here.
"""
from dataclasses import dataclass
from functools import lru_cache
import re

from samsara.help_terms import CHAPTERS, PAGE_HELP, TERMS, chapter_text


_STOP = frozenset("a an the i my me do does can could how where what is are s "
                  "there to for of and or in on with it its this that please "
                  "choose settings help".split())
_CHAPTER_STOP = _STOP - {'settings', 'help'}

_MANUAL_QUESTION = re.compile(
    r"^(i need help with|how (?:do|can) i|where (?:do i|can i|is|are)|where's)\s+(.+)$"
)
_LOCAL_LINK_HELP = {'documentation': 'help', 'discord': 'support', 'support': 'support'}


def _tokens(text, stop=_STOP):
    return tuple(t for t in re.findall(r"[a-z0-9]+", str(text).casefold()) if t not in stop)


def short_summary(body):
    sentence = re.split(r'(?<=[.!?])\s+', body.strip(), maxsplit=1)[0]
    if len(sentence) <= 180:
        return sentence
    return sentence[:176].rsplit(' ', 1)[0].rstrip(' ,;:') + '…'


@dataclass(frozen=True)
class HelpEntry:
    kind: str
    id: str
    title: str
    body: str
    aliases: tuple[str, ...] = ()

    @property
    def summary(self):
        return short_summary(self.body)


@dataclass(frozen=True)
class RankedEntry:
    entry: HelpEntry
    score: float


@lru_cache(maxsize=1)
def entries():
    # Import only packaged constants, never a window or the live resolvers.
    from samsara.help_intents import TARGETS
    from samsara.ui.quick_reference_qt import _MODE_DESCRIPTIONS
    result = [HelpEntry('term', key, term.title, term.body)
              for key, term in TERMS.items()]
    result.extend(HelpEntry('page', name, name + ' help', body)
                  for name, body in PAGE_HELP.items())
    for mode, body in _MODE_DESCRIPTIONS.items():
        key = mode.name.casefold()
        # These two substitutions are the only dynamic slots in the static prose.
        body = body.replace('{commit_help}', '').replace('{submit_help}', '')
        body = ' '.join(body.split())
        # PLACEHOLDER COPY (1135): names for existing Quick Reference sections.
        title = 'Hands-free dictation mode' if key == 'dictate' else key.capitalize() + ' mode'
        result.append(HelpEntry('quick_reference', key, title, body))
    for key, target in TARGETS.items():
        # A search result explains destinations; it never follows a web link or
        # runs a command, even when a target happens to be an external action.
        title = target.topics[0].removeprefix('the ').capitalize()
        # PLACEHOLDER COPY (1135); all topic/task words come from 943's table.
        body = title + ': ' + '; '.join(target.tasks) + '.'
        result.append(HelpEntry('place', key, title, body, target.topics + target.tasks))
    return tuple(result)


@lru_cache(maxsize=1)
def manual_entries():
    return tuple(HelpEntry('chapter', key, title, body, aliases)
                 for key, (title, body, aliases) in CHAPTERS.items())


def _exact_heading(entry, words):
    return any(words == _tokens(name, _CHAPTER_STOP) for name in (entry.title, *entry.aliases))


def search(query, *, limit=3, chapters=False):
    """Rank useful lexical matches; generic or unrelated questions get no hit.

    Coverage prevents one incidental word in a long question from choosing a
    destination. Stable source order resolves ties; no fuzzy/domain guessing.
    """
    stop = _CHAPTER_STOP if chapters else _STOP
    words = _tokens(query, stop)
    wanted = set(words)
    if not wanted:
        return ()
    ranked = []
    source = manual_entries() if chapters else entries()
    explained_titles = {_tokens(e.title) for e in source if e.kind in {'term', 'page'}}
    for entry in source:
        title = _tokens(entry.title, stop)
        if entry.kind == 'place' and title in explained_titles:
            continue
        body = _tokens(' '.join((entry.body, *entry.aliases)), stop)
        heading_words = set(title)
        exact = chapters and _exact_heading(entry, words)
        overlap = wanted & set(title + body)
        if chapters:
            heading_words.update(_tokens(' '.join(entry.aliases), stop))
            prefixes = {word for word in wanted if len(word) >= 3
                        and any(heading.startswith(word) for heading in heading_words)}
            overlap.update(prefixes)
            heading_match = bool(prefixes or heading_words & wanted)
        else:
            heading_match = bool(title and heading_words <= wanted)
        coverage = len(overlap) / len(wanted)
        if coverage < .5 or not overlap:
            continue
        # A single generic word in body prose is too weak for an answer.
        title_hits = len(wanted & set(title))
        if len(overlap) < 2 and not heading_match:
            continue
        title_phrase = bool(title) and (' ' + ' '.join(title) + ' ') in (' ' + ' '.join(words) + ' ')
        pairs = set(zip(words, words[1:])) & set(zip(body, body[1:]))
        score = coverage * 10 + title_hits * 3 + title_phrase * 5 + min(len(pairs), 3)
        if exact:
            score += 30
            if title == words:
                score += 5
        ranked.append(RankedEntry(entry, score))
    # Prefer explanations over navigation metadata at equal strength.
    priority = {'term': 0, 'page': 1, 'quick_reference': 2, 'place': 3, 'chapter': 0}
    ranked.sort(key=lambda hit: (-hit.score, priority[hit.entry.kind]))
    return tuple(ranked[:max(0, limit)])


def manual_answer(request, intent, *, allow_choices=True):
    """Resolve a manual chapter, or offer choices when the caller allows it."""
    chapter_id = _LOCAL_LINK_HELP.get(intent.target)
    if intent.target == 'hands_free' and intent.topic == 'dictate without holding a key':
        chapter_id = 'hands-free'
    if chapter_id:
        return next(entry for entry in manual_entries() if entry.id == chapter_id)
    question = _MANUAL_QUESTION.match(request)
    if intent.target != 'unknown' or question is None:
        return None

    frame, topic = question.groups()
    hits = search(topic, chapters=True)
    words = _tokens(topic, _CHAPTER_STOP)
    exact = [hit.entry for hit in hits if _exact_heading(hit.entry, words)]
    if len(exact) == 1:
        return exact[0]
    if not allow_choices:
        return None
    subjects = {hit.entry.id for hit in hits
                if set(_tokens(hit.entry.title, _CHAPTER_STOP)) <= set(words)}
    if frame == 'i need help with' or len(subjects) > 1 or (hits and not search(request)):
        return HelpEntry('chapter_search', '', 'Offline manual', topic)
    return None


def answer_request(app, request, intent):
    """Called only after 943/608 have admitted a whole help request."""
    manual = manual_answer(request, intent)
    if manual is not None:
        from plugins.commands.core_utils import speak_if_available
        from samsara.ui.context_help_qt import open_help_entry
        config = getattr(app, 'config', {})
        reply = (short_summary(chapter_text(manual.id, config)) if manual.kind == 'chapter'
                 else 'Choose a chapter in the offline manual.')
        open_help_entry(app, manual)
        speak_if_available(app, reply)
        return True
    definition = re.match(r"^what(?: is|'s)\s+", request)
    if intent.target not in {'unknown', 'confusion'} and not definition:
        return False
    hits = search(request)
    if not hits:
        return False
    # Exact definition phrases change only when an explanation exists, not a
    # loose body match. Other exact 943 destinations retain their old behavior.
    if intent.target not in {'unknown', 'confusion'}:
        topic = set(_tokens(request[definition.end():]))
        hits = tuple(h for h in hits if h.entry.kind == 'term'
                     and topic == set(_tokens(h.entry.title)))
        if not hits:
            return False
    from plugins.commands.core_utils import speak_if_available
    from samsara.ui.context_help_qt import open_help_entry
    best = hits[0]
    if best.entry.kind == 'term':
        from samsara.help_terms import explanation
        reply = short_summary(explanation(best.entry.id, getattr(app, 'config', {})).body)
    else:
        reply = best.entry.summary
    open_help_entry(app, best.entry)
    speak_if_available(app, reply)
    return True


def show_entry(app, entry):
    """UI-thread implementation of context_help_qt's single public opener."""
    if entry.kind in {'chapter', 'chapter_search'}:
        from samsara.ui.offline_manual import show_manual
        if entry.kind == 'chapter':
            show_manual(app, chapter_id=entry.id)
        else:
            show_manual(app, query=entry.body)
        return
    from samsara.help_terms import HelpTerm
    from samsara.ui.context_help_qt import ExplanationCard, HelpController
    if entry.kind == 'quick_reference':
        from samsara.ui.quick_reference_qt import QuickReferenceQt
        wrapper = getattr(app, '_quick_reference_qt', None)
        if wrapper is None:
            wrapper = app._quick_reference_qt = QuickReferenceQt(app)
        # Already on the UI thread: finish initialization before touching it.
        if wrapper._window is None:
            wrapper._init_window()
        else:
            wrapper._window.refresh()
        window = wrapper._window
        if not hasattr(window, '_voice_help'):
            window._voice_help = HelpController(window, lambda: app.config)
        controller = window._voice_help
        controller.dismiss(False)
        # refresh() discards the old body, including any previous explanation.
        card = ExplanationCard(controller)
        window._body_layout.insertWidget(1, card)
        window.show()
        controller.toggle(entry.id, window._refresh_btn, card, page=window,
                          term=HelpTerm(entry.id, entry.title, entry.body, None))
    elif entry.kind == 'page' and entry.id not in {'General', 'Dictation', 'Audio', 'Ava', 'Shortcuts', 'Help'}:
        from samsara.ui import qt_runtime
        app.show_main_window()

        def select():
            if not app.open_hub_page(entry.id):
                raise RuntimeError('Samsara could not open ' + entry.id)
            # open_hub_page itself posts selection. Queue the explanation only
            # after that callback, including the cold-window construction path.
            qt_runtime.post(lambda: app.main_window._window._local_page_help.open(app.main_window._window))

        qt_runtime.post(select)
        return
    else:
        from samsara.ui.settings_qt import SettingsQt
        wrapper = getattr(app, '_settings_qt', None)
        if wrapper is None:
            wrapper = app._settings_qt = SettingsQt(app)
        wrapper._show_preferences(entry.id if entry.kind == 'page' else 'Help')
        window = wrapper._window
        if entry.kind == 'page':
            local = window._local_page_help
            local.controller.dismiss(False)
            local.open(window._sidebar)
        else:
            page = window._stack.currentWidget()
            controller, card = page._offline_help, page._help_card
            controller.dismiss(False)
            term = None if entry.kind == 'term' else HelpTerm(entry.id, entry.title, entry.body, None)
            controller.toggle(entry.id, window._widgets['setupGuides'], card, page=page, term=term)
    from samsara.ui.window_activation import surface_requested
    surface_requested(window)
