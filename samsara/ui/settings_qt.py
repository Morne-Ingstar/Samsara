"""Settings window chrome and destination registry (285)."""
from samsara.ui.settings.shared_qt import *
from samsara.ui.settings.services import SettingsServices
from samsara.ui.settings.assembly import PageAssembly
from samsara.ui.settings.calm_controls import SegmentedChoice
from samsara.ui.settings.presentation import style as presentation_style
from samsara.ui import window_activation
from samsara.ui.settings import sidebar as settings_sidebar
from samsara.ui.settings import general_page, dictation_page, audio_page, ava_page, shortcuts_page, help_page, tools_page
from samsara.ui.settings.general_qt import GeneralPage
from samsara.ui.settings.modes_qt import ModesPage
from samsara.ui.settings.commands_qt import CommandsPage
from samsara.ui.settings.sounds_qt import SoundsPage
from samsara.ui.settings.tts_qt import TTSPage
from samsara.ui.settings.ava_cloud_qt import AvaCloudPage
from samsara.ui.settings.alarms_qt import AlarmsPage
from samsara.ui.settings.health_qt import HealthPage
from samsara.ui.settings.advanced_qt import AdvancedPage
from samsara.ui.settings.help_qt import HelpPage
from samsara.ui.settings.music_qt import MusicPage
from PySide6.QtCore import QSize
from PySide6.QtWidgets import QListWidgetItem
from pathlib import Path
from shiboken6 import isValid
from samsara.ui.settings.lazy_access import LookupMap, LookupRows, assembling
from samsara.ui.interface_scale_qt import change_interface_zoom
from samsara.ui_scale import normalize_ui_scale

PAGE_MODULES = (general_page, dictation_page, audio_page, ava_page, shortcuts_page, help_page)
_TAB_NAMES = [module.TITLE for module in PAGE_MODULES]
_SIDEBAR_GROUPS = [("Settings", _TAB_NAMES)]
_ALIASES = {"Modes": "Dictation", "Sounds": "Audio", "TTS": "Audio", "Ava / Cloud": "Ava", "Advanced": "Dictation", "Help & Support": "Help", "Commands": "Command library"}


class _SettingsSidebarDelegate(settings_sidebar.SidebarDelegate):
    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(round(size.height() * theme.interface_scale_factor()))
        return size

    @staticmethod
    def icon_rect(pill_rect):
        rect = settings_sidebar.SidebarDelegate.icon_rect(pill_rect)
        size = round(rect.width() * theme.interface_scale_factor())
        center = rect.center()
        rect.setSize(QSize(size, size))
        rect.moveCenter(center)
        return rect


class SettingsQt:
    def __init__(self, app):
        self.app = app
        self._window = None

    def show(self):
        qt_runtime.post(self._show_preferences)

    def show_page(self, page):
        """Open one registered preference page from any thread (819)."""
        page = _ALIASES.get(page, page)
        if page not in _TAB_NAMES:
            raise ValueError(page)
        qt_runtime.post(lambda: self._show_preferences(page))

    def show_setting(self, key):
        """Open and reveal a named setup section using lazy navigation (819)."""
        def show():
            self._show_tool('Integrations' if key in ('agents', 'agent_token') else 'Command library')
            self._window.focus_setting(key)
        qt_runtime.post(show)

    def _show_preferences(self, page="General"):
        if self._window is None:
            self._window = _SettingsWindow(self.app)
        self._window.show_tab(page)

    def show_tool(self, name):
        name = _ALIASES.get(name, name)
        if name not in tools_page.TOOLS:
            raise ValueError(name)
        qt_runtime.post(lambda: self._show_tool(name))

    def _show_tool(self, name):
        if self._window is None:
            self._window = _SettingsWindow(self.app)
        self._window.open_tool(name)


class _SettingsWindow(
    PageAssembly, SettingsServices, GeneralPage, ModesPage, CommandsPage,
    SoundsPage, TTSPage, AvaCloudPage, AlarmsPage, HealthPage, AdvancedPage,
    HelpPage, MusicPage, QMainWindow,
):
    _test_result = Signal(str, str)
    _visit_test_result = Signal(object, str, str)
    _background_result = Signal(object)

    def __init__(self, app, tool=None):
        super().__init__()
        self.app = app
        self.setProperty('settingsInterfaceZoom', True)
        self._visit_generation = 0
        self._visit_shown = False
        self._config_at_open = copy.deepcopy(self.app.config)
        self._test_result.connect(self._on_test_result)
        self._visit_test_result.connect(self._deliver_visit_test_result)
        self._background_result.connect(lambda callback: callback(), Qt.ConnectionType.QueuedConnection)
        self._build_contents(tool)

    def _build_contents(self, tool=None):
        # Ava assembly wraps this method per tree; never nest old wrappers.
        self._building_contents = True
        self._assembly_depth = 0
        self._controls_at_open = copy.deepcopy(self.app.config)
        self._tool_config_baselines = {}
        self._draft_baselines = {}
        self.__dict__.pop('_refresh_conditions', None)
        self.__dict__.pop('_component_rows', None)
        self._tool_name = tool
        self._ava_consent_staged = None
        self._widgets = LookupMap(self, self._lookup_control)
        self._save_fns = []
        self._source_rows = []
        self._source_pages = {}
        self._destination_rows = LookupRows(self, self._ensure_preferences)
        self._rows_by_widget = LookupMap(self, self._lookup_control)
        self._placed_controls = set()
        self._pages = LookupMap(self, self._lookup_page)
        self._cloud_reachable = None
        self._advanced_stack_index = None
        self._source_store = QWidget(self)
        self._source_store.hide()
        self.setWindowTitle("Samsara — " + (tool or "Settings"))
        available = self.screen().availableGeometry()
        # Keep the usual minimum when the frame fits on-screen, even if
        # that leaves less than the preferred 40 DIP of horizontal space.
        width = max(1, min(available.width() - 16, max(780, available.width() - 40)))
        height = max(1, available.height() - 40)
        self.setMinimumSize(min(780, width), min(480, height))
        self.resize(min(1160, width), min(920, height))
        self.setStyleSheet(presentation_style())
        self._source_saves = LookupMap(self, self._lookup_source_saves, self._ensure_all_source_saves)
        self._condition_connections = set()
        self._tool_pages = LookupMap(self, self._lookup_tool)
        self._stack = QStackedWidget()
        # Stable navigation indices without constructing unvisited destinations.
        for module in PAGE_MODULES:
            self._stack.addWidget(QWidget())
        self._stack.currentChanged.connect(self._on_stack_changed)
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        self.setCentralWidget(central)
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Search settings…")
        self._search_edit.setAccessibleName("Search settings")
        self._search_edit.setMinimumHeight(44)
        body = QHBoxLayout()
        self._sidebar = QListWidget()
        self._sidebar.setAccessibleName("Settings pages")
        self._sidebar_row_to_stack_index = {}
        for index, name in enumerate(_TAB_NAMES):
            self._sidebar.addItem(name)
            self._sidebar_row_to_stack_index[index] = index
        heading = QListWidgetItem('Tools')
        heading.setData(Qt.ItemDataRole.UserRole, 'heading')
        heading.setFlags(Qt.ItemFlag.NoItemFlags)
        self._sidebar.addItem(heading)
        self._tool_sidebar_rows = {}
        for name in tools_page.TOOLS:
            self._tool_sidebar_rows[name] = self._sidebar.count()
            self._sidebar.addItem(tools_page.LABELS[name])
        # Heading, search and page list share one surface (360); a tool window has no search.
        sidebar_panel = settings_sidebar.build_panel(_SIDEBAR_GROUPS[0][0], None if tool else self._search_edit, self._sidebar)
        previous_delegate = self._sidebar.itemDelegate()
        self._sidebar.setItemDelegate(_SettingsSidebarDelegate(self._sidebar))
        previous_delegate.deleteLater()
        self._sidebar_panel = sidebar_panel
        # Tools and preferences share the shell and retain their controls.
        # Apply still collects only the currently selected destination.
        page_column = QVBoxLayout()
        page_column.setSpacing(0)
        page_column.addWidget(self._stack, 1)
        body.addWidget(sidebar_panel)
        body.addLayout(page_column, 1)
        root.addLayout(body, 1)
        self._sidebar.currentRowChanged.connect(self._on_sidebar_row_changed)
        self._sidebar.setCurrentRow(0)
        footer_strip = QFrame()
        footer_strip.setObjectName('footer')
        footer = QHBoxLayout(footer_strip)
        footer.addStretch()
        # PLACEHOLDER COPY (1352)
        apply = QPushButton("Apply")
        apply.setObjectName("apply")
        self._apply_button = apply
        apply.clicked.connect(self._apply)
        footer.addWidget(apply)
        close = QPushButton("Close")
        self._close_button = close
        close.clicked.connect(self.close)
        footer.addWidget(close)
        for button in (apply, close):
            button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        QWidget.setTabOrder(apply, close)
        page_column.addWidget(footer_strip)
        # Keep the footer controls clear of the window edges (360).
        footer.setContentsMargins(theme.SPACE_2, theme.SPACE_1, theme.SPACE_2, theme.SPACE_2)
        footer.setSpacing(theme.SPACE_1)
        self._search_debounce = QTimer(self)
        self._search_debounce.setSingleShot(True)
        self._search_debounce.setInterval(150)
        self._search_debounce.timeout.connect(self._apply_search_filter)
        self._search_edit.textChanged.connect(lambda _: self._search_debounce.start())
        self._build_search_registry()
        self._apply_metric_minimum_widths()
        self._building_contents = False
        self._apply_visible_design_scale()
        self._sync_interface_scale()
        self._save_fns = [self._collect_destination_updates]
        if tool:
            self._select_tool(tool)

    def _select_interface_size(self, size):
        if not change_interface_zoom(self.app, size=size):
            self._sync_interface_scale()
            self._show_settings_save_error()

    def _sync_interface_scale(self):
        value = normalize_ui_scale(self.app.config.get('ui_scale', 1.0))
        self._scale_contents(self.centralWidget())
        combo = dict.get(self._widgets, 'ui_scale_combo')
        if combo is not None:
            combo.setCurrentText(ui_scale_label(value))
        factor = theme.interface_scale_factor()
        self._sidebar_panel.setFixedWidth(round(settings_sidebar.SIDEBAR_WIDTH * factor))
        self._sidebar.doItemsLayout()

    def _scale_contents(self, root):
        theme.restyle_interface_tree(root)
        factor = theme.interface_scale_factor()
        for widget in (root, *root.findChildren(QWidget)):
            # QSS owns painted geometry. Fixed editor hit areas also need an
            # explicit size because Qt gives their min/max sizes precedence.
            if widget.property('settingsInputField') and not isinstance(widget, QPlainTextEdit):
                widget.setFixedHeight(round(theme.HIT_TARGET_MIN * factor))
            if isinstance(widget, QScrollArea) and hasattr(widget, 'column'):
                widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        general = dict.get(self._pages, 'General')
        if general is None or (root is not general and not root.isAncestorOf(general)):
            return
        for combo in general.findChildren(QComboBox):
            if combo.minimumWidth() == combo.maximumWidth() and combo.property('settingsInputField'):
                self._scale_fixed_choice(combo, factor)
        height = round(theme.HIT_TARGET_MIN * factor)
        for choice in general.findChildren(SegmentedChoice):
            for button in choice.buttons:
                button.horizontal_padding = round(theme.SPACE_3 * factor)
                button.check_slot = round(theme.SPACE_2 * factor)
                text = button.fontMetrics().horizontalAdvance(button.text())
                width = text + 2 * button.horizontal_padding + button.check_slot
                button.setFixedSize(max(height, width), height)
            choice.setFixedSize(sum(button.width() for button in choice.buttons) + 2, height + 2)

    @staticmethod
    def _scale_fixed_choice(combo, factor):
        # Preserve the row's standard width and the usual cap on long lists.
        standard = getattr(combo, '_interface_standard_width', None)
        if factor == 1.0 and standard is not None:
            combo.setFixedWidth(standard)
            return
        if factor == 1.0 and not getattr(combo, '_interface_choice_scaled', False):
            combo._interface_standard_width = combo.minimumWidth()
            return
        metrics = combo.fontMetrics()
        text_width = max((metrics.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())), default=80)
        width = min(round(320 * factor), max(round(116 * factor), text_width + round(54 * factor)))
        combo.setFixedWidth(width)
        combo._interface_choice_scaled = factor != 1.0

    def _refresh_visit(self):
        """Each hidden-to-shown visit starts from live config, not abandoned edits."""
        self._visit_generation += 1
        self._stop_visit_timers()
        tool = self._tool_name
        page = _TAB_NAMES[self._stack.currentIndex()] if not tool else None
        self._search_debounce.stop()
        if dict.__contains__(self._widgets, 'tts_engine_warn'):
            self.removeEventFilter(self._widgets['tts_engine_warn'])
        input_layout = self.__dict__.pop('_settings_input_layout', None)
        if input_layout is not None:
            self.removeEventFilter(input_layout)
            input_layout.deleteLater()
        old_central = self.takeCentralWidget()
        old_store = self._source_store
        old_central.hide()
        old_store.hide()
        old_central.setParent(None)
        old_store.setParent(None)
        old_central.deleteLater()
        old_store.deleteLater()
        self._search_debounce.deleteLater()
        self._config_at_open = copy.deepcopy(self.app.config)
        self._build_contents(tool)
        if page:
            self._sidebar.setCurrentRow(_TAB_NAMES.index(page))

    def show(self):
        # Build before Qt begins delivering show events to the old child tree.
        # Already-visible navigation retains both edits and the snapshot.
        if not self.isVisible() and self._visit_shown:
            self._refresh_visit()
        if not self.isVisible():
            self._prepare_first_paint()
        self._visit_shown = True
        super().show()

    def showNormal(self):
        # surface_requested restores minimized windows through this entry.
        if not self.isVisible() and self._visit_shown:
            self._refresh_visit()
        if not self.isVisible():
            self._prepare_first_paint()
        self._visit_shown = True
        super().showNormal()

    def _prepare_first_paint(self):
        """Polish and lay out the selected, themed page before exposing it."""
        self.ensurePolished()
        for widget in self.centralWidget().findChildren(QWidget):
            widget.ensurePolished()
        self.layout().activate()
        self.centralWidget().layout().activate()
        page = self._stack.currentWidget()
        if page.layout() is not None:
            page.layout().activate()
        if isinstance(page, QScrollArea):
            page.widget().layout().activate()

    def _visit_callback(self, callback, *widgets):
        generation = self._visit_generation

        def guarded(*args, **kwargs):
            if (isValid(self) and generation == self._visit_generation
                    and all(isValid(widget) for widget in widgets)):
                return callback(*args, **kwargs)

        return guarded

    def _deliver_visit_test_result(self, callback, message, color):
        callback(message, color)

    def _stop_visit_timers(self):
        # Physical capture posts retain the old button until delivery. Revoke
        # capture before retiring its widgets so those posts become no-ops.
        for button in self.findChildren(_HotkeyButton):
            button._capturing = False
            button._held.clear()
        timer = getattr(self, '_tts_sample_timer', None)
        if timer is not None and isValid(timer):
            timer.stop()
        self._tts_sample_timer = None

    @assembling
    def _build_search_registry(self):
        rows = [
            (row.title, row.full_help, _TAB_NAMES.index(row.page_name), row.heading, row.detail, row.value)
            for row in self._destination_rows if row.page_name in _TAB_NAMES
        ]
        # Keep the same list object when an inventory walk builds more pages.
        if not hasattr(self, '_search_rows'):
            self._search_rows = LookupRows(self, self._ensure_preferences)
        self._search_rows[:] = rows

    def _on_stack_changed(self, index):
        if 0 <= index < len(PAGE_MODULES) and not self._assembly_depth:
            page = self._ensure_destination(index)
            self._stack.setCurrentWidget(page)

    def _apply_search_filter(self):
        query = self._search_edit.text().strip().casefold()
        if query:
            # Search is an explicit request across destinations, including those
            # that have not yet been opened. Empty search never builds pages.
            for index in range(len(PAGE_MODULES)):
                self._ensure_destination(index)
        self._refresh_conditions()
        matched = set()
        name_matches = {}
        for row in self._destination_rows:
            if row.page_name not in _TAB_NAMES:
                continue
            match = not query or query in (row.title + " " + row.full_help + " " + " ".join(row.config_keys)).casefold()
            row.setVisible(match and row.property('conditionVisible') is not False)
            if query and match:
                matched.add(row.page_name)
                title = row.title.casefold()
                rank = 3 if title == query else 2 if title.startswith(query) else 1 if query in title else 0
                name_matches[row.page_name] = max(name_matches.get(row.page_name, 0), rank)
                if row.disclosure:
                    row.disclosure.reveal()
        for page in self._pages.values():
            page.advanced.refresh_filter_state(query)
        if query and any(term in query for term in ('connect an ai app', 'agent')):
            self._select_tool('Integrations')
            return
        if query and max(name_matches.values(), default=0) < 3:
            from .settings.commands_qt import matching_pack
            pack_id = matching_pack(query)
            if pack_id:
                self._select_tool('Command library')
                tools_page.land_on_packs(self, pack_id)
                return
        if query and matched:
            # A setting's name outranks an incidental mention in help, e.g.
            # "Stage timing" before "staged thought" when searching "stage".
            best_rank = max(name_matches.values())
            best_pages = {name for name, rank in name_matches.items() if rank == best_rank}
            if self._tool_name or _TAB_NAMES[self._stack.currentIndex()] not in best_pages:
                self._sidebar.setCurrentRow(next(i for i, name in enumerate(_TAB_NAMES) if name in best_pages))

    def _on_sidebar_row_changed(self, row):
        for name, tool_row in self._tool_sidebar_rows.items():
            if row == tool_row:
                self._select_tool(name)
                return
        if row in self._sidebar_row_to_stack_index:
            self._tool_name = None
            self.setWindowTitle("Samsara — Settings")
            self._ensure_destination(row)
            self._stack.setCurrentIndex(row)
            self._refresh_apply_button()
            if _TAB_NAMES[row] == 'Ava':
                self._refresh_sc_status()

    def show_tab(self, name):
        name = _ALIASES.get(name, name)
        if name in tools_page.TOOLS:
            self.open_tool(name)
            return
        # A reopened visit must refresh before selecting its destination; show()
        # then retains that prepared tree rather than rebuilding it a second time.
        self._prepare_requested_visit()
        self._sidebar.setCurrentRow(_TAB_NAMES.index(name))
        window_activation.surface_requested(self)

    def _prepare_requested_visit(self):
        if not self.isVisible() and self._visit_shown:
            self._refresh_visit()
            self._visit_shown = False

    def _select_tool(self, name):
        name = _ALIASES.get(name, name)
        if name not in tools_page.TOOLS:
            raise ValueError(name)
        self._ensure_tool(name)
        self._sidebar.blockSignals(True)
        self._sidebar.setCurrentRow(self._tool_sidebar_rows[name])
        self._sidebar.blockSignals(False)
        self._tool_name = name
        page = self._tool_pages[name]
        self._stack.setCurrentWidget(page)
        self._refresh_apply_button()
        page.verticalScrollBar().setValue(0)
        page.horizontalScrollBar().setValue(0)
        # Qt can scroll a newly shown page to its first focused editor.
        # Land at the heading after those layout/focus events as well.
        QTimer.singleShot(0, self._visit_callback(
            lambda: page.verticalScrollBar().setValue(0), page))
        self.setWindowTitle('Samsara — ' + tools_page.LABELS[name])

    def _refresh_apply_button(self):
        apply_button = getattr(self, "_apply_button", None)
        if apply_button is None:
            return
        page = self._stack.currentWidget()
        apply_button.setVisible(not bool(page and page.property("settingsNoApply")))

    def open_tool(self, name):
        self._prepare_requested_visit()
        self._select_tool(name)
        window_activation.surface_requested(self)

    def open_preferences(self, name):
        self.show_tab(name)

    def closeEvent(self, event):
        event.ignore()
        if self.isVisible() and any(
            self._draft_values(name) != baseline
            for name, baseline in self._draft_baselines.items()
        ):
            self._ask_to_discard()
            return
        self._finish_close()

    def _ask_to_discard(self):
        if getattr(self, '_discard_dialog', None) is not None:
            return
        # PLACEHOLDER COPY (1352)
        dialog = QMessageBox(QMessageBox.Icon.Warning, "Unsaved settings",
                             "Discard your unsaved changes?", parent=self)
        discard = dialog.addButton("Discard changes", QMessageBox.ButtonRole.DestructiveRole)
        keep = dialog.addButton("Keep editing", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(keep)
        dialog.setEscapeButton(keep)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._discard_dialog = dialog

        def finished(_result):
            self._discard_dialog = None
            if dialog.clickedButton() is discard:
                self._finish_close(discard=True)

        dialog.finished.connect(finished)
        dialog.open()

    def _finish_close(self, *, discard=False):
        if 'ava' in self._source_pages:
            # A preview can write before Apply even if the controls look clean
            # or Settings is hidden. The rollback keeps accepted consent.
            if discard or (self._ava_immediate_before is not None
                           and not self._ava_apply_committed):
                self._cancel_ava_route_preview()
        self._visit_generation += 1
        self._stop_visit_timers()
        self.hide()

    def _ensure_destination(self, index):
        page = super()._ensure_destination(index)
        name = _TAB_NAMES[index]
        if name not in self._draft_baselines:
            if name == 'Ava':
                # Defer the existing route-preview rollback until Close is accepted.
                self.removeEventFilter(self._ava_visit_filter)
            if name == 'Audio':
                voice = self._widgets['tts_voice_combo']
                voice._settings_choice = voice.currentData()

                def voice_changed(_index):
                    voice._settings_choice = voice.currentData()

                # Catalog refresh blocks this signal. Only a change to the
                # selection counts as a pending voice edit.
                voice.currentIndexChanged.connect(voice_changed)
            self._draft_baselines[name] = self._draft_values(name)
            if not self._building_contents:
                self._scale_contents(page)
        return page

    def _ensure_tool(self, name):
        super()._ensure_tool(name)
        if name not in self._draft_baselines:
            self._draft_baselines[name] = self._draft_values(name)
            self._scale_contents(self._tool_pages[name])

    @assembling
    def _draft_values(self, name):
        """Read the assembled editors without running their save callbacks."""
        if name == 'Music':
            return copy.deepcopy(self._music_library)
        if name == 'Command library':
            from samsara.ui.settings.commands_qt import _INTEGRATION_PACKS
            return {pack: box.isChecked() for pack, box in self._widgets['_pack_checkboxes'].items()
                    if pack not in _INTEGRATION_PACKS}
        if name == 'Integrations':
            values = {'todoist_enabled': self._widgets['todoist_enabled'].isChecked(),
                      'todoist_token': self._widgets['todoist_token'].text()}
            hermes = self._widgets.get('hermes_section')
            if hermes is not None:
                values.update(hermes=hermes.enabled.isChecked(), profile=hermes.profile.text(),
                              model=hermes.model.text(), effort=hermes.effort.currentData())
            return values

        values = {}
        for row in self._destination_rows:
            if row.page_name != name:
                continue
            for widget in row.value.findChildren(QWidget):
                if isinstance(widget, _HotkeyButton):
                    values[widget] = widget.combo
                elif isinstance(widget, QCheckBox):
                    values[widget] = widget.isChecked()
                elif isinstance(widget, QComboBox):
                    if widget is dict.get(self._widgets, 'ui_scale_combo'):
                        continue  # Interface size is saved as soon as it is chosen.
                    if widget is self._widgets.get('mic_combo'):
                        from samsara.ui.settings.general_qt import _MIC_CHOICE_ROLE
                        choice = widget.currentData(_MIC_CHOICE_ROLE) or {}
                        values[widget] = choice.get('microphone_name') or choice.get('microphone')
                    elif widget is self._widgets.get('tts_voice_combo'):
                        values[widget] = widget._settings_choice
                    else:
                        data = widget.currentData()
                        values[widget] = widget.currentText() if data is None else data
                elif isinstance(widget, (QSpinBox, QDoubleSpinBox, QSlider)):
                    values[widget] = widget.value()
                elif isinstance(widget, (QLineEdit, QPlainTextEdit)) and not widget.isReadOnly():
                    if not isinstance(widget.parentWidget(), (QAbstractSpinBox, QComboBox)):
                        values[widget] = widget.text() if isinstance(widget, QLineEdit) else widget.toPlainText()
        if name == 'Dictation':
            values['wake_profiles'] = tuple(
                (controls['id'], controls['phrase'].text(), controls['target_process'].text(),
                 controls['send_word'].text(), controls['enabled'].isChecked())
                for controls in self._widgets['wake_profile_controls']
            )
        return values

    def apply_theme(self):
        self.setStyleSheet(presentation_style())
        for widget in self.findChildren(QWidget):
            theme.retheme_widget_stylesheet(widget)
        self._apply_visible_design_scale()
        theme.restyle_interface_tree(self)
        self._sync_interface_scale()

    def _collect_destination_updates(self, _acc):
        updates = {}
        if self._tool_name:
            source, allowed = {
                'Command library': ('commands', {'command_packs'}),
                'Integrations': ('commands', {'tasks', 'hermes', 'command_packs'}),
                'Alarms': ('alarms', {'alarms'}),
                'Music': ('music', {'music_library'}),
                'Components': ('advanced', {'gesture'}),
                'Health': ('health', set()),
            }[self._tool_name]
            for save in self._source_saves.get(source, []):
                updates.update({k: v for k, v in save(updates).items() if k in allowed})
            if 'alarms' in updates:
                current = self.app.config.get('alarms', {}) or {}
                for key in ('complete_hotkey', 'dismiss_hotkey'):
                    if key in current:
                        updates['alarms'][key] = current[key]
            if 'command_packs' in updates:
                current = self.app.config.get('command_packs', {}) or {}
                if self._tool_name == 'Integrations':
                    hermes = self._widgets.get('hermes_section')
                    if hermes is not None:
                        updates['command_packs'] = dict(current)
                        updates['command_packs']['hermes'] = hermes.enabled.isChecked()
                    else:
                        updates.pop('command_packs')
                else:
                    for key in ('ai', 'hermes'):
                        if key in current:
                            updates['command_packs'][key] = current[key]
                        else:
                            updates['command_packs'].pop(key, None)
            return updates
        self._ensure_preferences()
        for source in ('general', 'modes', 'sounds', 'tts', 'ava', 'advanced', 'help'):
            for save in self._source_saves.get(source, []):
                part = save(updates)
                part.pop('gesture', None)
                updates.update(part)
        if 'wake_profile_controls' in self._widgets:
            updates['wake_profiles'] = self._edited_wake_profiles()
        if 'alarms_complete_key' not in self._widgets:
            return updates
        alarms = dict(self.app.config.get('alarms', {}) or {})
        alarms['complete_hotkey'] = self._widgets['alarms_complete_key'].combo
        alarms['dismiss_hotkey'] = self._widgets['alarms_dismiss_key'].combo
        updates['alarms'] = alarms
        return updates

    def _edited_wake_profiles(self):
        original = {
            profile.get('id'): profile
            for profile in self.app.config.get('wake_profiles', [])
            if isinstance(profile, dict)
        }
        profiles = []
        for controls in self._widgets['wake_profile_controls']:
            profile_id = controls['id']
            profile = {} if controls['new'] else copy.deepcopy(original.get(profile_id, {}))
            profile.update(
                id=profile_id,
                phrase=controls['phrase'].text().strip(),
                target_process=controls['target_process'].text().strip(),
                send_word=controls['send_word'].text().strip(),
                enabled=controls['enabled'].isChecked(),
            )
            profiles.append(profile)
        return profiles

    def _apply_and_close(self):
        # Keep the existing internal save-and-close entry for its callers.
        if self._apply():
            self._finish_close()

    def _apply(self):
        tool = self._tool_name
        previous_sound = self.app.config.get('sound_theme', 'cute')
        if not super()._apply_and_close(close=False):
            return False
        for name in (tool,) if tool else _TAB_NAMES:
            if name in self._draft_baselines:
                self._draft_baselines[name] = self._draft_values(name)
        if tool in ('Command library', 'Integrations'):
            rebuild = getattr(getattr(self.app, 'command_executor', None), 'rebuild_matcher', None)
            if callable(rebuild):
                rebuild()
        if not tool and self.app.config.get('sound_theme', 'cute') != previous_sound:
            root = Path(getattr(self.app, 'sounds_dir', None) or Path(__file__).resolve().parents[2] / 'sounds')
            self._apply_sound_theme(self.app.config['sound_theme'], root, root / 'themes')
        return True
