"""Ava requests that need no AI model: playlists, tickets and the shop sign.

parse_quick_intent() is pure. consume() is the hookup: it claims only a whole
matching sentence and runs it in Ava's ordered worker lane, so it works with
Ava's provider off and "ava cancel" drops a late answer. Playback goes through
execute_canonical(), the same policy gate a spoken command uses.
"""
import re

_POLITE = r"(?:ava )?(?:please |can you |could you |would you )?(?:please )?"
_VERB = (r"(?:switch(?: over)? to|change to|put on|throw on|play|start"
         r"|i want to (?:hear|listen to)|i'd like to (?:hear|listen to))")
_END = r"(?: on spotify)?(?: please)?"
_PLAYLIST = re.compile(
    rf"{_POLITE}(?:{_VERB} (?:(?:the |my )?playlist (?:called |named )?(?P<after>.+?)"
    r"|(?:the |my )?(?P<before>.+) playlist)"
    r"|(?:switch|change) (?:the |my )?playlists? to (?:the |my )?(?P<changed>.+?)"
    rf"|(?:put|throw) (?:the |my )?(?P<around>.+) playlist on){_END}")
_NAME = re.compile(rf"{_POLITE}{_VERB} (?:the |my )?(?P<name>.+?){_END}")
# Not names: "play a playlist", "switch to the tab with my playlist".
_NOT_A_NAME = re.compile(r"(?:.* )?(?:a|an|the|my|our|your|this|that|any|some|another|next|previous|last|new)")

_TICKETS = r"(?:(?:my|our|the) )?(?:current )?(?:open )?(?:current )?tickets"
_OVERVIEW = re.compile("|".join((
    rf"how are {_TICKETS}(?: (?:doing|going|looking|coming along))?",
    rf"(?:how is|hows|how's) (?:the |our )?work (?:coming along|coming|going)(?: (?:on|with) {_TICKETS})?",
    rf"(?:(?:what is|what's|whats) )?(?:the )?status (?:of|on) {_TICKETS}",
    r"(?:(?:what is|what's|whats) (?:the |my |our )?)?tickets? (?:status|overview)",
    rf"(?:what is|what's|whats) (?:happening|going on) with {_TICKETS}",
    r"how many (?:open tickets(?: (?:do i have|are there))?|tickets (?:are open|do i have))",
    r"(?:(?:give me|can i get) )?(?:a |an )?tickets? update",
    rf"what do {_TICKETS} look like",
    r"(?:what is|what's|whats|what tickets are|which tickets are) waiting (?:on|for) me",
)))
_SHOP_COMMAND = re.compile(
    r"(?:please,? )?"
    r"(?:(?P<close>put the closed sign up|close up shop|we're closed|stop all work)"
    r"|(?P<open>take the closed sign down|put the open sign up|open shop|we're open(?: again)?))"
    r"(?: (?:rest of the day|for today|for the day))?(?:,? please)?")
_SHOP_STATUS = {"closed": "Yes, we're closed.", "open": "No, we're open."}
_SHOP_UNREACHABLE = "I couldn't reach the sign, so nothing has changed."


def _normalise(utterance):
    text = (utterance or "").casefold().replace("\u2019", "'")
    return " ".join(re.sub(r"[^\w\s'&-]+", " ", text).split())


def parse_quick_intent(utterance):
    """Return a quick action, or None when the sentence is anything else.

    "library_name" means no one said "playlist": the caller must find that
    exact name in the music library first, or "switch to chrome" is stolen.
    """
    phrase = _normalise(utterance)
    if not phrase or len(phrase) > 160:
        return None
    # Keep questions and sentence breaks out of the write allowlist.
    shop_phrase = " ".join(utterance.casefold().replace("\u2019", "'").split())
    if shop_phrase.rstrip("?!.") == "are we closed":
        return {"action": "shop", "shop_action": "status"}
    match = _SHOP_COMMAND.fullmatch(shop_phrase.rstrip("!."))
    if match:
        return {"action": "shop", "shop_action": match.lastgroup}
    if _OVERVIEW.fullmatch(phrase):
        return {"action": "tickets_overview"}
    match = _PLAYLIST.fullmatch(phrase)
    if match:
        target = next(filter(None, match.groups()))
        return None if _NOT_A_NAME.fullmatch(target) else {"action": "playlist", "target": target}
    match = _NAME.fullmatch(phrase)
    return {"action": "library_name", "target": match["name"]} if match else None


def _in_library(app, name):
    from plugins.commands.music import _library_entries, _normalised_words
    words = _normalised_words(name)
    return sum(_normalised_words(entry["name"]) == words for entry in _library_entries(app)) == 1


def summarize_tickets(document):
    """Counts plus the newest ticket waiting on Morne. Bad data raises ValueError."""
    rows = document.get("tickets") if isinstance(document, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("invalid ticket data")
    if not rows:  # Cockpit up but its store missing is not "nothing to do".
        raise ValueError("empty ticket store")
    moving = sum(row.get("status") in ("working", "reopened") for row in rows)
    waiting = [row for row in rows if row.get("status") == "waiting"]
    # waiting_on is prose; a name later in it is usually someone else's step.
    mine = [row for row in waiting if re.match(r"(?:morne|owner)\b", str(row.get("waiting_on") or "").strip(), re.I)]
    waiting_elsewhere = len(waiting) - len(mine)
    waiting_text = (f"{waiting_elsewhere} is waiting on something else" if waiting_elsewhere == 1
                    else f"{waiting_elsewhere} are waiting on other things")
    counts = f"{waiting_text}, and {moving} {'is' if moving == 1 else 'are'} moving."
    if not mine:
        return f"Nothing needs you right now, Morne. {counts}"
    newest = max(mine, key=lambda row: str(row.get("updated") or ""))
    title = " ".join(str(newest.get("title") or "untitled").split())
    if len(title) > 90:
        title = title[:90].rsplit(" ", 1)[0]
    needs = "1 ticket needs" if len(mine) == 1 else f"{len(mine)} tickets need"
    return (f"{needs} you, Morne. Another {counts} "
            f"The latest one for you is {newest.get('id')}, {title}. "
            f"If you want it, say hey Ava, resume ticket {newest.get('id')}.")


def _quick_cockpit():
    """Use the existing loopback client with the quick-request timeout."""
    import requests
    from samsara.cockpit_client import CockpitClient

    def quick(method, url, **options):
        options["timeout"] = (1, 2)
        with requests.Session() as session:
            session.trust_env = False
            return session.request(method, url, **options)
    return CockpitClient(request=quick)


def fetch_tickets():
    return _quick_cockpit()._json("GET", "/api/tickets")


def _shop_state(client, action=None):
    if action is None:
        document = client._json("GET", "/api/shop")
    else:
        document = client._json("POST", "/api/shop", {"action": action})
    if (document.get("schema") != "cockpit.shop.v1"
            or document.get("state") not in ("open", "closed")
            or not {"since", "finishing", "other_pause"} <= document.keys()
            or type(document["finishing"]) is not int or document["finishing"] < 0):
        raise ValueError("invalid shop data")
    return document


def _shop_reply(app, turn_queue, action):
    from requests.exceptions import ConnectTimeout, RequestException
    from samsara.cockpit_client import CockpitError

    client = _quick_cockpit()
    before = _shop_state(client)["state"]
    if action == "status":
        return _SHOP_STATUS[before]
    target = "closed" if action == "close" else "open"
    if before == target:
        return f"We're already {target}."
    # The preflight read can finish after a cancellation. Check before writing.
    if not turn_queue.can_deliver(app):
        return None
    try:
        result = _shop_state(client, action)
    except CockpitError as exc:
        # A lost reply can hide a successful write. Read once and never retry it.
        if (not isinstance(exc.__cause__, RequestException)
                or isinstance(exc.__cause__, ConnectTimeout)):
            raise
        if not turn_queue.can_deliver(app):
            return None
        return _SHOP_STATUS[_shop_state(client)["state"]]
    if result["state"] != target:
        return _SHOP_STATUS[result["state"]]
    if action == "open":
        return "We're open."
    text = "Closed. Nothing new starts until you open."
    count = result["finishing"]
    if count:
        jobs = {1: "One job is", 2: "Two jobs are"}.get(count, f"{count} jobs are")
        text += f" {jobs} finishing safely."
    return text


def _shop_turn(app, ava, turn_queue, action):
    if not turn_queue.can_deliver(app):
        return
    try:
        text, kind = _shop_reply(app, turn_queue, action), "success"
    except ValueError:
        text, kind = _SHOP_UNREACHABLE, "warning"
    with turn_queue.ownership_lock(app):
        if text is None or not turn_queue.can_deliver(app):
            return
        spoken = ava.speak_as(app, text, source="SAMSARA")
        ava._set_turn_outcome(app, ("Shop sign" if spoken else "Shop sign answer not spoken",
                                    kind if spoken else "warning"))


def _tickets_turn(app, ava, turn_queue):
    try:
        text, kind = summarize_tickets(fetch_tickets()), "success"
    except ValueError:  # CockpitError and invalid JSON are ValueErrors too.
        text, kind = "I can't see your tickets right now. Nothing's lost, I just can't reach Cockpit.", "warning"
    with turn_queue.ownership_lock(app):
        if not turn_queue.can_deliver(app):
            return
        spoken = ava.speak_as(app, text, source="SAMSARA")
        ava._set_turn_outcome(app, ("Tickets" if spoken else "Ticket answer not spoken",
                                    kind if spoken else "warning"))


def _music_turn(app, ava, turn_queue, intent, generation, utterance):
    from samsara.command_registry import DispatchState
    from samsara.execution_policy import Route
    if not turn_queue.can_deliver(app):
        return
    executor = getattr(app, "command_executor", None)
    if executor is None:
        ava.speak_as(app, "Music commands aren't available.", source="SAMSARA")  # PLACEHOLDER COPY (1534)
        ava._set_turn_outcome(app, ("Music unavailable", "warning"))
        return
    command = "play playlist" if intent["action"] == "playlist" else "play music"
    result = executor.execute_canonical(command, app, route=Route.EXACT, generation=generation,
                                        args={"remainder": intent["target"]}, source_text=utterance)
    if not turn_queue.can_deliver(app):
        return
    if result.state is DispatchState.FAILED:
        # An unknown or ambiguous name was already answered by the handler.
        if not (result.detail.get("search_available") or result.detail.get("candidates")):
            ava.speak_as(app, "Spotify didn't start that one. You can ask me again.", source="SAMSARA")
        ava._set_turn_outcome(app, ("Music didn't start", "warning"))
        return
    ava._set_turn_outcome(app, ava._outcome_chip(app, ava._action_outcome(app, command, result)))


def consume(app, remainder, generation, on_done):
    """Claim a quick request before Ava's on/off check. False leaves it alone."""
    intent = parse_quick_intent(remainder)
    if intent is None or (intent["action"] == "library_name" and not _in_library(app, intent["target"])):
        return False
    from plugins.commands import ask_ollama as ava
    from samsara import ava_turn_queue

    def worker():
        ava._turn_local.speech = []
        ava._turn_local.spoken_text = []
        ava._turn_local.reply = None
        try:
            if intent["action"] == "tickets_overview":
                _tickets_turn(app, ava, ava_turn_queue)
            elif intent["action"] == "shop":
                _shop_turn(app, ava, ava_turn_queue, intent["shop_action"])
            else:
                _music_turn(app, ava, ava_turn_queue, intent, generation, remainder)
        finally:
            on_done()
    ava_turn_queue.submit(app, worker, generation, on_done)
    return True
