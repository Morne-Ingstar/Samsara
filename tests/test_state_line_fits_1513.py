"""Layout regressions for the state in the Full listening display."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from samsara.live_surface.feedback import FeedbackKind, FeedbackPurpose
from samsara.live_surface.model import (
    CaptureState, DocumentState, Lane, LiveSurfaceModel, Notice, NoticeKind, VisibleForm,
)
from samsara.ui import live_surface_qt as surface, theme
from samsara.ui.interface_scale_qt import _InterfaceScale
from samsara.ui.paste_again_qt import PasteAgainControl
from samsara.ui_scale import UI_SCALE_OPTIONS


def assert_label_fits(widget, label):
    assert label.isVisible()
    assert widget.card_rect.contains(label.geometry())
    if label.text():
        assert label.width() >= label.minimumSizeHint().width()
        assert label.height() >= label.heightForWidth(label.width())
        assert label.font().pixelSize() >= theme.TYPE_FLOOR_BODY


def test_unavailable_state_fits_status_without_clear(qapp, qt_widget_scope):
    view = replace(LiveSurfaceModel().view(), form=VisibleForm.STATUS,
                   capture=CaptureState.UNAVAILABLE)
    widget = surface.LiveSurfaceWidget(view, reduced_motion=True)
    with qt_widget_scope(widget):
        widget.show()
        assert not widget._clear.isVisible()
        assert widget._state.geometry().right() == widget.card_content_rect.right()
        assert widget._state.x() - widget._lane.x() == 26
        assert widget._state.height() >= widget._state.fontMetrics().height()
        assert_label_fits(widget, widget._state)


@pytest.mark.parametrize('scale', [1.0, max(UI_SCALE_OPTIONS.values()), 1.5])
@pytest.mark.parametrize('normal_width', [False, True], ids=['narrow', 'normal'])
@pytest.mark.parametrize('form', [VisibleForm.MARK, VisibleForm.STATUS])
def test_all_states_fit_with_visible_controls(qapp, qt_widget_scope, monkeypatch, scale, normal_width, form):
    status_width = surface.LIVE_SIZE[0] if normal_width else surface.STATUS_SIZE[0]
    if normal_width:
        monkeypatch.setattr(surface, 'COMPACT_WIDTH', 230)
    monkeypatch.setattr(surface, 'STATUS_SIZE', (status_width, surface.STATUS_SIZE[1]))
    monkeypatch.setattr(surface.LiveSurfaceWidget, '_message_width_limit', lambda _: status_width)
    zoom = getattr(qapp, '_interface_scale', None) or _InterfaceScale(qapp)
    monkeypatch.setattr(qapp, '_interface_scale', zoom, raising=False)
    previous_scale = zoom.factor
    view = replace(LiveSurfaceModel().view(), form=form, lane=Lane.HOLD)
    controller = SimpleNamespace(view=lambda: view, idle_capture=CaptureState.OFF,
                                 app=SimpleNamespace(config={'ui': {'live_surface': {'enabled': True}}}))
    widget = surface.LiveSurfaceWidget(controller, reduced_motion=True)
    states = [
        ('microphone unavailable', {'capture': CaptureState.UNAVAILABLE}),
        ('Snoozed', {'snoozed': True}),
        ('', {'document': DocumentState.PARKED_DRAFT, 'text': 'Synthetic draft'}),
        ('recording', {'capture': CaptureState.RECORDING}),
        ('transcribing', {'capture': CaptureState.TRANSCRIBING}),
        ('inserted', {'document': DocumentState.DELIVERED}),
        ('staged', {'text': 'Synthetic draft'}),
        ('listening', {'capture': CaptureState.WAKE_ARMED}),
        ('listening', {'capture': CaptureState.HANDS_FREE_LISTENING}),
        ('Idle', {}),
    ]
    try:
        with qt_widget_scope(widget):
            widget.show()
            zoom.set_factor(scale)
            qapp.processEvents()
            assert_label_fits(widget, widget._state)
            assert widget._state.font().pixelSize() == round(theme.TYPE_BODY * scale)
            retry = widget._paste_again_control = PasteAgainControl(widget, controller.app)
            for clear, cleanup, choice in [(False, False, False), (True, False, True),
                                           (False, True, True), (True, True, False)]:
                controller.idle_capture = (CaptureState.HANDS_FREE_LISTENING if cleanup else CaptureState.OFF)
                notice = view.notice
                if choice:
                    notice = Notice(NoticeKind.CONFIRMATION if clear else NoticeKind.PENDING,
                                    'Choose how to insert these words', None,
                                    feedback=FeedbackKind.QUESTION, purpose=FeedbackPurpose.QUESTION)
                    retry.present()
                else:
                    retry.dismiss()
                    if clear:
                        notice = replace(notice, kind=NoticeKind.ERROR)
                for expected, attributes in states:
                    widget.refresh(replace(view, notice=notice, **attributes), animate=False)
                    qapp.processEvents()
                    assert widget._state.text() == expected
                    if form is VisibleForm.STATUS:
                        assert_label_fits(widget, widget._lane)
                    for label in (widget._lane, widget._state):
                        if not label.isVisible():
                            continue
                        assert_label_fits(widget, label)
                        for control in (widget._clear, widget._clean_up, retry, widget._band):
                            if control.isVisible():
                                assert not control.geometry().intersects(label.geometry())
                    if form is VisibleForm.STATUS and choice:
                        assert widget._band.isVisible()
                    if form is VisibleForm.MARK and expected:
                        assert widget.mask().contains(widget._state.geometry().center())
            if form is VisibleForm.MARK:
                widget.refresh(replace(view, form=VisibleForm.DRAFT_BADGE, text='One'), animate=False)
                assert widget._state.text() == '1 word waiting'
                assert_label_fits(widget, widget._state)
                widget.refresh(replace(view, form=VisibleForm.DRAFT_BADGE, text='Two words'), animate=False)
                assert widget._state.text() == '2 words waiting'
                assert_label_fits(widget, widget._state)
    finally:
        zoom.set_factor(previous_scale)


@pytest.mark.parametrize('form', [VisibleForm.MARK, VisibleForm.STATUS, VisibleForm.LIVE, VisibleForm.REVIEW])
@pytest.mark.parametrize('scale', [1.0, 1.3], ids=['100pct', '130pct'])
@pytest.mark.parametrize('edge', ['top', 'bottom', 'left', 'right'])
def test_docked_unavailable_layout(qapp, qt_widget_scope, monkeypatch, form, scale, edge):
    from itertools import combinations
    from PySide6.QtCore import QRect
    from samsara.live_surface.controller import LiveSurfaceController
    from samsara.live_surface.placement import Edge, Placement, Rect, Screen, placement_record

    screen = Screen('synthetic', Rect(0, 0, 1920, 1040), True)
    app = SimpleNamespace(config={'ui': {'live_surface': {'enabled': True, 'placement': {
        'preferred_monitor': screen.id, 'monitors': {screen.id: placement_record(Placement(Edge(edge), .5))},
    }}}})
    controller = LiveSurfaceController(app)
    controller._screens = lambda: [screen]
    controller.idle_capture = CaptureState.HANDS_FREE_LISTENING
    zoom = getattr(qapp, '_interface_scale', None) or _InterfaceScale(qapp)
    monkeypatch.setattr(qapp, '_interface_scale', zoom, raising=False)
    previous_scale = zoom.factor
    view = replace(controller.view(), form=form, capture=CaptureState.UNAVAILABLE,
                   lane=Lane.HANDS_FREE_DICTATE)
    if form in (VisibleForm.LIVE, VisibleForm.REVIEW):
        view = replace(view, document=DocumentState.EDITABLE_DRAFT, text='One.\nTwo.\nThree.')
    widget = controller.widget = surface.LiveSurfaceWidget(controller, reduced_motion=True)
    widget._expiry_timer.stop()  # Exercise explicit layouts independently of the model's form selection.
    try:
        with qt_widget_scope(widget):
            widget.show()
            zoom.set_factor(scale)
            widget.refresh(view, animate=False)
            retry = widget._paste_again_control = PasteAgainControl(widget, app)
            retry.present()
            controller._place_widget()
            qapp.processEvents()
            assert QRect(0, 0, 1920, 1040).contains(widget.geometry())
            bounds = widget.geometry()
            dock_distance = {'top': bounds.top(), 'bottom': 1039 - bounds.bottom(),
                             'left': bounds.left(), 'right': 1919 - bounds.right()}
            assert dock_distance[edge] > 0
            assert widget._display_form() is form
            assert widget._state.text() == 'microphone unavailable'
            assert_label_fits(widget, widget._state)
            assert widget._state.font().pixelSize() == round(theme.TYPE_BODY * scale)
            icon = QRect(widget._state.x() - surface.STATE_ICON_SPACE, widget._state.y(), 24, 24)
            regions = [icon, widget.mark_rect, widget._state.geometry()]
            assert retry.isVisible()
            assert retry.button.fontMetrics().horizontalAdvance(retry.button.text()) < retry.width()
            regions.append(retry.geometry())
            if form is not VisibleForm.MARK:
                assert_label_fits(widget, widget._lane)
                assert widget._clean_up.isVisible()
                regions.extend((widget._lane.geometry(), widget._clean_up.geometry()))
            if form in (VisibleForm.LIVE, VisibleForm.REVIEW):
                assert widget._reread.isVisible() and widget._clear.isVisible()
                assert widget._transcript.toPlainText() == view.text
                assert widget._transcript.verticalScrollBar().maximum() == 0
                regions.extend((widget._transcript.geometry(), widget._reread.geometry(), widget._clear.geometry()))
            assert all(widget.card_rect.contains(region) for region in regions)
            assert all(not first.intersects(second) for first, second in combinations(regions, 2))
    finally:
        zoom.set_factor(previous_scale)
