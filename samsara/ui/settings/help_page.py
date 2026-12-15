"""Help Settings destination, including opt-in local diagnostics."""

from PySide6.QtWidgets import QLabel, QPushButton, QSizePolicy
from samsara.ui.community_links import community_actions

TITLE = "Help"
SUBTITLE = "Set up, practise and recover when you need to."
# PLACEHOLDER COPY (1484f): make local actions and browser links easy to tell apart.
BASE = [
    [
        "Offline manual",
        "Search voice commands and guides offline. With Wake word on, say your wake phrase, "
        "then “I need help with dictating”.",
        "openOfflineManualButton",
        ""
    ],
    [
        "Setup / practice",
        "Open the tutorial, microphone and Ava setup, Quick Reference, or offline explanations.",
        "setupGuides",
        ""
    ],
    [
        "Support / problem",
        "Troubleshoot a problem, copy safe diagnostics, or open the live log.",
        "supportChoices",
        ""
    ],
    [
        "Documentation",
        "Open Samsara’s online guides in your browser.",
        "openDocumentationButton",
        ""
    ],
    [
        "Help and community",
        "Ask questions, report bugs, share ideas, or email me.",
        "communityActions",
        ""
    ],
    [
        "Private backup / restore",
        "Manage private configuration backups.",
        "backupChoices",
        ""
    ],
    [
        "Updates",
        "Check GitHub for updates; daily checks are optional.",
        "checkForUpdatesButton,automatic_update_checks",
        "updates.automatic_checks"
    ]
]
ADVANCED = [
    [
        "Stage timing",
        "Record how long each dictation step takes in a local file.",
        "diagnostics_stage_timing",
        "diagnostics.stage_timing"
    ],
    [
        "Diagnostic event log",
        "Save dictation results and troubleshooting details to a local file.",
        "diagnostics_write_jsonl",
        "diagnostics.write_jsonl"
    ],
    [
        "Benchmark recording",
        "Save dictation audio and transcripts locally for review.",
        "adv_bench_collect",
        "benchmark.collect_samples"
    ]
]

def build(owner):
    from .calm_layout import group_page

    owner._widgets["communityActions"] = community_actions()
    from samsara.ui.offline_manual import show_manual
    # PLACEHOLDER COPY (1487)
    manual = QPushButton("Open offline manual")
    manual.setObjectName("openOfflineManualButton")
    manual.clicked.connect(lambda: show_manual(owner.app))
    owner._widgets["openOfflineManualButton"] = manual
    page = owner.make_page(TITLE, SUBTITLE, BASE, ADVANCED)
    manual.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    # PLACEHOLDER COPY (1127): one name per way of speaking.
    words = QLabel(
        '<b>Words Samsara uses</b><br>'
        '<b>Wake word</b> listens for your wake phrase so you can start by voice.<br>'
        '<b>Hands-free</b> is an open session for dictation and commands without holding a key.<br>'
        '<b>Hold to talk</b> records while you hold Mouse 5 or your recording shortcut.'
    )
    words.setObjectName('featureWords')
    words.setWordWrap(True)
    guide_row = page.base_rows[1]
    page.base.insertWidget(page.base.indexOf(guide_row) + 1, words)
    # PLACEHOLDER COPY (1484f)
    group_page(page, {
        'openDocumentationButton': 'Online resources',
        'backupChoices': 'Backup and updates',
    })
    from samsara.ui.context_help_qt import settings_help
    settings_help(owner, page)
    heading = QLabel('Diagnostics')
    heading.setProperty('role', 'label')
    page.advanced.rows.insertWidget(0, heading)
    from samsara.hold_recording_recovery import build_incident_controls
    page.advanced.rows.insertWidget(1, build_incident_controls(owner.app))
    return page
