"""Retained History words appear immediately through the real History view."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPushButton

from samsara.ui import history_view as hv, theme


WORDS = 'Synthetic blue boats.\nBring a map.'
ORIGINAL = 'Synthetic red boats.\nBring a map.'
WARNING = 'Could not confirm where the words were typed.'


@pytest.fixture
def view(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(hv.HistoryView, '_reload', lambda self: None)
    settings = hv.QSettings
    monkeypatch.setattr(hv, 'QSettings', lambda *_args: settings(str(tmp_path / 'history.ini'), settings.Format.IniFormat))
    page = hv.HistoryView(None)
    page.resize(520, 500)
    page.show()
    yield page
    page.close()
    page.deleteLater()
    qapp.processEvents()


def render(view, **fields):
    row = dict(id=1, timestamp='2026-12-24T10:20:00', entry_type='dictation',
               display_text=WORDS, raw_text=ORIGINAL, status='failed', privacy_reason='unverified_target')
    row.update(fields)
    view._render_rows([row], append=False)
    item = view._list.item(1)
    return item, view._list.itemWidget(item)


def test_retained_words_and_copy_are_immediate(view, qapp, monkeypatch):
    copied = []
    clipboard = SimpleNamespace(setText=copied.append)
    monkeypatch.setattr(hv.QApplication, 'clipboard', lambda: clipboard)
    item, row = render(view)
    qapp.processEvents()
    assert ' '.join(row.text_label.text().split()) == ' '.join(WORDS.split())
    assert not row.copy_button.isHidden()
    row.copy_button.click()
    assert copied == [WORDS]
    assert row.copy_button.text() == 'Copied'
    badge = next(pill for pill in row.pills if pill.text() == 'Not confirmed')
    assert badge.toolTip() == WARNING
    assert badge.accessibleName() == WARNING
    assert {'Not typed', 'Corrected'} <= {pill.text() for pill in row.pills}
    assert 'Not confirmed' in item.data(Qt.ItemDataRole.AccessibleTextRole)
    assert item.data(Qt.ItemDataRole.AccessibleDescriptionRole) == WARNING
    assert 'Synthetic blue boats' in item.data(Qt.ItemDataRole.AccessibleTextRole)

    view._list.setCurrentItem(item)
    detail = view._detail
    assert detail.toPlainText() == WORDS
    assert ' '.join(ORIGINAL.split()) in detail.heard_as.text()
    assert detail.copy_original_button.isVisibleTo(detail)
    detail.copy_original_button.click()
    assert copied == [WORDS, ORIGINAL]
    assert not {'Show', 'Hide'} & {button.text() for button in view.findChildren(QPushButton)}


@pytest.mark.parametrize('reason', ['password_field', 'unverified_target', ''])
def test_withheld_words_stay_out_of_the_ui(view, reason):
    item, _row = render(view)
    view._list.setCurrentItem(item)  # Leave the detail card holding a corrected entry.
    fields = {} if reason == 'password_field' else {'display_text': '', 'raw_text': ''}
    item, row = render(view, privacy_reason=reason, **fields)
    view._list.setCurrentItem(item)
    detail = view._detail
    assert row.copy_button.isHidden() and detail.copy_button.isHidden()
    assert detail.copy_original_button.isHidden()
    assert item.data(Qt.ItemDataRole.UserRole)['text'] == ''
    labels = row.findChildren(QLabel) + detail.findChildren(QLabel)
    shown = [detail.toPlainText(), item.data(Qt.ItemDataRole.AccessibleTextRole)]
    for label in labels:
        shown.extend((label.text(), label.toolTip(), label.accessibleName(), label.accessibleDescription()))
    assert all('Synthetic' not in (text or '') for text in shown)


def test_long_words_fit_narrow_rows_after_theme_change(view, qapp):
    previous = theme.active_theme()
    try:
        item, row = render(view, display_text='Lavender' * 90, mode='hold', app_context='Notes')
        for name in ('dark', 'light'):
            theme.set_theme(name, refresh=False)
            for widget in (view, *row.findChildren(QLabel)):
                theme.retheme_widget_stylesheet(widget)
            view._relayout_rows()
            for _ in range(3):  # The scrollbar can trigger a second viewport resize.
                qapp.processEvents()
            assert row.text_label.text().endswith('\u2026')
            assert row._lines == hv._TEXT_MAX_LINES
            for line in row.text_label.text().splitlines():
                assert row.text_label.fontMetrics().horizontalAdvance(line) <= row.text_label.width()
            for widget in (*row.pills, row.text_label, row.paste_again_button):
                assert row.rect().contains(widget.geometry())
                assert widget.height() >= widget.sizeHint().height()
            for widget in (*row.pills, row.paste_again_button):
                assert widget.width() >= widget.sizeHint().width()
            assert item.sizeHint().height() == row.height()
    finally:
        theme.set_theme(previous, refresh=False)
