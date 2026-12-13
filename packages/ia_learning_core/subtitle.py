"""Embeddable subtitle interaction. No model calls or application configuration."""

from PySide6.QtCore import Qt, QEvent, QPointF, Signal
from PySide6.QtGui import QShortcut
from PySide6.QtWidgets import QWidget, QToolButton

from . import core
from .explanations import DiscussionPanel, Preview
from .view import AnnotatedTextView


class SubtitleView(AnnotatedTextView):
    """Remember the clicked fragment of wrapped or discontinuous annotations."""

    scrolled = Signal()
    double_clicked = Signal(int)
    fragment = 0

    def mousePressEvent(self, event):
        number = self.target_at(event.position())
        if number is not None:
            self.fragment = next(
                i for i, r in enumerate(self.rects[number]) if self.displayed_rect(r).contains(event.position())
            )
            if event.button() == Qt.LeftButton:
                if event.type() == QEvent.MouseButtonDblClick:
                    self.double_clicked.emit(number)
                else:
                    self.annotation_clicked.emit(number)
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        # Qt delivers the second press as a double-click event.
        self.mousePressEvent(event)

    def wheelEvent(self, event):
        super().wheelEvent(event)
        self.scrolled.emit()


class LearningWidget(QWidget):
    """Interactive English text, optional surrounding subtitle and anchored cards."""

    selected = Signal(int, bool)
    dismissed = Signal()
    visibility_changed = Signal(bool)

    def __init__(self, parent=None, flags=Qt.Widget):
        super().__init__(parent, flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.source, self.items = '', []
        self.prefix, self.suffix = '', ''
        self.drag_origin = None
        self.dragged = False
        self.current = None
        self.last_key = None
        self.waiting_detail = False
        self.preview = Preview(self.window())
        self.panel = DiscussionPanel(self.window())
        self.panel.dismissed.connect(self.dismiss)
        QShortcut(Qt.Key_Escape, self, activated=self.dismiss)
        self.view = SubtitleView(self)
        self.panel_button = QToolButton(self)
        self.panel_button.setCheckable(True)
        self.panel_button.setText('详解')
        self.panel_button.setToolTip('打开或收起语境详解')
        self.panel_button.setCursor(Qt.PointingHandCursor)
        self.panel_button.setStyleSheet("""
            QToolButton {color:#dbdbef; background:#333647; border:1px solid #515468;
                         border-radius:10px; font:12px "Microsoft YaHei UI";}
            QToolButton:hover {background:#45495f;}
            QToolButton:disabled {color:#9da0b7; background:#272937; border-color:#393b4d;}
            QToolButton:checked {background:#cecce9;color:#141621;}
        """)
        self.panel_button.clicked.connect(self.toggle_panel)
        self.view.scrolled.connect(self.reposition)
        self.view.annotation_clicked.connect(lambda number: self.selected.emit(number, False))
        self.view.double_clicked.connect(lambda number: self.selected.emit(number, True))
        self.view.blank_pressed.connect(self.start_drag)
        self.view.blank_moved.connect(self.drag_to)
        self.view.blank_released.connect(self.finish_drag)
        self.position_children()

    def showEvent(self, event):
        super().showEvent(event)
        self.visibility_changed.emit(True)

    def hideEvent(self, event):
        self.dismiss()
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.ActivationChange and self.isActiveWindow() and hasattr(self, 'panel'):
            self.panel.keep_above()

    def toggle_panel(self, checked):
        if not checked:
            self.dismiss()
            return
        number = self.current
        if number is None and self.last_key is not None:
            number = next(
                (
                    i
                    for i, item in enumerate(self.items)
                    if core.annotation_key(item) == self.last_key and self.view.rects[i]
                ),
                None,
            )
        if number is not None:
            self.selected.emit(number, True)
            self.panel_button.setChecked(self.panel.isVisible())
        else:
            self.panel.show_empty()

    def set_content(self, source, items, enabled=None):
        # Remap before geometry changes can synchronously trigger resize/move events.
        previous_anchor = self.anchor()
        old = self.items[self.current] if self.current is not None else None
        if old is not None:
            key = core.annotation_key(old)
            number = next((i for i, item in enumerate(items) if core.annotation_key(item) == key), None)
            if number is None or source != self.source or (enabled is not None and old['category'] not in enabled):
                self.dismiss()
            elif not old.get('metadata_pending') and items[number]['annotation'] != old['annotation']:
                self.dismiss()
            else:
                self.current = number
        scroll = self.view.scroll if source == self.source else 0
        self.source, self.items = source, items
        # The API and selection keys stay relative to English. Only layout spans
        # are shifted when the companion line precedes it (including newlines).
        display_items = items
        if self.prefix:
            offset = len(self.prefix)
            display_items = [dict(item, ranges=[(a + offset, b + offset) for a, b in item['ranges']]) for item in items]
        self.view.set_content(self.prefix + source + self.suffix, display_items, enabled)
        self.view.scroll = min(scroll, max(0, self.view.content_height - self.view.text_area().height()))
        self.fit_content()
        # A metadata-only snapshot must not interrupt the panel's opening animation.
        if previous_anchor != self.anchor():
            self.reposition()
        self.update()

    def fit_content(self):
        """The host decides whether a text update should resize its window."""

    def dismiss(self):
        self.current = None
        self.waiting_detail = False
        self.panel_button.setChecked(False)
        self.preview.hide()
        self.panel.slide.stop()
        self.panel.hide()
        self.dismissed.emit()

    def anchor(self):
        if self.current is None or not 0 <= self.current < len(self.view.rects):
            return None
        rects = self.view.rects[self.current]
        if not rects:
            return None
        rect = self.view.displayed_rect(rects[min(self.view.fragment, len(rects) - 1)])
        visible = rect.intersected(self.view.text_area()).toAlignedRect()
        if visible.isEmpty():
            return None
        visible.moveTopLeft(self.view.mapToGlobal(visible.topLeft()))
        return visible

    def reposition(self):
        anchor = self.anchor()
        if self.panel.isVisible():
            self.panel.place(anchor if anchor is not None else self.window().frameGeometry())
        elif anchor is None and self.current is not None:
            self.dismiss()
        elif self.preview.isVisible():
            self.preview.place(anchor)

    def moveEvent(self, event):
        super().moveEvent(event)
        self.reposition()

    def closeEvent(self, event):
        self.view.focus(None)
        super().closeEvent(event)

    def position_children(self):
        if not hasattr(self, 'view'):
            return
        self.view.setGeometry(self.rect())
        self.panel_button.setGeometry(self.width() - 86, self.height() - 41, 56, 23)
        self.reposition()

    def resizeEvent(self, event):
        self.position_children()
        super().resizeEvent(event)

    def start_drag(self, global_position):
        self.dragged = False
        if not getattr(self.window(), 'pinned', False):
            self.drag_origin = global_position - QPointF(self.window().pos())

    def drag_to(self, global_position):
        if self.drag_origin is not None:
            self.dragged = True
            self.window().move((global_position - self.drag_origin).toPoint())

    def finish_drag(self):
        if not self.dragged:
            self.dismiss()
        self.drag_origin = None
