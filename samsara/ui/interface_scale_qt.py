"""Apply live font and stylesheet scaling on top of Qt's startup DPI."""

import re

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QWidget

from samsara.log import get_logger
from samsara.ui_scale import normalize_ui_scale, runtime_ui_scale, step_ui_scale


logger = get_logger(__name__)
_ZOOM_KEYS = {Qt.Key.Key_Equal: 1, Qt.Key.Key_Minus: -1, Qt.Key.Key_0: 0}
_WHEEL_NOTCH = 120


def change_interface_zoom(app, *, steps=0, size=1.0):
    """Save only Interface size, then apply it on the Qt thread."""
    try:
        with app._config_lock:
            if getattr(app, '_config_load_failed', False):
                return False
            had_scale = 'ui_scale' in app.config
            previous = app.config.get('ui_scale', 1.0)
            current = normalize_ui_scale(previous)
            value = step_ui_scale(current, steps) if steps else normalize_ui_scale(size)
            if value == current:
                return True
            app.config['ui_scale'] = value
            try:
                app.save_config()
            except Exception:
                if had_scale:
                    app.config['ui_scale'] = previous
                else:
                    app.config.pop('ui_scale', None)
                raise
    except Exception:
        logger.exception('[SETTINGS] Could not save interface size')
        return False
    apply_interface_scale(value)
    return True


class _ZoomInput(QObject):
    """Handle focused Qt windows and wheel input on the Settings window."""

    def __init__(self, qt_app, owner):
        super().__init__(qt_app)
        self.owner = owner
        self.wheel_delta = 0
        qt_app.installEventFilter(self)

    def eventFilter(self, widget, event):
        kind = event.type()
        if kind not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress, QEvent.Type.Wheel):
            return False
        if not isinstance(widget, QWidget) or event.modifiers() != Qt.KeyboardModifier.ControlModifier:
            return False
        window = widget.window()
        if kind == QEvent.Type.Wheel:
            if not window.property('settingsInterfaceZoom') or not event.angleDelta().y():
                return False
            self.wheel_delta += event.angleDelta().y()
            steps = int(self.wheel_delta / _WHEEL_NOTCH)
            self.wheel_delta -= steps * _WHEEL_NOTCH
            if steps:
                self._change(window, steps)
        else:
            steps = _ZOOM_KEYS.get(event.key())
            if steps is None:
                return False
            if kind == QEvent.Type.KeyPress:
                self._change(window, steps)
        event.accept()
        return True

    def _change(self, window, steps):
        if not change_interface_zoom(self.owner, steps=steps) and window.property('settingsInterfaceZoom'):
            window._show_settings_save_error()


def install_interface_zoom(owner):
    """Install zoom shortcuts when the desktop command executor starts."""
    qt_app = QApplication.instance()
    if qt_app is not None and not hasattr(qt_app, '_interface_zoom_input'):
        qt_app._interface_zoom_input = _ZoomInput(qt_app, owner)



# QSS lengths use unscaled Qt units. Leave strings, URLs, and comments alone.
_QSS_LENGTH = re.compile(r"url\([^)]*\)|/\*.*?\*/|'[^']*'|\"[^\"]*\"|(-?\d+(?:\.\d+)?)(px|pt)\b", re.S)


def _scaled_stylesheet(sheet, factor):
    if factor == 1.0:
        return sheet

    def length(match):
        value, unit = match.groups()
        if value is None:
            return match[0]
        number = float(value) * factor
        if unit == 'px':
            number = round(number)
            # Keep one-pixel borders and focus indicators visible when zooming down.
            if number == 0 and float(value):
                number = 1 if float(value) > 0 else -1
        return f'{number:g}{unit}'

    return _QSS_LENGTH.sub(length, sheet)


def unscaled_stylesheet(owner):
    current = owner.styleSheet()
    previous = getattr(owner, '_interface_stylesheet', None)
    if previous is not None:
        base, applied = previous
        if current == applied:
            return base
        from samsara.ui.theme import retheme_stylesheet

        if current == retheme_stylesheet(applied):
            return retheme_stylesheet(base)
    return current


def apply_stylesheet(owner, sheet, factor):
    styled = _scaled_stylesheet(sheet, factor)
    owner._interface_stylesheet = (sheet, styled) if factor != 1.0 else None
    if styled != owner.styleSheet():
        owner.setStyleSheet(styled)


def _font_at_scale(base, factor):
    font = QFont(base)
    if font.pixelSize() > 0:
        font.setPixelSize(max(1, round(font.pixelSize() * factor)))
    else:
        font.setPointSizeF(font.pointSizeF() * factor)
    return font


class _InterfaceScale(QObject):
    """Keep unscaled style sources while Qt delivers live and lazy widgets."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.base_font = QFont(app.font())
        self.factor = 1.0
        app.installEventFilter(self)

    def refresh_style(self, widget):
        previous = getattr(widget, '_interface_stylesheet', None)
        if widget.styleSheet() or previous is not None:
            apply_stylesheet(widget, unscaled_stylesheet(widget), self.factor)

    def eventFilter(self, widget, event):
        if self.factor == 1.0 or not isinstance(widget, QWidget):
            return False
        if event.type() == QEvent.Type.Show:
            self.refresh_style(widget)
        elif event.type() == QEvent.Type.StyleChange and widget.styleSheet():
            previous = getattr(widget, '_interface_stylesheet', None)
            if previous is None or widget.styleSheet() != previous[1]:
                # Some controls change their own QSS while repolishing. Finish
                # that polish before deriving the scaled copy.
                QTimer.singleShot(0, widget, lambda: self.refresh_style(widget))
        return False

    def set_factor(self, factor):
        if self.factor == factor:
            return
        widgets = self.app.allWidgets()
        explicit_fonts = []
        for widget in widgets:
            if widget.testAttribute(Qt.WidgetAttribute.WA_SetFont):
                current = widget.font()
                previous = getattr(widget, '_interface_font', None)
                base = previous[0] if previous is not None and current == previous[1] else (
                    _font_at_scale(current, 1.0 / self.factor))
                explicit_fonts.append((widget, base))
        if self.factor == 1.0:
            self.base_font = QFont(self.app.font())
        self.factor = factor
        self.app.setFont(_font_at_scale(self.base_font, factor))
        for widget, base in explicit_fonts:
            widget.setFont(_font_at_scale(base, factor))
        apply_stylesheet(self.app, unscaled_stylesheet(self.app), factor)
        for widget in widgets:
            self.refresh_style(widget)
        for widget, base in explicit_fonts:
            widget._interface_font = (base, widget.font()) if factor != 1.0 else None
        for window in self.app.topLevelWidgets():
            refresh = getattr(window, '_sync_interface_scale', None)
            if callable(refresh):
                refresh()
            window.update()


def interface_scale_factor():
    controller = getattr(QApplication.instance(), '_interface_scale', None)
    return 1.0 if controller is None else controller.factor


def apply_interface_scale(value):
    """Apply the requested size relative to the scale already in Qt's DPI."""
    app = QApplication.instance()
    if app is not None:
        factor = runtime_ui_scale(value)
        controller = getattr(app, '_interface_scale', None)
        if controller is None and factor != 1.0:
            controller = app._interface_scale = _InterfaceScale(app)
        if controller is not None:
            controller.set_factor(factor)


def restyle_interface_tree(root):
    """Finish styling a Settings page assembled after zoom was applied."""
    controller = getattr(QApplication.instance(), '_interface_scale', None)
    if controller is not None and controller.factor != 1.0:
        for widget in (root, *root.findChildren(QWidget)):
            controller.refresh_style(widget)
