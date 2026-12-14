"""Audio Settings destination (285; placeholder copy)."""

TITLE = "Audio"
# PLACEHOLDER COPY (1484c): point to the single input-device picker.
SUBTITLE = "Choose your microphone in General > Microphone."
_OUTPUT = [
    [
        "Output device",
        "Choose where Samsara plays sound.",
        "output_combo",
        "output_device,output_device_name,output_device_hostapi"
    ]
]
_FEEDBACK_SOUNDS = [
    [
        "Feedback sounds",
        "Hear signals for recording and actions.",
        "sound_feedback",
        "audio_feedback"
    ],
    [
        "Sound volume",
        "Adjust feedback volume and test it.",
        "sound_volume_slider,sounds:Test",
        "sound_volume"
    ],
    [
        "Sound theme",
        "Choose the feedback sound set.",
        "sound_theme_combo,soundPreview",
        "sound_theme"
    ]
]
_OTHER_APPS_AUDIO = [
    [
        "While recording",
        "Choose how other apps' audio is handled.",
        "adv_ducking_recording_mode",
        "ducking.recording_mode"
    ]
]
_VOICE_FEEDBACK = [
    [
        "Voice feedback",
        "Choose how much Samsara says aloud.",
        "tts_feedback_level",
        "tts.feedback_level,tts.enabled"
    ]
]
_SPEECH_ENGINE = [
    [
        "Speech engine",
        "Choose local Windows speech or a network voice.",
        "tts_engine",
        "tts.engine"
    ]
]
_VOICE_PLAYBACK = [
    [
        "Voice",
        "Choose a voice and hear a sample.",
        "tts_voice_combo,tts:Test Voice",
        "tts.voice_id"
    ],
    [
        "Speech speed",
        "Adjust spoken response speed.",
        "tts_speed",
        "tts.speed"
    ],
    [
        "Speech volume",
        "Adjust speech independently of feedback sounds.",
        "tts_volume_slider",
        "tts.volume"
    ]
]
_AVA_VOICE = [
    [
        "Ava captions",
        "Show Ava's responses as text.",
        "ava_captions",
        "accessibility.ava_captions"
    ],
    [
        "Mute Ava's voice",
        "Silence Ava while keeping other speech available.",
        "ava_mute_audio",
        "accessibility.ava_mute_audio"
    ]
]
# Keep the declaration inventory used by Settings' lazy control lookup.
BASE = [
    *_OUTPUT, *_FEEDBACK_SOUNDS, *_OTHER_APPS_AUDIO, *_VOICE_FEEDBACK,
    *_SPEECH_ENGINE, *_VOICE_PLAYBACK, *_AVA_VOICE,
]
# PLACEHOLDER COPY (1127): canonical feature names.
ADVANCED = [
    [
        "Session-end sound",
        "Play a sound when a session ends.",
        "cmd_exit_earcon",
        "command_mode.exit_earcon"
    ],
    [
        "Speech during feedback",
        "Remaining speech volume while feedback sounds play.",
        "tts_duck_slider",
        "audio_coordinator.duck_factor"
    ],
    [
        "Spoken reply limit",
        # PLACEHOLDER COPY (1484c): distinguish commands from connected AI apps.
        "Limit spoken command acknowledgements. For AI app replies, see Integrations > Spoken replies.",
        "cmd_tts_char_limit",
        "command_mode.tts_char_limit"
    ],
    [
        "Ducked volume",
        "Remaining other-app volume while recording.",
        "adv_ducking_level",
        "ducking.level"
    ],
    [
        "Hands-free playback reduction",
        "Reduce other apps while capturing hands-free speech.",
        "adv_hands_free_ducking_enabled",
        "ducking.hands_free_enabled"
    ],
    [
        "Hands-free capture volume",
        "Remaining other-app volume while capturing speech.",
        "adv_hands_free_ducking_level",
        "ducking.hands_free_level"
    ],
    [
        "Echo cancellation",
        "Experimental microphone echo cancellation.",
        "adv_aec_enabled",
        "echo_cancellation.enabled"
    ],
    [
        "Echo latency",
        "Compensate for measured playback latency.",
        "adv_aec_latency",
        "echo_cancellation.latency_ms"
    ]
]

GROUPS = {
    'output_combo': 'Output',
    'sound_feedback': 'Audio Feedback',
    'tts_feedback_level': 'Text-to-Speech',
    'tts_engine': 'Voice',
    'adv_ducking_recording_mode': 'Other apps',
    'tts_duck_slider': 'Voice',
    'cmd_exit_earcon': 'Audio Feedback',
    'adv_ducking_level': 'Playback Reduction While Dictating',
}


def open_mic_setup_guide(app):
    """Open the existing microphone guide from either Settings destination."""
    getattr(app, "open_mic_setup_guide", lambda: None)()


def build(owner):
    from .calm_layout import group_page
    from PySide6.QtWidgets import QPushButton

    main = [
        *_OUTPUT, *_VOICE_FEEDBACK, *_VOICE_PLAYBACK, *_SPEECH_ENGINE,
        *_AVA_VOICE, *_FEEDBACK_SOUNDS, *_OTHER_APPS_AUDIO,
    ]
    advanced = [row for row in ADVANCED if not row[3].startswith("echo_cancellation.")]
    page = owner.make_page(TITLE, SUBTITLE, main, advanced)
    from .presentation import SettingRow
    # PLACEHOLDER COPY (1015): one guide in the shared page header.
    open_guide = lambda: open_mic_setup_guide(owner.app)
    add_guide = getattr(page, "add_guide", None)
    if add_guide is not None:
        guide_button = add_guide("Microphone setup", open_guide)
    else:
        # Headerless page hosts retain the original microphone row action.
        guide_button = QPushButton("Microphone setup")
        guide_button.clicked.connect(open_guide)
    from samsara.ui.mic_score_qt import open_mic_score
    score_button = QPushButton("Mic score...")
    score_button.setAccessibleName("Mic score")
    score_button.clicked.connect(lambda: open_mic_score(owner.app))
    from samsara.ui.mic_check_qt import open_mic_check
    check_button = QPushButton("Check mic")
    check_button.setAccessibleName("Check mic")
    check_button.clicked.connect(lambda: open_mic_check(owner.app))
    controls = [check_button, score_button] if add_guide is not None else [guide_button, check_button, score_button]
    # PLACEHOLDER COPY (1073)
    guide_row = SettingRow("Microphone", "Test the microphone Samsara listens to.", controls, parent=page.container)
    guide_row.setObjectName("microphoneSetupGuide")
    page.base.insertWidget(0, guide_row)
    owner._widgets["audio_mic_setup_guide_button"] = guide_button
    group_page(page, GROUPS)
    return page
