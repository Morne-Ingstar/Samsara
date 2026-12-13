"""
Machine-readable settings schema for Samsara.

Extracted from samsara/ui/settings_qt.py widget parameters. Importable without
instantiating the Qt UI -- no Qt imports here.

Format per entry:
    type:       'int' | 'float' | 'bool' | 'str' | 'enum' | 'list'
    min, max:   numeric bounds (int/float only)
    step:       increment step (numeric, optional)
    options:    allowed values list (enum only)
    item_type:  element type for 'list' entries ('str' or 'dict')
    default:    app default when key absent from config
    tab:        historical schema group (not the current destination page)
    settings_ui: False explicitly excludes a key from Settings/Tools coverage
    ui_less_reason: required explanation for each settings_ui=False entry
    depends_on: string condition for cross-field dependency (optional)
                e.g. "echo_cancellation.enabled" means the setting is
                only active when that key is True.

String-list entries such as ava_invocations remain config-file-editable only.
The structured wake_profiles list has a Settings editor on the Dictation page.
Most other list-valued config (wake_abort_phrase) is intentionally NOT
represented here; it lives as an inline default at its point of use instead.

Cross-field dependencies use one of two forms:
    "some.key"            -- active when some.key is truthy
    "some.key=='value'"   -- active when some.key equals 'value'
"""

import sys

FEEDBACK_LEVELS = ("silent", "brief", "full")
FEEDBACK_LEVEL_FRESH_DEFAULT = "brief"
# Silent is the owner's wording; Brief and Full are stand-ins he may rewrite. Insertion order is the UI order.
from .result_messages import AVA_INTERPRET_HELP_LONG
FEEDBACK_LEVEL_CHOICES = {
    "silent": ("Silent", "Visual feedback only."),
    "brief": ("Brief", "Speaks questions, read-backs and Ava. A short sound for the rest."),
    "full": ("Full", "Speaks everything."),
}


def apply_feedback_level(config: dict, level: str) -> None:
    """Write the speech level and its compatibility switch together."""
    if level not in FEEDBACK_LEVELS:
        raise ValueError(f"Unknown voice feedback level: {level!r}")
    tts = config.get("tts")
    if not isinstance(tts, dict):
        tts = {}
        config["tts"] = tts
    tts["feedback_level"] = level
    tts["enabled"] = level != "silent"


# Queue 103 history: mouse-triggered draft acknowledgements used to speak
# redundantly over their chip. "questions" limited speech to prompts awaiting
# an answer; "everything" was the accessibility escape hatch for users who
# cannot see the chip, and must remain available. Full preserves that choice.
# There was no "off": spelling questions have no outcome chip. Queue 372's
# Silent now captions questions explicitly, so they remain answerable.
def spoken_notices_for_level(level) -> str:
    return "everything" if level == "full" else "questions"


SETTINGS_SCHEMA = {
    "phone_memos.enabled": {
        "type": "bool", "default": True, "tab": "general", "settings_ui": False,
        "ui_less_reason": "Config-only switch for importing Sigil captures into Memos.",
    },
    "phone_memos.vault_dir": {
        "type": "str", "default": "", "tab": "general", "settings_ui": False,
        "ui_less_reason": "Defaults to voice_memo.vault_dir or Sigil's configured vault when unset.",
    },
    "phone_memos.note_relpath": {
        "type": "str", "default": "Inbox/Capture.md", "tab": "general", "settings_ui": False,
        "ui_less_reason": "Vault-relative capture note. Sigil's configured note is used when discovering its vault.",
    },
    "report_upload_contact": {
        "type": "str", "default": "", "tab": "general", "settings_ui": False,
        "ui_less_reason": "Optional contact edited and remembered in the problem-report preview.",
    },
    "smart_actions.personal_append_files": {
        "type": "list", "item_type": "str", "default": [], "tab": "ava",
        "settings_ui": False,
        "ui_less_reason": "Exact personal note targets for reviewed Smart Actions tools; directory grants alone confer no append authority.",
    },
    "messaging.slack": {
        "type": "list", "item_type": "dict", "default": [], "tab": "general", "settings_ui": False,
        "ui_less_reason": "Explicit Slack account/contact IDs and token environment-variable name; config only.",
    },
    "messaging.trusted_slack": {
        "type": "list", "item_type": "dict", "default": [], "tab": "general", "settings_ui": False,
        "ui_less_reason": "Exact account/recipient/conversation scopes approved by trust slack conversation.",
    },
    "favorites.font_size": {
        "type": "int", "min": 14, "max": 32, "default": 18, "tab": "general", "settings_ui": False,
        "ui_less_reason": "Favorites HUD A−/A+ controls and favorites font size voice command.",
    },
    "favorites.width": {
        "type": "int", "min": 480, "max": 1600, "default": 760, "tab": "general", "settings_ui": False,
        "ui_less_reason": "Resizable Favorites HUD and favorites window size voice command.",
    },
    "favorites.height": {
        "type": "int", "min": 320, "max": 1200, "default": 760, "tab": "general", "settings_ui": False,
        "ui_less_reason": "Resizable Favorites HUD and favorites window size voice command.",
    },
    "plugins.personal_dir": {
        "type": "str", "default": "", "tab": "commands", "settings_ui": False,
        "ui_less_reason": "Optional external plugin folder; configured in the config file.",
    },
    "home.show_recent_words": {
        "type": "bool", "default": True, "tab": "general",
    },
    "history.store_unverified_text": {
        "type": "bool", "default": True, "tab": "general", "settings_ui": False,
        "ui_less_reason": "Config-only switch to withhold History text when the target could not be checked.",
    },
    "ava.reply_window_seconds": {
        "type": "float", "min": 2, "max": 30, "default": 10, "tab": "general", "settings_ui": False,
        "ui_less_reason": "Reply window after question speech ends, allowing reaction, capture and decoding; config only.",
    },
    "builtin_vocabulary_enabled": {
        "type": "bool", "default": True, "tab": "general", "settings_ui": False,
        "ui_less_reason": "Immediate switch in Dictionary > Vocabulary, outside the Settings preference pages.",
    },
    "mouth_sounds.experiment_shadow": {
        "type": "bool", "default": False, "tab": "general", "settings_ui": False,
        "ui_less_reason": "Offline-calibrated mouth-sound experiment; shadow telemetry only.",
    },
    "mouth_sounds.pair_window_ms": {
        "type": "list", "default": [150, 350], "tab": "general", "settings_ui": False,
        "ui_less_reason": "Inclusive onset-gap bounds in milliseconds; validated by the shadow detector.",
    },
    "mouth_sounds.refractory_ms": {
        "type": "int", "min": 350, "max": 5000, "default": 800, "tab": "general", "settings_ui": False,
        "ui_less_reason": "Shadow pair refractory interval after the second onset.",
    },
    "mouth_sounds.onset_rms": {
        "type": "float", "min": .001, "max": .5, "default": .025, "tab": "general", "settings_ui": False,
        "ui_less_reason": "Minimum normalized RMS in a five-millisecond transient bin.",
    },
    "agent_server.command_key_only": {"type": "bool", "default": False, "tab": "commands",
                                      "optional_pack": "agents", "depends_on": "agent_server.allow_typing"},
    "agent_server.allow_typing": {"type": "bool", "default": False, "tab": "commands",
                                  "optional_pack": "agents", "depends_on": "command_packs.agents"},
    "agent_server.port": {"type": "int", "min": 1, "max": 65535, "default": 47832,
                          "tab": "commands", "optional_pack": "agents", "settings_ui": False,
                          "ui_less_reason": "Advanced loopback MCP port; the agents pack switch controls the server."},
    "hermes.profile": {"type": "str", "default": "", "tab": "commands", "optional_pack": "hermes"},
    "hermes.model": {"type": "str", "default": "", "tab": "commands", "optional_pack": "hermes"},
    "hermes.effort": {"type": "enum", "default": "", "tab": "commands", "optional_pack": "hermes",
                      "options": ["", "none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"]},
    "hermes.notice_accepted": {"type": "bool", "default": False, "tab": "commands", "settings_ui": False,
                               "ui_less_reason": "Recorded by the Hermes accept notice, never enabled implicitly."},
    "comfy.base_url": {
        "type": "str", "default": "http://127.0.0.1:8001", "tab": "general",
        "settings_ui": False, "ui_less_reason": "Local ComfyUI server address; loopback only.",
    },
    "comfy.default_workflow": {
        "type": "str", "default": "klein_simple", "tab": "general",
        "settings_ui": False, "ui_less_reason": "Name of an explicitly imported local image workflow.",
    },
    "comfy.workflows": {
        "type": "dict", "tab": "general",
        "default": {"klein_simple": {
            "path": "comfy_workflows/klein_simple.api.json",
            "prompt": ["74", "inputs", "text"], "seed": ["73", "inputs", "noise_seed"],
            "width": ["68", "inputs", "value"], "height": ["69", "inputs", "value"],
        }},
        "settings_ui": False, "ui_less_reason": "Imported API graphs and their exact input mappings; configured by the workflow import tool.",
    },
    "comfy.prompt_prefix": {
        "type": "str", "default": "", "tab": "general",
        "settings_ui": False, "ui_less_reason": "Owner-editable text prepended verbatim to image prompts; empty by default.",
    },
    "comfy.prompt_suffix": {
        "type": "str", "default": "", "tab": "general",
        "settings_ui": False, "ui_less_reason": "Owner-editable text appended verbatim to image prompts; empty by default.",
    },
    "comfy.auto_open": {
        "type": "bool", "default": True, "tab": "general",
        "settings_ui": False, "ui_less_reason": "Advanced image completion preference; open the image remains available by voice.",
    },
    "comfy.timeout_s": {
        "type": "int", "min": 1, "max": 3600, "default": 600, "tab": "general",
        "settings_ui": False, "ui_less_reason": "Local image rendering deadline in seconds.",
    },
    "queue_voice.queue_root": {
        "type": "str", "default": "",
        "tab": "general", "settings_ui": False,
        "ui_less_reason": "Owner-maintained prompt queue location; advanced config-only path.",
    },
    "queue_voice.reports_root": {
        "type": "str", "default": "",
        "tab": "general", "settings_ui": False,
        "ui_less_reason": "Owner-maintained prompt reports location; advanced config-only path.",
    },
    "queue_voice.python": {
        "type": "str", "default": "",
        "tab": "general", "settings_ui": False,
        "ui_less_reason": "Interpreter for the existing queue note script; advanced config-only path.",
    },
    "dispatch_voice.enabled": {
        "type": "bool", "default": True, "tab": "general", "settings_ui": False,
        "ui_less_reason": "Agora voice dispatch and its event feed.",
    },
    "dispatch_voice.poll_s": {
        "type": "int", "min": 1, "max": 300, "default": 5,
        "tab": "general", "settings_ui": False,
        "ui_less_reason": "Seconds between Agora dispatch feed checks.",
    },
    "agent_channel.cwd": {
        "type": "str", "default": "",
        "tab": "general", "settings_ui": False,
        "ui_less_reason": "Working directory for subscription CLI agents.",
    },
    "agent_channel.allow_writes": {
        "type": "bool", "default": False, "tab": "general", "settings_ui": False,
        "ui_less_reason": "CLI agents are read-only by default.",
    },
    "agent_channel.voice_preamble": {
        "type": "str", "default": "This message was spoken aloud and your reply will be read aloud. Answer in plain spoken sentences first; put any code, paths or lists after that.",
        "tab": "general", "settings_ui": False,
        "ui_less_reason": "Spoken-response instruction sent with each CLI question.",
    },
    "agent_channel.timeout_s": {
        "type": "int", "min": 1, "max": 3600, "default": 240,
        "tab": "general", "settings_ui": False,
        "ui_less_reason": "Maximum seconds to wait for a CLI answer.",
    },
    "agent_voice.digest": {
        "type": "enum", "default": "auto", "options": ["auto", "off"],
        "tab": "general", "settings_ui": False,
        "ui_less_reason": "Local spoken digest of agent replies; off uses the word cut.",
    },
    "agent_voice.digest_budget_s": {
        "type": "float", "min": 0.1, "max": 30.0, "default": 6.0,
        "tab": "general", "settings_ui": False,
        "ui_less_reason": "Maximum seconds to wait for a local spoken digest.",
    },
    "agent_voice.digest_model": {
        "type": "str", "default": "", "tab": "general", "settings_ui": False,
        "ui_less_reason": "Optional digest model override; empty uses Ava's Ollama model.",
    },
    "claude_voice.enabled": {
        "type": "bool", "default": True, "tab": "general",
        "settings_ui": False,
        "ui_less_reason": "Desktop Claude reply reading is enabled by default; advanced config-only override.",
    },
    "claude_voice.spoken_word_cap": {
        "type": "int", "min": 1, "max": 500, "default": 60, "tab": "general",
        "settings_ui": False,
        "ui_less_reason": "Advanced config-only limit for each spoken Claude reply chunk.",
    },
    "claude_voice.reply_timeout_s": {
        "type": "int", "min": 5, "max": 600, "default": 180, "tab": "general",
        "settings_ui": False,
        "ui_less_reason": "Advanced config-only timeout for a desktop Claude reply.",
    },
    "chatgpt_voice.enabled": {
        "type": "bool", "default": True, "tab": "general", "settings_ui": False,
        "ui_less_reason": "Advanced override for desktop ChatGPT reply reading.",
    },
    "chatgpt_voice.spoken_word_cap": {
        "type": "int", "min": 1, "max": 500, "default": 60, "tab": "general", "settings_ui": False,
        "ui_less_reason": "Maximum words in each spoken ChatGPT reply chunk.",
    },
    "chatgpt_voice.reply_timeout_s": {
        "type": "int", "min": 5, "max": 120, "default": 120, "tab": "general", "settings_ui": False,
        "ui_less_reason": "Maximum wait for a desktop ChatGPT reply.",
    },
    "chatgpt_voice.settle_s": {
        "type": "float", "min": 0.1, "max": 30.0, "default": 1.5, "tab": "general", "settings_ui": False,
        "ui_less_reason": "Seconds of unchanged ChatGPT reply text before completion.",
    },
    "commands.grammar_tier": {
        "type": "bool", "default": True, "tab": "commands",
        "settings_ui": False,
        "ui_less_reason": "Config-only switch for deterministic command phrases and chains.",
    },
    "tasks.todoist.enabled": {"type": "bool", "default": False, "tab": "commands"},
    "tasks.todoist.api_token": {"type": "str", "default": "", "tab": "commands"},
    "tasks.capture.ava_parse": {
        "type": "bool", "default": False, "tab": "commands",
        "settings_ui": False,
        "ui_less_reason": "Config-only optional Ava parsing of captured tasks; off by default.",
    },
    "wake_profiles": {
        "type": "list",
        "item_type": "dict",
        "default": [],  # 919: never seed personal application profiles.
        "tab": "dictation",
        "help": {"why": "Each profile pairs a spoken phrase with a target app, and an optional send word can finish the handoff. Use separate profiles when different apps need different wake phrases. No profiles are enabled by default. A phrase without its matching trained model uses more processing and is less reliable.", "docs": "https://morneis.com/samsara/docs/settings/#wake_profiles"},
    },
    # -------------------------------------------------------------------------
    # General tab
    # -------------------------------------------------------------------------
    "model_size": {
        "type": "enum",
        "options": ["tiny", "tiny.en", "base", "base.en", "small", "small.en",
                    "medium", "medium.en", "large-v3"],
        "default": "base",
        "tab": "general",
        "help": {"why": "Larger recognition models may improve difficult speech but use more memory and take longer to respond. Change this if accuracy or response time is a problem on your computer. The default base model favors a lighter local workload.", "docs": "https://morneis.com/samsara/docs/settings/#model_size"},
    },
    "language": {
        "type": "str",
        "default": "en",
        "tab": "general",
    },
    # Queue 129. Dark is not universally accessible: astigmatism, some
    # low-vision conditions and a bright room all read light-on-dark worse,
    # not better, so an accessibility tool with one forced theme has a gap.
    #   "dark"    the shipped palette, unchanged. DEFAULT.
    #   "light"   the same tokens with the polarity flipped.
    #   "system"  follow Windows' own app-theme setting.
    # Resolved by samsara.ui.theme.resolve_theme() and applied at startup;
    # see the Settings control, which says out loud that a change lands on
    # restart rather than leaving half the windows on the old palette.
    "ui.theme": {
        "type": "enum",
        "options": ["dark", "light", "system"],
        "default": "dark",
        "tab": "general",
    },
    "auto_paste":           {"type": "bool", "default": True,  "tab": "general", "help": {"why": "When enabled, completed dictation is sent to the active text field. Turn it off when you want to keep a draft in the session and choose when to insert it. The default assumes you want immediate insertion; turning it off does not automatically place text on the clipboard.", "docs": "https://morneis.com/samsara/docs/settings/#auto_paste"}},
    "add_trailing_space":   {"type": "bool", "default": True,  "tab": "general"},
    "auto_capitalize":      {"type": "bool", "default": True,  "tab": "general"},
    "format_numbers":       {"type": "bool", "default": True,  "tab": "general"},
    "hints_enabled":        {"type": "bool", "default": True,  "tab": "general", "help": {"why": "Hints appear while you learn actions in the app; they do not alter dictation. Turn them off once they stop being useful, or use Reset hints to see them again. They are on by default for new users.", "docs": "https://morneis.com/samsara/docs/settings/#hints_enabled"}},
    "notifications_level": {"type": "enum", "options": ["important", "all", "off"], "default": "important", "tab": "general"},
    "launch_at_login":      {"type": "bool", "default": False, "tab": "general"},
    "start_hidden":         {"type": "bool", "default": False, "tab": "general"},
    "updates.automatic_checks": {
        "type": "bool",
        "default": False,
        "tab": "general",
    },
    "formatting_tokens.enabled": {
        "settings_ui": False,
        "ui_less_reason": "Config-only escape hatch for spoken formatting-token interpretation; normal dictation keeps formatting tokens enabled.",
        "type": "bool", "default": True, "tab": "general",
    },
    # Queue 176 -- Ava captions, the first of the ROADMAP's disability-support
    # modes. Ava's speech is shown on screen so a deaf user can hold the same
    # conversation; audio stays ON unless the second key is set. Both are
    # MODES, on until switched off, not session states.
    #   ava_captions      show every Ava utterance in the caption panel
    #   ava_mute_audio    do not speak Ava's replies at all (captions still
    #                     show; command acknowledgements and earcons are a
    #                     different channel and are unaffected)
    # The panel is samsara/ui/ava_captions_qt.py; the emit point is the one
    # hook in AudioCoordinator.speak().
    "accessibility.ava_captions": {
        "type": "bool",
        "default": False,
        "tab": "general",
    },
    "accessibility.ava_mute_audio": {
        "type": "bool",
        "default": False,
        "tab": "general",
        "depends_on": "accessibility.ava_captions",
    },
    # How long a caption stays after Ava stops speaking. Configurable because
    # reading speed is exactly the thing this mode exists to accommodate; no
    # Settings control, so the two toggles stay the whole visible surface.
    "accessibility.ava_captions_linger_s": {
        "type": "float",
        "min": 1.0,
        "max": 60.0,
        "step": 0.5,
        "default": 6.0,
        "tab": "general",
        "depends_on": "accessibility.ava_captions",
        "settings_ui": False,
        "ui_less_reason": "Config-only caption timing override; the existing captions UI deliberately exposes enable and mute, not timing tuning.",
    },
    # A preset name or a dragged `custom|<screen>|<cx>|<cy>` center -- the
    # same one-string scheme as command_mode.preview_position, so a monitor
    # identity survives a resolution change without a second key.
    "accessibility.ava_captions_position": {
        "type": "str",
        "default": "bottom-center",
        "tab": "general",
        "depends_on": "accessibility.ava_captions",
        "settings_ui": False,
        "ui_less_reason": "Placement state written by dragging the caption window; not a separate Settings preference.",
    },
    "cleanup_mode": {
        "type": "enum",
        "options": ["clean", "verbatim"],
        "default": "clean",
        "tab": "general",
        "help": {"why": "This controls how much Samsara changes recognized words before delivery. Use a lighter mode when exact wording matters, or more cleanup when you prefer polished text. The default clean mode applies normal formatting, so review it if you dictate code or unusual names.", "docs": "https://morneis.com/samsara/docs/settings/#cleanup_mode"},
    },
    # 1070: experimental playback-only pre-roll suppression; opt-in testing.
    "dictation.drop_playback_preroll": {
        "settings_ui": False,
        "ui_less_reason": "Experimental render-correlated pre-roll filter for owner testing; off by default.",
        "type": "bool", "default": False, "tab": "advanced",
    },

    # Whole-capture audio presence gate; developer evaluation switch only.
    "dictation.speech_presence_gate": {
        "settings_ui": False,
        "ui_less_reason": "Developer escape hatch for audio speech-presence false-positive evaluation.",
        "type": "bool", "default": True, "tab": "advanced",
    },

    # Final text-only backstop for short Whisper sign-off hallucinations.
    # No Settings row: this stays on by default and is only an escape hatch
    # while its real-world false-positive rate is dogfooded.
    "dictation.signoff_filter": {
        "settings_ui": False,
        "ui_less_reason": "Developer escape hatch for the default-on hallucinated-signoff filter during false-positive evaluation.",
        "type": "bool", "default": True, "tab": "advanced",
    },

    # -------------------------------------------------------------------------
    # Hotkeys tab
    # -------------------------------------------------------------------------
    "task_hotkey": {"type": "str", "default": "ctrl+alt+t", "tab": "hotkeys"},
    "mode": {
        "type": "enum",
        "options": ["hold", "toggle", "continuous"],
        "default": "hold",
        "tab": "hotkeys",
    },
    "streaming_mode": {
        "type": "bool", "default": False, "tab": "hotkeys",
        "settings_ui": False,
        "ui_less_reason": "Retired dedicated capture; retained for saved-config compatibility and normalized off.",
    },
    "wake_word_enabled": {"type": "bool", "default": False, "tab": "hotkeys", "help": {"why": "Wake activation keeps the microphone ready for a trained phrase so you can start without pressing a key. Enable it when that hands-free entry is useful and your wake model is set up. It is off by default, so a button remains the normal way to start.", "docs": "https://morneis.com/samsara/docs/settings/#wake_word_enabled"}},
    "threshold_mode": {
        "type": "enum",
        "options": ["auto", "manual"],
        "default": "auto",
        "tab": "hotkeys",
        "help": {"why": "Automatic calibration adapts the speech threshold to the microphone environment. Choose manual when automatic detection cuts off quiet speech or responds to background noise. Automatic is the default; manual threshold only matters in manual mode.", "docs": "https://morneis.com/samsara/docs/settings/#threshold_mode"},
    },
    "cal_multiplier": {
        "type": "float",
        "min": 1.0,
        "max": 10.0,
        "step": 0.1,
        "default": 3.0,
        "tab": "hotkeys",
        "help": {"why": "This scales the threshold found by automatic microphone calibration. Raise it if ambient noise triggers speech detection; lower it if quiet speech is missed. It only affects automatic calibration, so adjust the calibration mode first.", "docs": "https://morneis.com/samsara/docs/settings/#cal_multiplier"},
    },
    "wake_word_config.audio.wake_command_timeout": {
        "type": "float",
        "min": 1.0,
        "max": 90.0,
        "step": 0.5,
        "default": 5.0,
        "tab": "hotkeys",
        "depends_on": "wake_word_enabled",
        "settings_ui": False,
        "ui_less_reason": "Derived from How long you can pause; expert config edits remain supported.",
    },
    "wake_word_config.quick_silence_timeout": {
        "type": "float",
        "min": 0.2,
        "max": 20.0,
        "step": 0.1,
        "default": 1.0,
        "tab": "hotkeys",
        "depends_on": "wake_word_enabled",
        "settings_ui": False,
        "ui_less_reason": "Derived from How long you can pause; expert config edits remain supported.",
    },
    "wake_word_config.opens_session": {
        # True: a wake-word hit opens the latched hands-free session (the
        # same entry the command-mode toggle tap uses) instead of the
        # one-command wake window. Needs command_mode.mode 'toggle' -- the
        # latched session only exists there; otherwise ignored (logged).
        # No settings-UI widget yet (config-file-editable); see
        # docs/WAKE_WORD_GUIDE.md "Wake phrase opens the hands-free session".
        "type": "bool",
        "default": False,
        "tab": "hotkeys",
        "depends_on": "wake_word_enabled",
        "settings_ui": False,
        "ui_less_reason": "Config-only opt-in to the alternative latched wake route, which also requires command_mode.mode=toggle.",
    },
    "wake_word_config.phrases": {
        "type": "list",
        "default": [],
        "item_type": "dict",
        "tab": "hotkeys",
        "settings_ui": False,
        "ui_less_reason": "Managed by Dictionary > Wake Words: enabled, model, threshold and samsara/ava role per phrase.",
    },
    "wake_word_config.oww_threshold": {
        "type": "float",
        "min": 0.05,
        "max": 1.0,
        "step": 0.05,
        "default": 0.20,
        "tab": "hotkeys",
        "depends_on": "wake_word_enabled",
        "help": {"why": "This is the confidence required from the wake detector. A lower value can hear quiet wake phrases but may trigger more often by mistake; a higher value can miss them. Keep the default until you have tested your own microphone and room.", "docs": "https://morneis.com/samsara/docs/settings/#wake_word_config.oww_threshold"},
    },

    # command.trigger_mode and command.button kept for Phase 2A compatibility;
    # command_mode.* are the canonical keys from the Commands tab.
    "command.trigger_mode": {
        "type": "enum",
        "options": ["hold", "toggle", "continuous"],
        "default": "hold",
        "tab": "hotkeys",
        "settings_ui": False,
        "ui_less_reason": "Phase 2A compatibility key; command_mode.mode is the current Settings control.",
    },

    # -------------------------------------------------------------------------
    # Commands tab
    # -------------------------------------------------------------------------
    "command.button": {
        "type": "enum",
        "options": ["mouse4", "mouse5", "rctrl", "lctrl", "ralt", "lalt", "rshift", "lshift"],
        "default": "rctrl",
        "tab": "commands",
        "settings_ui": False,
        "ui_less_reason": "Phase 2A compatibility key; command_mode.button is the current Settings control.",
    },
    # 415: stand-in Settings wording; owner review is in the report inbox.
    "command_mode.dictation_literal_commands_only": {
        "type": "bool", "default": True, "tab": "commands",
        "help": {"why": "While dictating, commands that need an app, number or other argument are typed as text. Use the command key or say command first to run them; turn this off to restore the old behavior.", "docs": "https://morneis.com/samsara/docs/settings/#command_mode.dictation_literal_commands_only"},
    },
    "command_mode.enabled": {"type": "bool", "default": False, "tab": "commands", "help": {"why": "A session stays open across commands and dictation so you can keep working by voice. Enable this when you want that flow, then choose its button in Shortcuts. It is off by default, and the button setting has no session to open until this is enabled.", "docs": "https://morneis.com/samsara/docs/settings/#command_mode.enabled"}},
    "command_mode.button": {
        "type": "str",  # new captures use hold_key_rules; retain legacy stored names
        "default": "rctrl",
        "tab": "commands",
    },
    "command_mode.mode": {
        "type": "enum",
        "options": ["hold", "toggle"],
        "default": "hold",
        "tab": "commands",
        "help": {"why": "Hold keeps the session button active while pressed; toggle changes state with each press. Choose the one your physical access and workflow support. New installs use toggle; existing configurations keep their choice.", "docs": "https://morneis.com/samsara/docs/settings/#command_mode.mode"},
    },
    "scroll.target_foreground": {"type": "bool", "default": True, "tab": "commands", "help": {"why": "Voice scrolling follows the app you are using. If the pointer is over another app, move it to the active app's client centre and leave it there. Never move while a mouse button is held. Turn this off to always scroll under the pointer.", "docs": "https://morneis.com/samsara/docs/settings/#scroll.target_foreground"}},
    "command_mode.suppress_button": {"type": "bool", "default": True, "tab": "commands", "help": {"why": "When Mouse 4 or 5 is a session button, browsers may also treat it as Back or Forward. This suppresses that original mouse action while the binding is in use. It is on by default to prevent unwanted navigation; turn it off if you need the mouse action more.", "docs": "https://morneis.com/samsara/docs/settings/#command_mode.suppress_button"}},
    "command_mode.enter_debounce_ms": {
        "type": "int",
        "min": 0,
        "max": 2000,
        "step": 50,
        "default": 200,
        "tab": "commands",
    },
    "command_mode.abort_phrases": {
        # Extra whole-utterance phrases that end the latched hands-free
        # session exactly like the built-in sleep phrases
        # (session_modes.SESSION_SLEEP_PHRASES: "go to sleep", "samsara
        # sleep", "sleep now"): any lane, staged draft retained. Adds to the
        # built-in list; it cannot remove from it. Config-file-editable only.
        "type": "list",
        "item_type": "str",
        "default": [],
        "tab": "commands",
        "help": {"why": "These phrases leave the current hands-free session. Add words you can say reliably without using them in ordinary dictation. An accidental match can end a session early, so keep the list short.", "docs": "https://morneis.com/samsara/docs/settings/#command_mode.abort_phrases"},
    },
    "command_mode.dictate_commit_redecode_max_s": {
        "type": "float", "default": 20.0, "min": 0.0, "max": 120.0,
        "tab": "commands", "settings_ui": False,
        "ui_less_reason": "Config-only cap for optional draft stitching; zero removes the cap.",
    },
    "command_mode.dictate_commit_word": {
        # Queue 142. The single word that pastes a staged dictation thought.
        # Configurable because the old default, "end", is a homophone of the
        # owner's most common filler: queue 54 measured both directions and
        # neither is safe while the word collides ("and" in the set commits
        # unfinished thoughts; "and" out of it types a spoken "end"). Owner
        # log 2026-09-16 11:21 has five consecutive "And." staged as prose.
        # ONE word only -- multi-word commit tokens were rejected twice by the
        # owner. An empty or multi-word value keeps the current word rather
        # than leaving a session with no way to paste.
        "type": "str",
        "default": "finish",
        "tab": "commands",
        "depends_on": "command_mode.enabled",
        "settings_ui": False,
        "ui_less_reason": "Config-only single-word session protocol override; changing the commit vocabulary needs the session token validation, not an unrestricted text field.",
    },
    "command_mode.stop_phrases": {
        # Queue 116. The emergency stop's whole-utterance phrases. REPLACES
        # session_modes.SESSION_STOP_PHRASES rather than adding to it, so a
        # word can be changed and not only appended -- if one of the defaults
        # transcribes badly on this machine the owner swaps it without a
        # release. Saying one of these advances the execution generation,
        # cancels the answer being spoken, the staged confirmation, both Ava
        # queues and the schedule; it keeps the draft, the mode and the
        # microphone. It is not an abort and not a sleep.
        # Empty or unusable falls back to the built-ins: a typo here must not
        # be a way to lose the stop.
        "type": "list",
        "item_type": "str",
        "default": ["halt", "cease"],
        "tab": "commands",
    },
    "command_mode.inactivity_timeout_s": {
        "type": "int",
        "min": 5,
        "max": 1800,
        "step": 5,
        "default": 300,
        "tab": "commands",
    },
    "command_mode.utterance_silence_s": {
        "type": "float", "min": 0.3, "max": 3.0, "step": 0.05,
        "default": 1.0, "tab": "commands",
        "help": {"why": "Wait this long after speech before completing a command. Shorter pauses respond sooner but can split commands. This does not change the dictation pause.", "docs": "https://morneis.com/samsara/docs/settings/#command_mode.utterance_silence_s"},
    },
    "command_mode.short_decode_enabled": {
        "type": "bool", "default": False, "tab": "commands",
        "settings_ui": False,
        "ui_less_reason": "Experimental command-only short decode; opt in after recorded-audio accuracy and latency checks.",
    },
    "command_mode.dictate_utterance_silence_s": {
        "type": "float",
        "min": 0.3,
        "max": 12.0,
        "step": 0.05,
        "default": 0.65,
        "tab": "commands",
        "help": {"why": "This pause tells Samsara when a spoken phrase is complete in a session. Increase it if you need room to think between words; decrease it for faster delivery. Short values can split a sentence before you finish it.", "docs": "https://morneis.com/samsara/docs/settings/#command_mode.dictate_utterance_silence_s"},
        "settings_ui": False,
        "ui_less_reason": "Derived from How long you can pause; expert config edits remain supported.",
    },
    "command_mode.miss_limit": {
        "type": "int",
        "min": 1,
        "max": 20,
        "step": 1,
        "default": 5,
        "tab": "commands",
    },
    "command_mode.personal_alias_offer_timeout_s": {
        "type": "int",
        "min": 3,
        "max": 30,
        "step": 1,
        "default": 8,
        "tab": "commands",
        "settings_ui": False,
        "ui_less_reason": "Config-only tuning for the specialist spoken alias-offer flow, separate from ordinary session inactivity.",
    },
    # Live streaming-partials overlay preview for the toggle-DICTATE lane
    # (hands-free session). Preview only -- injection stays per-utterance
    # finals on the silence boundary; see samsara/streaming.py's
    # DictatePreviewSession and dictation.py's _ensure_streaming_preview.
    "command_mode.session_streaming_preview": {
        "type": "bool",
        "default": True,
        "tab": "commands",
        "depends_on": "command_mode.enabled",
        "settings_ui": False,
        "ui_less_reason": "Config-only legacy session-preview switch.",
    },
    # Queue 75: that preview fades to this opacity after this many seconds
    # with no speech and no new text, and lets clicks through while faded.
    # 0.0 is "fully hidden" -- an explicit choice, never the default. Modes
    # tab controls; samsara/streaming.py IdleSettings reads them.
    "command_mode.preview_idle_delay_s": {
        "type": "float",
        "min": 1.0,
        "max": 60.0,
        "step": 0.5,
        "default": 5.0,
        "tab": "commands",
    },
    "command_mode.preview_idle_opacity": {
        "type": "float",
        "min": 0.0,
        "max": 0.9,
        "step": 0.05,
        "default": 0.25,
        "tab": "commands",
    },
    # Queue 136: the dictation preview's preset name, or a serialized custom
    # center written after a drag.  It is deliberately a string so the normal
    # config validator can retain a monitor identity without a second key.
    "command_mode.preview_position": {
        "type": "str",
        "default": "bottom-center",
        "tab": "commands",
        "settings_ui": False,
        "ui_less_reason": "Placement state owned by the draggable preview and its Settings reset action.",
    },
    "hands_free.exact_commands": {
        "type": "bool", "default": True, "tab": "commands",
        "settings_ui": False,
        "ui_less_reason": "Config override for exact registered phrases in hands-free Dictate; reserved controls remain available.",
    },
    "hands_free.send_mode": {
        "type": "enum", "default": "staged", "tab": "commands",
        "options": ["staged", "as_i_speak"],
    },
    # Queue 140: during a latched AVA reply, suppress the session capture
    # path (including an already-open capture) while keeping OpenWakeWord
    # available as the hands-free interruption route.
    "command_mode.ava_tts_half_duplex": {
        "type": "bool",
        "default": True,
        "tab": "commands",
        "depends_on": "command_mode.enabled",
        "settings_ui": False,
        "ui_less_reason": "Developer override for echo suppression while Ava speaks; keep the default protection for ordinary use.",
    },
    # Ava's optional closed-world COMMAND-miss interpreter. The section name
    # remains stable for existing profiles; it no longer represents a session.
    "ava_command_session.enabled": {"type": "bool", "default": False, "tab": "commands"},
    "ava_command_session.backend": {
        "type": "enum",
        "options": ["ollama", "cloud"],
        "default": "ollama",
        "tab": "commands",
    },
    "ava_command_session.model": {
        "type": "str",
        "default": "llama3.2:3b",
        "tab": "commands",
        "help": {"why": "This installed local model interprets command requests when Ava's local route is in use. Choose a model that is present on this computer and responds at an acceptable speed. Changing the name alone does not download a model.", "docs": "https://morneis.com/samsara/docs/settings/#ava_command_session.model"},
    },
    "ava_command_session.shortlist_size": {
        "type": "int",
        "min": 1,
        "max": 50,
        "step": 1,
        "default": 12,
        "tab": "commands",
        "settings_ui": False,
        "ui_less_reason": "Interpreter candidate-budget tuning; the supported user choice is whether command-miss interpretation is enabled.",
    },
    "ava_command_session.keep_warm": {"type": "bool", "default": False, "tab": "commands", "help": {"why": "Keeping the local model loaded reduces the delay before the next Ava request. Enable it when you use Ava frequently and have enough memory; leave it off to free resources between requests. It is off by default.", "docs": "https://morneis.com/samsara/docs/settings/#ava_command_session.keep_warm"}},
    "ava_command_session.interpret_misses": {"type": "bool", "default": True, "tab": "commands", "help": {"why": AVA_INTERPRET_HELP_LONG, "docs": "https://morneis.com/samsara/docs/settings/#ava_command_session.interpret_misses"}},

    "click.type": {
        "type": "enum",
        "options": ["click", "double_click"],
        "default": "click",
        "tab": "commands",
        "settings_ui": False,
        "ui_less_reason": "Compatibility command metadata; actual click actions belong to command records, not global preferences.",
    },
    "click.button": {
        "type": "enum",
        "options": ["left", "right", "middle"],
        "default": "left",
        "tab": "commands",
        "settings_ui": False,
        "ui_less_reason": "Compatibility command metadata; actual mouse buttons belong to command records, not global preferences.",
    },

    # -------------------------------------------------------------------------
    # Sounds tab
    # -------------------------------------------------------------------------
    "audio_feedback": {"type": "bool", "default": True, "tab": "sounds"},
    "sound_volume": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "default": 0.5,
        "tab": "sounds",
    },
    "sound_theme": {
        "type": "enum",
        "options": ["cute", "warm", "zen", "classic", "chirpy"],
        "default": "cute",
        "tab": "sounds",
    },
    # Queue 372: session notices derive from tts.feedback_level.

    # -------------------------------------------------------------------------
    # TTS tab
    # -------------------------------------------------------------------------
    "tts.enabled":  {"type": "bool", "default": True, "tab": "tts"},
    "tts.feedback_level": {
        "type": "enum", "options": list(FEEDBACK_LEVELS),
        "default": FEEDBACK_LEVEL_FRESH_DEFAULT, "tab": "tts",
    },
    "tts.self_hear_grace_ms": {
        "type": "int", "min": 0, "max": 2000, "step": 50, "default": 400,
        "tab": "tts", "settings_ui": False,
        "ui_less_reason": "Capture interlock grace after Ava speech ends.",
    },
    "tts.engine": {
        "type": "enum",
        "options": ["winrt", "edge"],
        "default": "winrt",
        "tab": "tts",
        "help": {"why": "A local Windows voice works without a network voice service. A network engine may offer different voices but depends on connectivity and its provider. Choose based on the privacy and reliability you need; changing the engine can also change which voice IDs work.", "docs": "https://morneis.com/samsara/docs/settings/#tts.engine"},
    },
    "tts.voice_id": {"type": "str", "default": "en-US-AvaNeural", "tab": "tts"},
    "tts.speed": {
        "type": "float",
        "min": 0.5,
        "max": 2.0,
        "step": 0.1,
        "default": 1.0,
        "tab": "tts",
    },
    # tts.rate: Phase 2A name; same widget bounds as tts.speed but wider range
    # per the original schema entry. Kept for backward compatibility.
    "tts.rate": {
        "type": "float",
        "min": 0.2,
        "max": 5.0,
        "default": 1.0,
        "tab": "tts",
        "settings_ui": False,
        "ui_less_reason": "Phase 2A compatibility name; tts.speed is the current speech-speed preference.",
    },
    "tts.volume": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "default": 0.8,
        "tab": "tts",
    },
    "audio_coordinator.duck_factor": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "default": 0.7,
        "tab": "tts",
    },

    # -------------------------------------------------------------------------
    # Alarms tab
    # -------------------------------------------------------------------------
    "alarms.enabled": {"type": "bool", "default": False, "tab": "alarms"},
    "alarms.nag_interval_seconds": {
        "type": "int",
        "min": 15,
        "max": 300,
        "step": 15,
        "default": 60,
        "tab": "alarms",
    },

    # -------------------------------------------------------------------------
    # Advanced tab
    # -------------------------------------------------------------------------
    # Queue 124 (documentation defect found by 118): this said `cpu` while the
    # app's own defaults ship `device: "auto"` (dictation.py:3512), which
    # resolves to CUDA when ctranslate2 reports it (:5587). The app's default
    # wins at runtime, so the schema was describing a first run that never
    # happens. Corrected to state what actually ships. The resolution logic is
    # UNCHANGED -- this is documentation, not behaviour. compute_type is also
    # derived there ("float16" if cuda else "int8", :5601) and is NOT read
    # from this schema for the main model load; see the queue 124 report.
    "game_mode.enabled": {"type": "bool", "default": True, "tab": "advanced"},
    "game_mode.cpu_model": {"type": "enum", "options": ["tiny.en", "base.en", "small.en", "tiny", "base", "small"], "default": "base.en", "tab": "advanced"},
    "game_mode.detect": {"type": "enum", "options": ["auto", "manual"], "default": "auto", "tab": "advanced"},
    "device": {
        "type": "enum",
        "options": ["auto", "cpu", "cuda"],
        "default": "auto",
        "tab": "advanced",
        "help": {"why": "Automatic selection chooses available recognition hardware at load time. Pick a specific device only when diagnosing performance or compatibility. A device choice that is unavailable on this computer may fail or be replaced when settings apply.", "docs": "https://morneis.com/samsara/docs/settings/#device"},
    },
    "compute_type": {
        "type": "enum",
        "options": ["float16", "int8", "float32"],
        "default": "float16",
        "tab": "advanced",
        "settings_ui": False,
        "ui_less_reason": "Config-only diagnostic precision. The recognizer chooses the actual precision.",
    },
    # Queue 124: `balanced` was the shipped default and it silently LOST
    # long-form speech -- on five minutes of continuous speech it returned
    # 94% of the words on `base` and 66% on `small`, with no warning. The
    # cause is `without_timestamps=True` (measured per-parameter; see the
    # queue 124 report), which is now fixed in every profile -- but `accurate`
    # is also the most accurate on BOTH corpora measured, so it is the
    # default. Cost on `base`, 120 short clips: WER 3.61% -> 3.91% and decode
    # p50 66 ms -> 100 ms, about 5% of the end-to-end p50 queue 118 measured.
    "performance_mode": {
        "type": "enum",
        "options": ["fast", "balanced", "accurate"],
        "default": "accurate",
        "tab": "advanced",
        "help": {"why": "The faster preset reduces work at a possible accuracy cost; the accurate preset spends more time on recognition. Change it when response time or transcription quality is the limiting factor. The default favors accuracy.", "docs": "https://morneis.com/samsara/docs/settings/#performance_mode"},
    },
    "silence_threshold": {
        "type": "float",
        "min": 0.5,
        "max": 40.0,
        "step": 0.5,
        "default": 2.0,
        "tab": "advanced",
        "settings_ui": False,
        "ui_less_reason": "Derived from How long you can pause; expert config edits remain supported.",
    },
    "min_speech_duration": {
        "type": "float",
        "min": 0.1,
        "max": 2.0,
        "step": 0.1,
        "default": 0.3,
        "tab": "advanced",
        "settings_ui": False,
        "ui_less_reason": "Derived from How long you can pause; expert config edits remain supported.",
    },
    "accessibility.speech_pause_s": {
        "type": "float", "min": 0.5, "max": 8.0, "step": 0.05,
        # No eager default: absence identifies an unmigrated legacy profile.
        "tab": "accessibility", "settings_ui": False,
        "ui_less_reason": "Shared pause slider on the Dictation page and tutorial.",
    },
    "accessibility.speech_pace": {
        "type": "enum", "options": ["standard", "relaxed", "unhurried", "custom"],
        "default": "standard", "tab": "accessibility", "settings_ui": False,
        "ui_less_reason": "Legacy pace profile; use How long you can pause in Settings or the tutorial.",
    },
    "wake_word_config.audio.speech_threshold": {
        "type": "float",
        "min": 0.005,
        "max": 0.20,
        "step": 0.005,
        "default": 0.03,
        "tab": "advanced",
        "depends_on": "threshold_mode=='manual'",
    },
    # Retired and hidden (2026-10-08); keep legacy keys and defaults so
    # saved configurations still validate. The app always creates a disabled
    # compatibility object; samsara/echo_cancel.py remains for future research.
    "echo_cancellation.enabled": {"type": "bool", "default": False, "tab": "advanced", "settings_ui": False, "ui_less_reason": "Legacy echo cancellation is retired and hidden.", "help": {"why": "This option is inactive because echo cancellation was retired.", "docs": "https://morneis.com/samsara/docs/settings/#echo_cancellation.enabled"}},
    "echo_cancellation.latency_ms": {
        "type": "float",
        "min": 0.0,
        "max": 500.0,
        "step": 5.0,
        "default": 30.0,
        "tab": "advanced",
        "depends_on": "echo_cancellation.enabled",
        "settings_ui": False,
        "ui_less_reason": "Legacy echo cancellation is retired and hidden.",
        "help": {"why": "This option is inactive because echo cancellation was retired.", "docs": "https://morneis.com/samsara/docs/settings/#echo_cancellation.latency_ms"},
    },
    # Audio ducking (2026-07-10) -- attenuates OTHER apps' audio sessions
    # while dictating instead of subtracting echo after capture (the
    # echo_cancellation entries above). Off by default -- opt-in, like
    # echo_cancellation. See samsara/audio_ducking.py.
    "ducking.enabled": {
        "settings_ui": False,
        "ui_less_reason": "Legacy fallback for configurations without ducking.recording_mode; the Audio recording-mode selector owns the current behavior.",
        "type": "bool", "default": False, "tab": "advanced",
    },
    "ducking.recording_mode": {
        "type": "enum", "options": ["duck", "pause", "off"],
        "default": "duck", "tab": "advanced",
        "help": {"why": "This decides whether other apps' audio is reduced while recording. Ducking can make speech easier to hear but also changes music or video volume. Choose the mode that works with your microphone and other audio; the default reduces playback.", "docs": "https://morneis.com/samsara/docs/settings/#ducking.recording_mode"},
    },
    "ducking.level": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "step": 0.05,
        "default": 0.2,
        "tab": "advanced",
        "depends_on": "ducking.enabled",
    },
    # Hands-free uses a separate reduction while it captures speech. Older
    # profiles may also retain a custom persistent reduction while listening.
    # They deliberately do not depend on ducking.enabled, which controls the
    # ordinary hold-to-dictate path rather than hands-free listening.
    "ducking.hands_free_enabled": {
        "type": "bool",
        "default": True,
        "tab": "advanced",
    },
    "ducking.hands_free_level": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "step": 0.05,
        "default": 0.15,
        "tab": "advanced",
        "depends_on": "ducking.hands_free_enabled",
    },
    "ducking.hands_free_idle_level": {
        "type": "float",
        "min": 0.0,
        "max": 1.0,
        "step": 0.05,
        "default": 1.0,
        "tab": "advanced",
        "settings_ui": False,
        "ui_less_reason": "Retains custom idle volume saved by earlier versions.",
        "depends_on": "ducking.hands_free_enabled",
    },
    "listening_indicator_enabled": {"type": "bool", "default": False, "tab": "advanced", "settings_ui": False,
        "ui_less_reason": "Legacy visibility retained for deriving the listening display choice."},
    "ui.listening_display": {"type": "enum", "options": ["compact", "full"], "default": "compact", "tab": "general"},
    # Idle blink/glance on the listening indicator's mark (queue 09b3). Only
    # the idle motion -- state animation (spin, pulse, heard flash) always runs.
    "ui.idle_animation": {
        "settings_ui": False,
        "ui_less_reason": "Config-only animation override for the legacy listening indicator, separate from indicator visibility.",
        "type": "bool", "default": True, "tab": "advanced",
    },
    "ui.live_surface.enabled": {"type": "bool", "default": False, "tab": "advanced", "settings_ui": False,
        "ui_less_reason": "Legacy implementation flag retained for deriving the listening display choice."},
    # Live surface contracts (220 A). These are additive only; package I
    # later wires migration and Settings controls. Placement's nested map is
    # validated by samsara.live_surface.config, not treated as a Qt widget.
    "ui.live_surface.schema_version": {
        "settings_ui": False,
        "ui_less_reason": "Internal live-surface migration version, not a user preference.",
        "type": "int", "min": 1, "max": 1, "default": 1, "tab": "advanced",
    },
    "ui.live_surface.idle_delay_s": {
        "type": "float", "min": 1.0, "max": 60.0, "step": 0.5, "default": 5.0, "tab": "advanced",
        "settings_ui": False,
        "ui_less_reason": "Experimental live-surface tuning; its public Settings surface remains the opt-in switch until the replacement UI is released.",
    },
    "ui.live_surface.show_idle_mark": {
        "settings_ui": False,
        "ui_less_reason": "Experimental live-surface tuning; its public Settings surface remains the opt-in switch until the replacement UI is released.",
        "type": "bool", "default": True, "tab": "advanced",
    },
    "ui.live_surface.partials": {
        "type": "enum", "options": ["auto", "on", "off"], "default": "auto", "tab": "advanced",
        "settings_ui": False,
        "ui_less_reason": "Experimental partial-transcription policy; not a second control for the existing streaming capture path.",
    },
    "ui.live_surface.focus_hotkey": {
        "settings_ui": False,
        "ui_less_reason": "Experimental live-surface binding; config-only until it joins the validated Settings shortcut/collision editor.",
        "type": "str", "default": "ctrl+alt+f10", "tab": "advanced",
    },
    "ui.live_surface.reset_hotkey": {
        "settings_ui": False,
        "ui_less_reason": "Experimental live-surface binding; config-only until it joins the validated Settings shortcut/collision editor.",
        "type": "str", "default": "ctrl+alt+shift+f10", "tab": "advanced",
    },
    "ui.live_surface.pause_hotkey": {
        "settings_ui": False,
        "ui_less_reason": "Experimental live-surface binding; config-only until it joins the validated Settings shortcut/collision editor.",
        "type": "str", "default": "pause", "tab": "advanced",
    },
    "ui.live_surface.placement": {
        "type": "dict", "default": {"preferred_monitor": None, "monitors": {}}, "tab": "advanced",
        "settings_ui": False,
        "ui_less_reason": "Per-monitor geometry written by the live surface itself, not a text-editable preference.",
    },
    "ui.live_surface.legacy": {
        "settings_ui": False,
        "ui_less_reason": "Internal migration backup of previous floating-window settings; never a preference editor.",
        "type": "dict", "default": {}, "tab": "advanced",
    },
    "listening_indicator_position": {
        "type": "enum",
        "options": ["top-left", "top-center", "top-right",
                    "bottom-left", "bottom-center", "bottom-right", "custom"],
        "default": "bottom-center",
        "tab": "advanced",
        "depends_on": "ui.listening_display=='compact'",
    },
    # listening_indicator_custom_position (not itemized here -- a free-form
    # dict like gesture/command_mode/smart_corrections, only meaningful when
    # listening_indicator_position == "custom"): {'screen': QScreen.name(),
    # 'cx': 0..1, 'cy': 0..1}. Written by dictation.py when
    # ListeningIndicator.placement_committed fires from a drag.
    "audio.input_sensitivity": {
        "type": "float",
        "min": 0.05,
        "max": 1.0,
        "default": 0.3,
        "tab": "advanced",
        "settings_ui": False,
        "ui_less_reason": "Compatibility schema value with no current capture consumer; microphone calibration and speech threshold are the active controls.",
    },
    "transcription.mode": {
        "type": "enum",
        "options": ["clean", "verbatim"],
        "default": "clean",
        "tab": "general",
        "settings_ui": False,
        "ui_less_reason": "Compatibility schema value; cleanup_mode is the current dictation cleanup preference.",
    },

    # Ava's edit proposals (queue 102): "make that more formal" over the text
    # just dictated. Nothing is ever applied without the spoken word "apply",
    # so `enabled` gates whether the PROPOSAL is offered at all, not whether
    # something can happen behind the user's back.
    "ava_edit.enabled": {"type": "bool", "default": False, "tab": "advanced", "help": {"why": "This allows Ava to propose edits to recently dictated text. Enable it only after reviewing the editing permission and the local model you intend to use. It is off by default, and enabling this switch alone may not grant the required consent.", "docs": "https://morneis.com/samsara/docs/settings/#ava_edit.enabled"}},
    # Choreography only -- see samsara/ava_edit/pacing.py, which is built so
    # this cannot change WHAT is applied. "cinematic" adds dwell either side
    # of the deletion so a screen recording reads; "instant" is daily use.
    "ava_edit.demo_pacing": {
        "type": "enum",
        "options": ["instant", "cinematic"],
        "default": "instant",
        "tab": "advanced",
        "settings_ui": False,  # 1074: recording-only pacing stays config-only.
        "ui_less_reason": "Demonstration animation pacing is configured in config.json.",
        "depends_on": "ava_edit.enabled",
    },
    "ava_edit.model": {
        "type": "str",
        "default": "llama3.2:3b",
        "tab": "advanced",
        "depends_on": "ava_edit.enabled",
    },
    "ava_edit.timeout_seconds": {
        "type": "float",
        "default": 12.0,
        "tab": "advanced",
        "depends_on": "ava_edit.enabled",
    },

    # Smart Corrections: optional LLM post-processing pass over dictation
    # output (homophones/misrecognitions/punctuation). Off by default.
    "smart_corrections.enabled": {"type": "bool", "default": False, "tab": "advanced", "help": {"why": "Automatic corrections run a separate local cleanup pass after eligible dictation. Turn it on if that extra processing improves your text, and review the mode switches below to choose where it applies. It is off by default and can add latency.", "docs": "https://morneis.com/samsara/docs/settings/#smart_corrections.enabled"}},
    "smart_corrections.ollama_model": {
        "type": "str",
        "default": "qwen2.5:3b",
        "tab": "advanced",
        "depends_on": "smart_corrections.enabled",
    },
    "smart_corrections.timeout_s": {
        "type": "float",
        "min": 1.0,
        "max": 30.0,
        "step": 0.5,
        "default": 6.0,
        "tab": "advanced",
        "depends_on": "smart_corrections.enabled",
        "settings_ui": False,
        "ui_less_reason": "Config-only correction-backend deadline tuning; retain the bounded runtime default for ordinary use.",
    },
    "smart_corrections.min_words": {
        "type": "int",
        "min": 1,
        "max": 20,
        "default": 3,
        "tab": "advanced",
        "depends_on": "smart_corrections.enabled",
        "settings_ui": False,
        "ui_less_reason": "Config-only correction eligibility threshold; the visible controls choose correction modes and repair behavior.",
    },
    "smart_corrections.keep_alive": {
        "type": "str",
        "default": "30m",
        "tab": "advanced",
        "depends_on": "smart_corrections.enabled",
        "settings_ui": False,
        "ui_less_reason": "Config-only Ollama duration override; it accepts backend duration syntax, not an ordinary Settings on/off value.",
    },
    "smart_corrections.modes.hotkey":    {"type": "bool", "default": True,  "tab": "advanced", "depends_on": "smart_corrections.enabled"},
    "smart_corrections.modes.wake":      {"type": "bool", "default": True,  "tab": "advanced", "depends_on": "smart_corrections.enabled"},
    "smart_corrections.modes.streaming": {"type": "bool", "default": False, "tab": "advanced", "depends_on": "smart_corrections.enabled"},
    "smart_corrections.repair_disfluencies": {
        "type": "bool",
        "default": False,
        "tab": "advanced",
        "depends_on": "smart_corrections.enabled",
    },

    # 1161: private owner-selected audio evidence; collection is opt-in.
    "kept_dictations.enabled": {"type": "bool", "default": False, "tab": "general"},
    "kept_dictations.maximum": {"type": "int", "default": 50, "min": 1, "max": 500, "tab": "general"},
    "keep_dictation_hotkey": {"type": "str", "default": "", "tab": "modes"},
    # Dictation Diagnostics: per-utterance pipeline instrumentation viewer.
    # 1124: 1052a exposes count/Open/Clear in Diagnostics; opt-in stays file-only.
    "diagnostics.keep_incident_holds": {"type": "bool", "default": False, "tab": "help", "settings_ui": False,
        "ui_less_reason": "Configuration-file opt-in; Help Diagnostics provides count, Open folder and Clear only."},
    "diagnostics.incident_holds_max": {"type": "int", "default": 5, "min": 1, "max": 5, "tab": "help", "settings_ui": False,
        "ui_less_reason": "Configuration-file limit from one to five recordings; no Settings preference row."},
    "diagnostics.write_jsonl": {"type": "bool", "default": False, "tab": "help", "help": {"why": "This writes local troubleshooting events that can include dictated text. To limit retained private content, leave it off unless you are debugging. Switch it off when your investigation is finished.", "docs": "https://morneis.com/samsara/docs/settings/#diagnostics.write_jsonl"}},
    "diagnostics.stage_timing": {"type": "bool", "default": False, "tab": "help", "help": {"why": "This measures delays in the dictation pipeline and saves timings locally without dictated text. It is off by default; leave it off unless you are debugging. Enable it while tuning dictation performance, then switch it off when finished.", "docs": "https://morneis.com/samsara/docs/settings/#diagnostics.stage_timing"}},

    # Opt-in: dump the exact assembled hotkey buffer (post-prepend,
    # pre-fade) to ~/.samsara/debug/hotkey_*.wav on every hotkey
    # transcription. 2026-07-10 hotkey word-loss investigation.
    "debug.dump_hotkey_buffers": {
        "settings_ui": False,
        "ui_less_reason": "Developer-only raw audio capture for buffer investigations; deliberately excluded from everyday Settings.",
        "type": "bool", "default": False, "tab": "advanced",
    },

    # Personal WER benchmark: opt-in local sample collection for the
    # offline accuracy harness (samsara/benchmark_store.py, tools/benchmark_eval.py).
    "benchmark.collect_samples": {"type": "bool", "default": False, "tab": "advanced", "help": {"why": "This records local audio and transcripts for performance review. Enable it for a deliberate benchmark session and turn it off afterward. It is off by default because the samples contain your speech.", "docs": "https://morneis.com/samsara/docs/settings/#benchmark.collect_samples"}},
    "benchmark.max_samples": {
        "type": "int",
        "min": 10,
        "max": 2000,
        "default": 200,
        "tab": "advanced",
        "depends_on": "benchmark.collect_samples",
        "settings_ui": False,
        "ui_less_reason": "Config-only benchmark storage cap; Help exposes collection consent while retaining the bounded default cap.",
    },

    # Correction capture: hotkey-triggered "fix my last dictation" flow
    # (samsara/correction_capture.py, samsara/ui/correction_capture_qt.py).
    "correction_capture.max_edit_ratio": {
        "type": "float",
        "min": 0.1,
        "max": 1.0,
        "step": 0.05,
        "default": 0.5,
        "tab": "advanced",
        "settings_ui": False,
        "ui_less_reason": "Config-only correction-training rejection threshold; not an ordinary text-editing preference.",
    },

    # Shadow intent gate (samsara/intent/shadow.py): stores the text of
    # dictated utterances locally, off by default, and auto-deleted after N
    # days; it records what the tier-2 gate WOULD have done for each DICTATE
    # utterance and changes nothing the app does.
    # No settings-UI widget (config-file-editable); intent.shadow_dir, the
    # folder override, is read inline at its point of use.
    "intent.shadow_enabled": {
        "settings_ui": False,
        "ui_less_reason": "Developer-only shadow execution experiment that records dictated text without changing actions; kept config-only.",
        "type": "bool", "default": False, "tab": "advanced",
    },
    "intent.shadow_retention_days": {
        "type": "int",
        "min": 1,
        "max": 90,
        "default": 14,
        "tab": "advanced",
        "settings_ui": False,
        "ui_less_reason": "Retention tuning for the config-only shadow execution experiment, not general log retention.",
    },

    # Queue 93 escape hatch: a word that, spoken first, forces the rest of the
    # utterance to be read as a command -- "<prefix> copy" runs copy even
    # though execution rule 1 (no single-word command executes) would
    # otherwise type it. Empty is OFF and is the default: no prefix word is
    # hard-coded, the owner picks one from shadow data. It never waives rule 2
    # (only an exact match executes), so it cannot promote a homophone.
    "intent.command_prefix": {"type": "str", "default": "", "tab": "advanced", "help": {"why": "A spoken prefix can separate commands from ordinary dictation. Set one if command-like words are being entered as text or accidental commands are a problem. The default empty value requires no extra word, so choose a prefix you can say reliably.", "docs": "https://morneis.com/samsara/docs/settings/#intent.command_prefix"}},

    # -------------------------------------------------------------------------
    # Ava / Cloud tab
    # -------------------------------------------------------------------------
    "cloud_llm.enabled": {
        "type": "bool",
        "default": False,
        "tab": "ava",
    },
    "cloud_llm.provider": {
        "type": "enum",
        "options": ["deepseek", "openai", "anthropic", "openrouter"],
        "default": "deepseek",
        "tab": "ava",
        "depends_on": "cloud_llm.enabled",
        "help": {"why": "This chooses which cloud service receives Ava requests when the cloud route is active. Change it only after checking that service's credential and privacy terms. The choice does nothing while Ava's route is off or local.", "docs": "https://morneis.com/samsara/docs/settings/#cloud_llm.provider"},
    },
    "cloud_llm.timeout_seconds": {
        "type": "int",
        "min": 5,
        "max": 120,
        "step": 5,
        "default": 30,
        "tab": "ava",
        "depends_on": "cloud_llm.enabled",
    },
    # Queue 59: Ava web search through DeepSeek's Anthropic-compatible
    # endpoint. Explicit opt-in (sends the question to DeepSeek's servers);
    # DeepSeek only. Config-file-only tuning read by cloud_llm.send_web_search:
    # cloud_llm.search_max_uses (default 3, clamped 1-10),
    # cloud_llm.search_max_tokens (default 1024, clamped 256-4096),
    # cloud_llm.search_model (default "deepseek-flash").
    "cloud_llm.web_search": {
        "type": "bool",
        "default": False,
        "tab": "ava",
        "depends_on": "cloud_llm.enabled",
        "help": {"why": "Supported cloud providers may fetch current web information for a request. Enable it when the answer needs recent facts, and expect the request to leave this computer. It is off by default and has no effect for a local route or unsupported provider.", "docs": "https://morneis.com/samsara/docs/settings/#cloud_llm.web_search"},
    },
    "ava_personality": {
        "type": "enum",
        "options": ["relaxed", "strict"],
        "default": "relaxed",
        "tab": "ava",
    },
    "ava.conversation_log_enabled": {
        "type": "bool", "default": False, "tab": "ava",
    },
    "ava.warm_on_boot": {
        "type": "bool",
        "default": False,
        "tab": "ava",
    },
    # Queue 373: explicit acknowledgement of Microsoft's network voice.
    "tts.network_voice_accepted": {
        "type": "bool", "default": False, "tab": "tts", "settings_ui": False,
        "ui_less_reason": "Acknowledgement recorded by the network voice notice.",
    },
    "ava.consent": {
        "type": "dict",
        "default": {"version": 0, "accepted_at": None, "cloud_version": None},
        "tab": "ava",
    },
    "ava.provider_policy": {
        "type": "enum", "options": ["off", "local", "cloud"],
        "default": "off", "tab": "ava",
        "help": {"why": "Off prevents Ava requests; on this PC uses the local route; cloud sends eligible requests to the selected provider. Choose the route that matches the data you are willing to share and the models you have configured. The default is off, and cloud access also depends on consent and a working credential.", "docs": "https://morneis.com/samsara/docs/settings/#ava.provider_policy"},
    },
    "ava.catalog_answers": {
        "type": "bool", "default": True, "tab": "ava", "settings_ui": False,
        "ui_less_reason": "Local answers to command catalog questions.",
    },
    "onboarding.version": {
        "settings_ui": False,
        "ui_less_reason": "Setup workflow version owned by onboarding migrations.",
        "type": "int", "default": 2, "min": 2, "max": 2, "tab": "general",
    },
    "onboarding.setup_status": {
        "type": "enum", "options": ["in_progress", "ready", "deferred"],
        "default": "in_progress", "tab": "general",
        "settings_ui": False,
        "ui_less_reason": "Setup progress owned by the first-run workflow; not a manually editable readiness claim.",
    },
    "onboarding.next_step": {
        "type": "enum", "options": ["microphone", "ai", "home"],
        "default": "microphone", "tab": "general",
        "settings_ui": False,
        "ui_less_reason": "Resume location owned by the first-run workflow.",
    },
    "onboarding.requested_ai": {
        "type": "enum", "options": ["off", "local", "cloud"],
        "default": "off", "tab": "general",
        "settings_ui": False,
        "ui_less_reason": "Pending provider choice owned by setup; the Ava page owns the active consent-aware provider policy.",
    },
    "onboarding.lessons": {
        "settings_ui": False,
        "ui_less_reason": "Practice progress recorded by onboarding lessons; not a free-form Settings dictionary.",
        "type": "dict", "default": {}, "tab": "general",
    },
    "ava_invocations": {
        # Exact whole-utterance phrases that switch into Ava mode -- see
        # samsara/session_modes.py's match_ava_invocation(). No settings-UI
        # widget yet (config-file-editable only this pass); the Ava/Cloud
        # tab near ava_personality above is the obvious future home if this
        # gets exposed -- likely a small comma-separated/list editor, since
        # this schema has no other 'list'-typed entry precedent to follow.
        "type": "list",
        "item_type": "str",
        "default": ["hey ava", "so ava", "oracle"],
        "tab": "ava",
        "settings_ui": False,
        "ui_less_reason": "Config-only whole-utterance invocation vocabulary; kept outside Settings until an editor can validate session phrase collisions.",
    },
    "ava_memory.mode": {
        "type": "enum",
        "options": ["clear", "last", "assistant"],
        "default": "clear",
        "tab": "ava",
        "help": {"why": "Clear starts each conversation fresh, last keeps recent turns, and assistant also uses saved facts and summaries. Choose retention based on how much context helps versus how much personal history you want stored. The default is clear; changing mode does not erase information already saved.", "docs": "https://morneis.com/samsara/docs/settings/#ava_memory.mode"},
    },
    "ava_memory.max_turns": {
        "type": "int",
        "min": 5,
        "max": 500,
        "step": 5,
        "default": 20,
        "tab": "ava",
    },
    "ava_memory.sessions_kept": {
        "type": "int", "min": 0, "max": 365, "default": 30, "tab": "ava",
        "settings_ui": False,
        "ui_less_reason": "Config-only limit for dated summaries in assistant memory.",
    },
    "ava_memory.recall_sessions": {
        "type": "int", "min": 0, "max": 30, "default": 3, "tab": "ava",
        "settings_ui": False,
        "ui_less_reason": "Config-only limit for summaries recalled in a reply.",
    },

    # Ollama / local LLM (also in Ava tab)
    "ollama.enabled":             {
        "settings_ui": False,
        "ui_less_reason": "Legacy provider flag; the Ava master and consent-aware provider policy own current activation.",
        "type": "bool", "default": True,                        "tab": "ava",
    },
    "ollama.host":                {
        "settings_ui": False,
        "ui_less_reason": "Config-only local-server endpoint override; normal setup uses the local default and provider consent checks.",
        "type": "str",  "default": "http://localhost:11434",     "tab": "ava",
    },
    "ollama.model":               {
        "settings_ui": False,
        "ui_less_reason": "Local conversational model selection is owned by the Ava setup guide; distinct from the command-miss model in Settings.",
        "type": "str",  "default": "llama3",                    "tab": "ava",
    },
    "ollama.timeout_seconds":     {
        "settings_ui": False,
        "ui_less_reason": "Config-only local conversational request deadline; separate from cloud and editing timeouts.",
        "type": "int",  "min": 5,   "max": 300,  "default": 30, "tab": "ava",
    },
    "ollama.max_response_length": {
        "settings_ui": False,
        "ui_less_reason": "Config-only conversational response-length cap; not the spoken acknowledgement character limit.",
        "type": "int",  "min": 100, "max": 4000, "default": 800,"tab": "ava",
    },
    "ollama.safety_gate_enabled": {
        "settings_ui": False,
        "ui_less_reason": "Developer compatibility override for local-model safety checks; not an ordinary user preference.",
        "type": "bool", "default": True,                        "tab": "ava",
    },
    "music_library": {
        "type": "dict",
        "default": {},
        "tab": "music",
    },
}

# Source builds watch for code edits so a mixed-version session is visible.
if not getattr(sys, "frozen", False):
    SETTINGS_SCHEMA["diagnostics.watch_code_changes"] = {
        "type": "bool", "default": True, "tab": "help",
        "settings_ui": False,
        "ui_less_reason": "Source-build-only code watcher; configurable in the file, not a packaged-app Settings control.",
    }


def retire_streaming_mode(config: dict) -> bool:
    """Normalize the retired capture flag at load and external reload."""
    if config.get("streaming_mode", False) is not False:
        config["streaming_mode"] = False
        return True
    return False


# Prompt 284: pure, idempotent removal/mapping before defaults merge.
_REMOVED_SETTING_KEYS = {
    "feedback": {"spoken_notices"},
    "tts": {"pitch", "use_for_agent_responses", "use_for_confirmations", "use_for_warnings", "use_for_status_updates", "use_for_dictation_readback", "use_for_errors"},
    "audio_coordinator": {"enabled"},
    "smart_corrections": {"backend", "allow_cloud_fallback"},
}
def migrate_removed_settings(config: dict) -> bool:
    tts = config.get("tts")
    tts = tts if isinstance(tts, dict) else {}
    level = tts.get("feedback_level")
    if level not in FEEDBACK_LEVELS:
        feedback = config.get("feedback")
        feedback = feedback if isinstance(feedback, dict) else {}
        level = ("full" if feedback.get("spoken_notices") == "everything" else "brief"
                 ) if tts.get("enabled") is True else "silent"
    changed = (tts.get("feedback_level") != level
               or tts.get("enabled") is not (level != "silent"))
    changed = retire_streaming_mode(config) or changed
    apply_feedback_level(config, level)
    # 400: one-time transition from the old migration's False. A later user
    # opt-out is preserved on every subsequent load, including Settings saves.
    session = config.setdefault("ava_command_session", {})
    if isinstance(session, dict) and not session.get("plain_requests_migrated", False):
        session["interpret_misses"] = True
        session["plain_requests_migrated"] = True
        changed = True
    for section, keys in _REMOVED_SETTING_KEYS.items():
        value = config.get(section)
        if isinstance(value, dict):
            for key in keys:
                if key in value:
                    value.pop(key); changed = True
    if "streaming_hotkey" in config:
        config.pop("streaming_hotkey"); changed = True
    edit = config.get("ava_edit")
    if isinstance(edit, dict) and "timeout_s" in edit:
        edit.setdefault("timeout_seconds", edit.pop("timeout_s")); changed = True
    return changed
