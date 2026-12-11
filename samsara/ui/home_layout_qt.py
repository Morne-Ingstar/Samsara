"""861 Home footer: measured line breaks, one set of accessible controls."""
from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QLabel, QPushButton, QSizePolicy, QWidget

from samsara.support_feedback import DOCUMENTATION_URL
from samsara.ui import theme
from samsara.ui.command_cheatsheet_qt import UNAVAILABLE_TEXT
from samsara.ui.history_view import _FlowLayout


LINK_WEIGHT = 700


class CatalogNote(QLabel):
    """Keep the fallback Help link inside the wrapping status sentence."""

    def __init__(self):
        from samsara.ui.home_qt import _label_css, open_url

        super().__init__()
        self.setProperty("typeRole", "note")
        self.setProperty("homeLink", True)
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.setAccessibleName("Command list unavailable")
        self.setStyleSheet(
            f"QLabel {{ {_label_css('note', theme.TEXT_SECONDARY, 400)} }}"
            f"QLabel {{ border: 1px solid transparent; }}"
            f"QLabel:focus {{ border-color: {theme.ACCENT}; border-radius: 3px; }}"
        )
        self._link_hovered = False
        self.linkActivated.connect(open_url)
        self.linkHovered.connect(self._on_link_hovered)
        theme.theme_change_signal().changed.connect(self._style_link)
        self._style_link()

    def keyPressEvent(self, event):
        # The focus ring belongs to the note's single link. Enter works even
        # after hover or a palette switch has rebuilt the anchor formatting.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.linkActivated.emit(DOCUMENTATION_URL)
            event.accept()
            return
        super().keyPressEvent(event)

    def _on_link_hovered(self, url):
        self._link_hovered = bool(url)
        self._style_link()
        # Replacing the rich text resets QLabel's own anchor cursor.
        if self._link_hovered:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()

    def _style_link(self):
        color = theme.ACCENT_HOVER if self._link_hovered else theme.ACCENT
        style = f"color: {color}; font-weight: {LINK_WEIGHT}; text-decoration: none;"
        text = UNAVAILABLE_TEXT.replace('<a href=', f'<a style="{style}" href=', 1)
        if self.text() != text:
            self.setText(text)


class InsetFlowLayout(_FlowLayout):
    """Home's tray needs real insets; the shared flow intentionally ignores margins."""

    def _do_layout(self, rect, test_only):
        margins = self.contentsMargins()
        inner = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        return super()._do_layout(inner, test_only) + margins.top() + margins.bottom()

    def minimumSize(self):
        margins = self.contentsMargins()
        return super().minimumSize() + QSize(margins.left() + margins.right(),
                                             margins.top() + margins.bottom())


class _InkLink(QPushButton):
    def sizeHint(self):
        from samsara.ui.home_qt import _px
        self.ensurePolished()
        return QSize(max(_px(44), super().sizeHint().width(),
                         QFontMetrics(self.font()).horizontalAdvance(self.text()) + 4), _px(44))

    def minimumSizeHint(self):
        return self.sizeHint()


class HomeFooter(QWidget):
    """Creed, support links and sentence in one left-aligned group."""

    def __init__(self, home):
        super().__init__(home)
        from samsara.ui.home_qt import (
            CREED, IDENTITY_LINKS, KOFI_LINK, KOFI_URL, SUPPORT_LINE, _label, _link, _label_css, _px,
        )
        from samsara.ui.widgets.spin_word_label import SpinWordLabel
        self.setObjectName("homeFooter")
        self.setStyleSheet("background: transparent;")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.creed = _label(CREED, role="creed", color=theme.TEXT_SECONDARY,
                            weight=theme.FONT_WEIGHT_CREED, family=theme.FONT_FAMILY_DISPLAY, wrap=True)
        self.creed.setParent(self)
        self.creed.setStyleSheet(_label_css("creed", theme.TEXT_SECONDARY, theme.FONT_WEIGHT_CREED,
                                           family=theme.FONT_FAMILY_DISPLAY).replace(
                                               f"font-size: {_px(theme.TYPE_CREED)}px",
                                               f"font-size: {_px(theme.TYPE_BODY)}px"))
        self.creed.setAccessibleName("Creed")
        self.creed.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.links = QWidget(self)
        self.links.setStyleSheet("background: transparent;")
        self.links.setAccessibleName("Links")
        from samsara.ui.home_qt import FlowLayout, open_url
        self.flow = FlowLayout(self.links, h_spacing=8, v_spacing=8)
        self.flow.setContentsMargins(0, 0, 0, 0)
        home._links = {}
        for text, url in (*IDENTITY_LINKS, (KOFI_LINK, KOFI_URL)):
            prototype = _link(text, url)
            button = _InkLink(text, self.links)
            button.setStyleSheet(prototype.styleSheet())
            button.setFont(prototype.font())
            button.setAccessibleName(text)
            button.setAccessibleDescription(url)
            button.setProperty("typeRole", prototype.property("typeRole"))
            button.setProperty("homeLink", True)
            button.setCursor(prototype.cursor())
            button.setFocusPolicy(prototype.focusPolicy())
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            button.setFlat(True)
            button.clicked.connect(lambda checked=False, u=url: open_url(u))
            prototype.deleteLater()
            self.flow.addWidget(button)
            home._links[text] = button
        self.support = SpinWordLabel(SUPPORT_LINE, word="spins", parent=self)
        self.support.setStyleSheet(_label_css("note", theme.TEXT_SECONDARY, 400))
        self.support.setWordWrap(True)
        self.support.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        home._creed = self.creed
        home._creed_box = self
        home._tagline_row = self
        home._links_row = home._support_row = self.links
        home._support_text = self.support

    def _measure(self, width):
        from samsara.ui.home_qt import _px
        self.creed.ensurePolished()
        self.support.ensurePolished()
        for i in range(self.flow.count()):
            self.flow.itemAt(i).widget().ensurePolished()
        creed_w = QFontMetrics(self.creed.font()).horizontalAdvance(self.creed.text()) + 4
        links_w = sum(self.flow.itemAt(i).sizeHint().width() for i in range(self.flow.count())) + 8 * (self.flow.count() - 1)
        label_w = min(width, creed_w)
        creed_h = max(_px(22), self.creed.heightForWidth(max(1, label_w)))
        link_w = min(width, links_w)
        link_h = self.flow.heightForWidth(link_w)
        support_metrics = QFontMetrics(self.support.font())
        support_w = support_metrics.horizontalAdvance(self.support.text()) + 4
        beside = links_w + 16 + support_w <= width
        support_w = min(width, support_w)
        support_h = max(support_metrics.horizontalAdvance("spins") + 2,
                        self.support.heightForWidth(support_w))
        return label_w, creed_h, link_w, link_h, support_w, support_h, beside

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        _, creed_h, _, link_h, _, support_h, beside = self._measure(max(1, width))
        return creed_h + (max(link_h, support_h) if beside else link_h + support_h)

    def sizeHint(self):
        return QSize(760, self.heightForWidth(self.width() or 760))

    def minimumSizeHint(self):
        return QSize(0, self.heightForWidth(self.width() or 760))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def arrange(self):
        cw, ch, lw, lh, sw, sh, beside = self._measure(max(1, self.width()))
        self.creed.setGeometry(0, 0, cw, ch)
        row_h = max(lh, sh) if beside else lh
        self.links.setGeometry(0, ch + (row_h - lh) // 2, lw, lh)
        self.support.setGeometry(lw + 16 if beside else 0,
                                 ch + (row_h - sh) // 2 if beside else ch + lh, sw, sh)
        self.flow.setGeometry(QRect(0, 0, lw, lh))
