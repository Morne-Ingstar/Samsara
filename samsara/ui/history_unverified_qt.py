"""Delivery feedback and Paste again for retained, unverified History text."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton, QSizePolicy

from samsara.ui.history_row_text import UNVERIFIED_LABEL, UNVERIFIED_WARNING, recoverable
from samsara.ui.history_source import _elide_plain


def name_item(item, row, stamp, summary, preview):
    parts = [stamp, _elide_plain(summary, 40)]
    if recoverable(row):
        parts.insert(1, UNVERIFIED_LABEL)
        if summary != preview:
            parts.append(_elide_plain(preview, 40))
        item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, UNVERIFIED_WARNING)
    item.setData(Qt.ItemDataRole.AccessibleTextRole, ', '.join(parts))


def install_row(row_widget, body):
    if not recoverable(row_widget.row):
        return
    # These targets have no reliable delivery acknowledgement. Recovery is
    # offered even when an older writer called the shortcut send "success".
    paste = QPushButton('Paste again', row_widget)
    paste.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    paste.setToolTip('Prepare this entry, then choose a text window and say “paste that again”.')
    row_widget.paste_again_button = paste

    def prepare():
        parent = row_widget.parentWidget()
        while parent is not None:
            callback = getattr(parent, '_on_paste_again', None)
            if callable(callback):
                callback(row_widget.row)
                return
            parent = parent.parentWidget()

    paste.clicked.connect(prepare)
    body.addWidget(paste, alignment=Qt.AlignmentFlag.AlignLeft)


def prepare_paste_again(app, row):
    """Arm an explicitly selected entry; existing paste guards remain intact."""
    from samsara import paste_again
    if not paste_again.select_history(app, row):
        paste_again._note(app, 'This entry is not available to paste.')
        return
    paste_again._note(app, 'Entry ready. Choose a text window, then say “paste that again”.')
