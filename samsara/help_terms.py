"""Six packaged explanations. Callers supply current config; no I/O or glossary fetch."""
from dataclasses import dataclass

from samsara.onboarding.guidance_facts import facts_from_config
from samsara.support_feedback import DOCUMENTATION_URL


@dataclass(frozen=True)
class HelpTerm:
    id: str
    title: str
    body: str
    guide: str | None


# PLACEHOLDER COPY (932): approved design copy, not owner-authored final copy.
# PLACEHOLDER COPY (1127): canonical feature names.
# PLACEHOLDER COPY (1331): shared by the Microphone row and its voice shortcut.
MICROPHONE_HELP = "Choose the microphone Samsara listens to."

TERMS = {
    'command-reference': HelpTerm('command-reference', 'Command Reference',
        'Command Reference shows what to say to use a voice command. Search for an action, then select a command to see its exact wording.', 'commands/'),
    'wake-word': HelpTerm('wake-word', 'Wake word',
        'Say “{phrase}” to make Samsara listen for one command. To set it up, open Settings > Dictation > Wake word setup.', 'hands-free/#wake'),
    # PLACEHOLDER COPY (1480): use the Settings label in both directions.
    'hands-free': HelpTerm('hands-free', 'Hands-free',
        'Hands-free lets you speak commands or turn speech into text without holding a key. '
        'Turn on Hands-free mode in Settings > Dictation. Choose its key or mouse button '
        'in Settings > Shortcuts and select toggle.', 'hands-free/#sessions'),
    'listening-display': HelpTerm('listening-display', 'Listening display',
        'The on-screen display that shows what Samsara is doing while you speak. Compact is the small status display; Full is the larger dictation display. Choose your display in Settings.', 'settings/#ui.listening_display'),
    'command-packs': HelpTerm('command-packs', 'Command packs',
        'Groups of commands you can turn on or off. A command in a pack that is off cannot run until you turn that pack on. Opening this explanation does not change your packs.', 'commands/'),
    'ava': HelpTerm('ava', 'Ava',
        "Samsara's AI assistant. Availability depends on your Ava setup. Some features use a local model; others use the provider you configure. Open the Ava Setup Guide to see what is ready.", 'ava/#routes'),
}
_GUIDES = frozenset(term.guide for term in TERMS.values())

# PLACEHOLDER COPY (1024): local page help never supplies a browser destination.
PAGE_HELP = {
    'Home': 'Use the listening control to pause or resume. Open Commands to browse commands, or Help for offline explanations, Quick Reference and recovery tools.',
    'General': 'In General, you can change the size of text and buttons and how Samsara looks. Choose Interface size and Theme, then select Apply.',
    'Dictation': 'Dictation turns what you say into text. Turn on Hands-free mode to use its shortcut. Use Hands-free sends to choose when text goes into your app.',
    'Audio': 'In Audio, you can choose which sounds and spoken replies you hear. Use Feedback sounds and Voice feedback, then select Apply.',
    'Ava': 'Choose and set up your assistant. Availability depends on your configured provider and permissions. Apply saves changes.',
    'Shortcuts': 'Choose shortcuts for dictation and commands. Use Hands-free mode to choose its key or mouse button and how it works. Apply saves changes.',
    'Help': 'Open an offline explanation or Quick Reference without a microphone or Internet connection. Setup guides, support and diagnostics remain below. Web links open only when you select them.',
    'History': 'Review earlier dictation here. Opening history does not dictate or run a command.',
    'Dictionary': 'Add words and preferred spellings to improve recognition.',
    'Memos': 'Review saved memos here.',
    'Snippets': 'Manage reusable text here.',
    'Voice help': 'Review voice troubleshooting and microphone guidance here. You can use these controls while the microphone is off.',
}


# PLACEHOLDER COPY (1487): shipped manual. The T74 feature map is the coverage
# checklist; the controls and examples follow the current app and guides.
CHAPTERS = {
    'dictation': ('Dictation',
        '{dictation_example} Put the cursor where you want the words before you start speaking.\n\n'
        'Use Settings > Shortcuts to change the recording shortcut, or Settings > Dictation to choose when text is sent.',
        ('dictate', 'dictating', 'start dictating', 'start dictation', 'hold to talk', 'speech to text', 'turn speech into text')),
    'text-delivery': ('Sending text',
        'Put the cursor in the app where you want your words to appear. Try a short sentence before dictating a longer passage.\n\n'
        'In Settings > Dictation, Hands-free sends controls whether words go in as you speak or wait until you say your send word. {send_example}\n\n'
        'If no text appears, check the cursor and try a regular text field. History can help you find a recent dictation.',
        ('paste text', 'type words', 'send my words', 'hands-free sends', 'text did not appear', 'typing')),
    'pauses': ('How long you can pause',
        'To give yourself more time between words, open Settings > Dictation > How long you can pause. '
        'Choose a longer pause and use Try it to check it before applying the change.\n\n'
        'This control affects hands-free, wake word and commands. Held dictation lasts until you release the recording key, even when you pause.',
        ("it stops listening before i've finished when i pause", 'stops listening when i pause',
         'pause longer', 'pause handling', 'give me more time to finish')),
    'hands-free': ('Hands-free',
        'Turn on Hands-free mode in Settings > Dictation. In Settings > Shortcuts, find Hands-free mode and choose Toggle to start and stop with a press.\n\n'
        '{send_example} Use Settings > Dictation > Hands-free sends to choose when your words are sent.',
        ('hands-free mode', 'start hands free', 'dictate without holding a key', 'dictate hands free',
         'dictate without holding a button', 'keep listening')),
    'wake-word': ('Wake word',
        '{wake_example}\n\n'
        'Open Settings > Dictation > Wake word setup to check the phrase and test recognition. Use a short command when the listening display prompts you.',
        ('jarvis', 'wake phrase', 'wake activation', 'start by voice', 'wake word setup')),
    'commands': ('Voice commands',
        'Use Command mode when you want Samsara to perform an action. Try “open files” to open File Explorer.\n\n'
        'Open Command Reference to find the exact wording for an action. Use Commands to manage command packs. An action in a disabled pack may be unavailable.\n\n'
        'Try “show numbers” to label available controls, then say “click” and the number you see.',
        ('commands', 'command reference', 'command mode', 'command packs', 'show numbers', 'find what to say')),
    'ava': ('Ava assistant',
        'Start with the Ava setup guide under Settings > Help > Choose guide. It shows which options are available in your setup.\n\n'
        'In a hands-free session, say “Ava mode” and then ask a question. Settings > Ava is where you choose a provider. Availability depends on your setup.',
        ('ava', 'ava mode', 'set up the assistant', 'ava setup', 'ask the assistant')),
    'ava-edit': ('Editing text with Ava',
        'Open Command Reference and search for “fix that” or “rewrite that” to check the available editing commands.\n\n'
        'Check which text you are editing and read the result before using it. Availability depends on how Ava is set up.',
        ('rewrite that', 'fix that', 'edit my dictation', 'edit text with ava', 'ai text editing')),
    'settings': ('Settings',
        'Open Settings and select a page or use the Settings search. General has the microphone, theme and interface size. Shortcuts has key and mouse bindings.\n\n'
        'Use Apply to save pending edits or Cancel to leave them unsaved. Interface size applies immediately. Use Ctrl+=, Ctrl+- or Ctrl+0 in an active Samsara window to change or reset the size.',
        ('preferences', 'interface size', 'change the theme', 'make the text bigger', 'find settings')),
    'help': ('Help and guides',
        'Open Settings > Help > Open offline manual. Search for a task or choose a chapter. The chapters work without an Internet connection.\n\n'
        'Choose guide also opens the tutorial, microphone and Ava setup, Quick Reference, and short explanations. Open Command Reference when you need the exact words to say for a command.',
        ('manual', 'offline manual', 'documentation', 'search the manual', 'find help', 'quick reference', 'tutorial')),
    'display': ('Listening display',
        'The listening display shows what Samsara is doing while you speak. In Settings > General, choose Compact for a small indicator or Full for a larger display.\n\n'
        'Choose an indicator position if it covers your work. Use Recover window on the General page if you cannot find the floating display.',
        ('indicator', 'compact display', 'full display', 'floating display', 'recover window', 'listening status')),
    'history': ('History and corrections',
        'Open History to find earlier dictation. Read the saved text before copying or using it again.\n\n'
        'Use Correct Last Dictation to review a recent result. For a name Samsara repeatedly misspells, use Dictionary.',
        ('dictation history', 'find what i dictated', 'previous dictation', 'correct last dictation', 'recover my words')),
    'dictionary': ('Dictionary',
        'Open Dictionary to add names, terms, or preferred spellings. Add the form you want Samsara to use.\n\n'
        'Dictate a short sentence with the word to see how it is recognized. If a whole phrase should expand into reusable text, use Snippets.',
        ('personal dictionary', 'custom words', 'vocabulary', 'add a word', 'teach it my name', 'fix a spelling')),
    'snippets': ('Snippets',
        'Open Snippets to manage text you use repeatedly, such as a sign-off. Give each snippet a distinct name.\n\n'
        'Try the insert command with the exact name, for example “insert sign off”, and check the result in a text field. Search Command Reference for the current wording.',
        ('saved phrases', 'reusable text', 'insert a snippet', 'save a phrase', 'text expansion')),
    'microphone': ('Microphone',
        'Open Settings > General to choose the microphone Samsara listens to. Select the same device you intend to speak into.\n\n'
        'Open Settings > Help > Choose guide > Microphone setup to test it. If you later switch devices, test again before tuning wake-word detection.',
        ('mic', 'microphone setup', 'check my mic', 'test my microphone', 'cannot hear me')),
    'audio': ('Audio',
        'Open Settings > Audio to choose feedback sounds and spoken replies. Feedback sounds and Voice feedback are separate controls.\n\n'
        'Apply your changes and try a familiar command to check what you hear. Set up a voice there when you want spoken responses.',
        ('sounds', 'spoken replies', 'voice feedback', 'earcons', 'voice output', 'text to speech')),
    'updates': ('Installation and updates',
        'Use Settings > Help > Updates to check your installed version against available updates. Checking for an update needs an Internet connection.\n\n'
        'Review and follow the updater prompts when you choose to install one. The local manual, Quick Reference and explanations are available offline.',
        ('installer', 'update checker', 'app version', 'install updates', 'automatic update checks')),
    'support': ('Troubleshooting and support',
        'Open Settings > Help > Get help to see troubleshooting and contact choices. Start with the microphone setup guide if Samsara cannot hear you.\n\n'
        'If you choose Report a problem, review its preview before sharing. Help also has local diagnostics and a private backup and restore menu.',
        ('diagnostics', 'report a problem', 'bug report', 'back up settings', 'troubleshoot', 'community', 'discord')),
    'plugins': ('Custom commands and plugins',
        'Open Commands to review available command packs and your commands. Use a distinctive phrase so it does not overlap a command you already use.\n\n'
        'Check your command in Command Reference. Try it in a safe test context before relying on it in everyday work.',
        ('plugins', 'personal plugins', 'custom commands', 'make a command', 'new voice command')),
    'game-mode': ('Game mode',
        'Game mode can keep speech processing on the CPU while a game uses the GPU.\n\n'
        'Search for Game mode in Settings to review the controls for your setup. Try a short dictation or command with your game open before depending on it.',
        ('game mode', 'gpu gaming', 'dictation while gaming', 'gaming')),
    'windows': ('Windows and app controls',
        'Use Command Reference to look up the wording for switching windows, starting apps, arranging windows and controlling browser tabs.\n\n'
        'Try “show numbers” to find available controls. Commands for a specific app depend on which app is active and which packs are enabled.',
        ('window layouts', 'window cube', 'browser tabs', 'launch apps', 'switch windows')),
    'integrations': ('Integrations and connected apps',
        'Open Integrations to see connections and setup options for agent apps. Use Connect an AI app to review the setup for a particular app.\n\n'
        'Check which app is connected before sending it anything. If you use Cockpit, check its connection before trying commands that use it.',
        ('connect an ai app', 'agent integrations', 'connected apps', 'cockpit', 'hermes', 'codex', 'claude')),
    'memos': ('Memos',
        'Open Memos to find saved recordings or notes. Command Reference shows the available voice commands for recording and playback.\n\n'
        'Review the memo before sharing or copying it. Commands that send a memo to a connected app depend on that connection.',
        ('voice notes', 'voice memo', 'quick memo', 'video memo', 'play a memo')),
    'stats': ('Stats',
        'Open Stats to review the words and commands counted by Samsara. Use the time period shown with each total when reading it.\n\n'
        'Open History if you need to find the actual text of a previous dictation.',
        ('statistics', 'words today', 'word count', 'command stats')),
    'music': ('Music',
        'Open Music to review music settings. Search Command Reference for your player and the action you want, such as pause or next track.\n\n'
        'Check that the pack for your player is enabled and try the exact wording shown for it.',
        ('music controls', 'music settings', 'pause music', 'media playback', 'music player')),
    'alarms': ('Alarms, timers and reminders',
        'Open Alarms or Reminders to review what is scheduled. Use Command Reference to look up how to set a timer or reminder by voice.\n\n'
        'Check the displayed time and label after creating one, especially when several alarms or reminders are due.',
        ('alarm', 'timer', 'reminders', 'set a timer', 'set an alarm', 'make a reminder')),
    'home': ('Home and the tray',
        'Open Samsara Home to check whether listening is active. Use the listening control to pause or resume it when you need to.\n\n'
        'Use the Samsara icon in the Windows notification area to get back to the app. In Settings > General, review the startup controls if you want Samsara to open when you sign in.',
        ('tray', 'startup', 'home screen', 'start samsara with windows', 'pause listening')),
}


def chapter_text(chapter_id, config):
    """Render a shipped chapter with the active profile's read-only guidance facts."""
    body = CHAPTERS[chapter_id][1]
    if '{' not in body:
        return body
    facts = facts_from_config(config)
    key = facts.dictation_hotkey
    dictation = {
        'hold_to_dictate': f'Hold {key} and speak, then release it to send the words.',
        'press_to_start_press_to_stop': f'Press {key}, speak, then press it again to stop.',
        'continuous': f'Use {key} to switch continuous dictation on or off.',
    }[facts.dictation_behavior]
    settings = config.get('hands_free') if isinstance(config, dict) else None
    send_mode = settings.get('send_mode') if isinstance(settings, dict) else None
    send = ('Your current setting sends words as you speak.'
            if send_mode == 'as_i_speak'
            else f'Say “{facts.session_end.commit_word}” to send a held draft.')
    wake = explanation('wake-word', config).body.split(' To set it up,', 1)[0]
    return body.format(dictation_example=dictation, send_example=send, wake_example=wake)


def page_explanation(name):
    return HelpTerm('page', name + ' help', PAGE_HELP.get(name,
        'Review the controls on this page. Open Settings > Help for offline explanations, Quick Reference and recovery tools.'), None)


def guide_url(term_id):
    """Only packaged destinations, never caller text or config in a URL."""
    term = TERMS.get(term_id)
    if term is None or term.guide not in _GUIDES or term.guide is None:
        return None
    if DOCUMENTATION_URL != 'https://morneis.com/samsara/docs/':
        return None
    return DOCUMENTATION_URL + term.guide


def explanation(term_id, config=None, *, session_detail=None):
    term = TERMS.get(term_id)
    if term is None:
        # PLACEHOLDER COPY (932)
        return HelpTerm('', '', 'This explanation is unavailable in this version.', None)
    body = term.body
    if term_id == 'wake-word':
        facts = facts_from_config(config)
        body = body.format(phrase=facts.wake_phrase)
        if facts.wake_activation == 'hands_free_session':
            # 1331: the wake phrase starts ongoing listening in this setup.
            body = body.replace('listen for one command', 'start listening without a key')
    elif term_id == 'hands-free' and session_detail:
        # Reuse the tutorial's existing detail_from_config result (keys/words/exit).
        if ((config or {}).get('hands_free') or {}).get('send_mode') == 'as_i_speak':
            import re
            # PLACEHOLDER COPY (939): existing Settings label, current delivery.
            session_detail = re.sub(r"Say a thought, then '[^']*' to paste it\.",
                                    'Hands-free sends: As I speak.', session_detail)
        body = session_detail + ' ' + body
    return HelpTerm(term.id, term.title, body, guide_url(term_id))
