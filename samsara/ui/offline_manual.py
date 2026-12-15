"""Keyboard-accessible chapters and search using only the installed help index."""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtNetwork import QNetworkInformation
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QSizePolicy, QTextBrowser, QVBoxLayout,
)
from shiboken6 import isValid

from samsara.help_search import manual_entries, search
from samsara.help_terms import chapter_text
from samsara.support_feedback import DOCUMENTATION_URL
from samsara.ui import theme, window_activation
from samsara.ui.context_help_qt import open_web_guide


class OfflineManual(QDialog):
    def __init__(self, app):
        super().__init__()
        self._app = app
        # PLACEHOLDER COPY (1487): offline manual controls and empty states.
        self.setWindowTitle('Samsara offline manual')
        self.resize(780, 510)
        self.setMinimumSize(420, 300)

        self._search = QLineEdit()
        self._search.setObjectName('manualSearch')
        self._search.setAccessibleName('Search chapters')
        self._search.setPlaceholderText('Search chapters')
        self._search.setClearButtonEnabled(True)
        self._search.setMaximumWidth(300)
        self._search.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._search.textChanged.connect(self._filter)
        self._search.returnPressed.connect(self._focus_results)
        find = QShortcut(QKeySequence.StandardKey.Find, self)
        find.activated.connect(self._search.setFocus)

        self._chapters = QListWidget()
        self._chapters.setObjectName('manualChapters')
        self._chapters.setAccessibleName('Chapters')
        self._chapters.setWordWrap(True)
        self._chapters.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._chapters.currentItemChanged.connect(self._read)
        self._chapters.itemActivated.connect(self._focus_text)

        self._heading = QLabel()
        self._heading.setObjectName('manualChapterTitle')
        self._heading.setTextFormat(Qt.TextFormat.PlainText)
        self._heading.setWordWrap(True)
        self._body = QTextBrowser()
        self._body.setObjectName('manualChapterText')
        self._body.setAccessibleName('Chapter text')
        self._body.setOpenLinks(False)
        self._body.setTabChangesFocus(True)

        self._web = QPushButton('Open web documentation')
        self._web.setObjectName('manualWebDocs')
        self._web.clicked.connect(self._open_web_docs)
        self._pause_setting = QPushButton('Show pause setting')
        self._pause_setting.setObjectName('manualPauseSetting')
        self._pause_setting.clicked.connect(self._show_pause_setting)
        self._pause_setting.hide()
        self._close = QPushButton('Close')
        self._close.clicked.connect(self.reject)
        for button in (self._pause_setting, self._web, self._close):
            button.setAutoDefault(False)
            button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        layout.addWidget(self._search, alignment=Qt.AlignmentFlag.AlignLeft)
        content = QHBoxLayout()
        content.setSpacing(16)
        content.addWidget(self._chapters, 1)
        reading = QVBoxLayout()
        reading.addWidget(self._heading)
        reading.addWidget(self._body, 1)
        content.addLayout(reading, 2)
        layout.addLayout(content, 1)
        footer = QHBoxLayout()
        footer.addWidget(self._pause_setting)
        footer.addWidget(self._web)
        footer.addStretch(1)
        footer.addWidget(self._close)
        layout.addLayout(footer)
        self.setTabOrder(self._search, self._chapters)
        self.setTabOrder(self._chapters, self._body)
        self.setTabOrder(self._body, self._pause_setting)
        self.setTabOrder(self._pause_setting, self._web)
        self.setTabOrder(self._web, self._close)

        # Use Windows' existing network status. No URL is checked to show this button.
        self._network = QNetworkInformation.instance()
        if self._network is None and QNetworkInformation.loadBackendByName('networklistmanager'):
            self._network = QNetworkInformation.instance()
        if self._network is not None:
            self._network.reachabilityChanged.connect(self._update_web_docs)
        self._update_web_docs()
        self.apply_theme()

    def apply_theme(self):
        size = theme.interface_scale_factor()
        self.setStyleSheet(f"""
            QWidget {{ font-family: 'Segoe UI'; }}
            QDialog {{ background: {theme.BG0}; color: {theme.TEXT_PRIMARY}; }}
            QLabel#manualChapterTitle {{ color: {theme.TEXT_PRIMARY}; font-size: {round(theme.TYPE_TITLE * size)}px; font-weight: 600; }}
            QLineEdit, QListWidget, QTextBrowser {{
                background: {theme.BG1}; color: {theme.TEXT_PRIMARY};
                border: 1px solid {theme.BORDER}; border-radius: 5px;
                font-size: {round(theme.TYPE_BODY * size)}px; padding: 8px;
                selection-background-color: {theme.DATA_ROW_SELECTED};
                selection-color: {theme.TEXT_PRIMARY};
            }}
            QLineEdit:focus, QListWidget:focus, QTextBrowser:focus {{ border-color: {theme.ACCENT}; }}
            QListWidget::item {{ padding: 5px; }}
        """)
        for button in (self._pause_setting, self._web, self._close):
            theme.make_secondary(button)

    def show_result(self, chapter_id, query):
        with QSignalBlocker(self._search):
            self._search.setText(query)
        self._filter(query)
        for row in range(self._chapters.count()):
            if self._chapters.item(row).data(Qt.ItemDataRole.UserRole) == chapter_id:
                self._chapters.setCurrentRow(row)
                self._chapters.scrollToItem(self._chapters.currentItem())
                self._focus_text()
                return
        self._search.setFocus()
        self._search.selectAll()

    def _filter(self, query):
        query = query.strip()
        entries = ([hit.entry for hit in search(query, limit=len(manual_entries()), chapters=True)]
                   if query else manual_entries())
        self._chapters.clear()
        for entry in entries:
            item = QListWidgetItem(entry.title)
            item.setData(Qt.ItemDataRole.UserRole, entry.id)
            self._chapters.addItem(item)
        self._heading.setText('Choose a chapter' if entries else 'No chapters found')
        self._body.setAccessibleName('Chapter text')
        self._body.setPlainText('' if entries else 'Try a shorter search, or clear it to see all chapters.')
        self._pause_setting.hide()

    def _focus_results(self):
        if self._chapters.count():
            self._chapters.setCurrentRow(0)
            self._chapters.setFocus()

    def _read(self, current, _previous):
        if current is not None:
            self._heading.setText(current.text())
            chapter_id = current.data(Qt.ItemDataRole.UserRole)
            self._body.setAccessibleName(current.text())
            self._body.setPlainText(chapter_text(chapter_id, self._app.config))
            self._pause_setting.setVisible(chapter_id == 'pauses')

    def _show_pause_setting(self):
        from samsara.ui.settings_qt import SettingsQt

        settings = getattr(self._app, '_settings_qt', None)
        if settings is None:
            settings = self._app._settings_qt = SettingsQt(self._app)
        self.reject()
        settings.show_setting('speech_pace')

    def _focus_text(self):
        self._body.setFocus()

    def _update_web_docs(self, *_):
        is_online = self._network and self._network.reachability() == QNetworkInformation.Reachability.Online
        self._web.setVisible(bool(is_online))

    def _open_web_docs(self):
        if not self._web.isHidden():
            open_web_guide(DOCUMENTATION_URL)


def show_manual(app, *, chapter_id=None, query=''):
    """Open or refocus the single manual window on the UI thread."""
    manual = getattr(app, '_offline_manual', None)
    if manual is None or not isValid(manual):
        manual = app._offline_manual = OfflineManual(app)
    manual.apply_theme()
    manual.show_result(chapter_id, query)
    window_activation.surface_requested(manual)
