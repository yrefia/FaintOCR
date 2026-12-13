"""Embeddable subtitle interaction. No model calls or application configuration."""

from time import monotonic

from PySide6.QtCore import Qt, QAbstractAnimation, QEvent, QObject, QPointF, QTimer, Signal
from PySide6.QtGui import QCursor, QShortcut
from PySide6.QtWidgets import QWidget, QToolButton

from . import core
from .explanations import DetailCard, DiscussionPanel, Preview
from .view import AnnotatedTextView


def _distance_squared(point, rect):
    """Distance to the nearest point on the card, including its corners."""
    dx = max(rect.left() - point.x(), 0, point.x() - rect.right())
    dy = max(rect.top() - point.y(), 0, point.y() - rect.bottom())
    return dx * dx + dy * dy


def _aimed_at(start, point, rect):
    """Project the motion ray through both axes of the card, allowing a little hand drift."""
    if _distance_squared(point, rect) >= _distance_squared(start, rect):
        return False
    first, last = 0.0, float('inf')
    for origin, step, low, high in (
        (start.x(), point.x() - start.x(), rect.left(), rect.right()),
        (start.y(), point.y() - start.y(), rect.top(), rect.bottom()),
    ):
        if step == 0:
            if not low - 12 <= origin <= high + 12:
                return False
        else:
            a, b = (low - 12 - origin) / step, (high + 12 - origin) / step
            first, last = max(first, min(a, b)), min(last, max(a, b))
    return first <= last


class _CardPointer(QObject):
    """Follow the pointer across the desktop gap between independent tool windows."""

    def __init__(self, subtitle):
        super().__init__(subtitle)
        self.subtitle = subtitle
        self.timer = QTimer(self)
        self.timer.setInterval(32)
        self.timer.timeout.connect(self.check)
        subtitle.preview.installEventFilter(self)
        subtitle.detail.installEventFilter(self)
        subtitle.panel.installEventFilter(self)

    def eventFilter(self, card, event):
        if event.type() == QEvent.Show:
            # Each level has a new starting point, including a click on the preview.
            self.card = card
            self.previous = QCursor.pos()
            self.entered = card is self.subtitle.detail and card.geometry().contains(self.previous)
            self.deadline = None
            self.timer.start()
        elif event.type() == QEvent.Hide and card is getattr(self, 'card', None):
            self.timer.stop()
        return False

    def over_trigger(self, point):
        if self.subtitle.current is None:
            # The empty panel invites a click on any annotation in the subtitle.
            return self.subtitle.window().frameGeometry().contains(point)
        button = self.subtitle.panel_button
        if button.isVisible() and button.rect().contains(button.mapFromGlobal(point)):
            return True
        view, number = self.subtitle.view, self.subtitle.current
        local = view.mapFromGlobal(point)
        if view.pointer == point and view.target_at(local) not in (None, number):
            # The word inside a phrase is a separate destination if we stop on it.
            return False
        # A wrapped or discontinuous annotation can have several clickable fragments.
        return view.text_area().contains(local) and any(
            view.displayed_rect(rect).contains(local) for rect in view.rects[number]
        )

    def over_another_mark(self, point):
        view = self.subtitle.view
        return view.pointer == point and view.hovered not in (None, self.subtitle.current)

    def dismiss_at(self, point):
        another_mark = self.over_another_mark(point)
        self.subtitle.dismiss()
        if another_mark:
            self.subtitle.request_hover()

    def crossing_to_preview(self, point):
        # On nested annotations, the top edge can belong to grammar and the
        # underline to a phrase. Keep a vertical path to the original preview.
        delta = point - self.previous
        target = self.card.geometry()
        return abs(delta.y()) >= abs(delta.x()) and _aimed_at(self.previous, point, target)

    def check(self):
        point, previous = QCursor.pos(), self.previous
        self.previous = point
        if point == previous and self.deadline is None:
            # Relayouts and slide animations are not pointer exits.
            return
        target = self.card.geometry()
        if self.card is not self.subtitle.preview and self.card.slide.state() == QAbstractAnimation.Running:
            target = self.card.slide.endValue()
        if target.contains(point) or (self.card is self.subtitle.detail and self.card.geometry().contains(point)):
            self.entered = True
            self.deadline = None
        elif self.entered:
            self.dismiss_at(point)
        elif self.over_trigger(point):
            self.deadline = None
        else:
            now = monotonic()
            # Renew the crossing grace only while making progress. Small sideways
            # corrections are fine, but turning away or stopping closes the card.
            if _aimed_at(previous, point, target):
                # A short pause over another mark means switching entries. In the
                # empty gap allow more time for a slow or diagonal crossing.
                self.deadline = now + (0.14 if self.over_another_mark(point) else 0.32)
            elif point != previous:
                limit = now + 0.12
                if self.deadline is None or self.deadline > limit:
                    self.deadline = limit
            if now >= self.deadline:
                self.dismiss_at(point)


class SubtitleView(AnnotatedTextView):
    """Remember pointer motion separately from focus changes caused by relayout."""

    scrolled = Signal()
    pointer_moved = Signal()
    double_clicked = Signal(int)
    fragment = 0
    pointer = None
    last_position = None

    def showEvent(self, event):
        self.pointer = None
        self.last_position = QCursor.pos()
        super().showEvent(event)

    def enterEvent(self, event):
        super().enterEvent(event)
        if not self._blank_pressed:
            self.track_pointer(event)

    def leaveEvent(self, event):
        self.pointer = None
        self.last_position = QCursor.pos()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() or self._blank_pressed:
            self.pointer = None
            super().mouseMoveEvent(event)
        else:
            self.track_pointer(event)

    def track_pointer(self, event):
        point = event.globalPosition().toPoint()
        if self.last_position == point:
            return
        self.pointer = self.last_position = point
        self.focus(self.target_at(event.position()))
        self.pointer_moved.emit()

    def fragment_at(self, number, point):
        return next(i for i, r in enumerate(self.rects[number]) if self.displayed_rect(r).contains(point))

    def mousePressEvent(self, event):
        number = self.target_at(event.position())
        if number is not None:
            self.fragment = self.fragment_at(number, event.position())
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
    preview_requested = Signal(int)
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
        self.detail = DetailCard(self.window())
        self.detail.dismissed.connect(self.dismiss)
        self.panel = DiscussionPanel(self.window())
        self.panel.dismissed.connect(self.dismiss)
        QShortcut(Qt.Key_Escape, self, activated=self.dismiss)
        self.view = SubtitleView(self)
        self.panel_button = QToolButton(self)
        self.panel_button.setCheckable(True)
        self.panel_button.setText('详解')
        self.panel_button.setToolTip('打开或收起详解')
        self.panel_button.setCursor(Qt.PointingHandCursor)
        self.panel_button.setStyleSheet("""
            QToolButton {color:#dbdbef; background:#333647; border:1px solid #515468;
                         border-radius:10px; font:12px "Microsoft YaHei UI";}
            QToolButton:hover {background:#45495f;}
            QToolButton:disabled {color:#9da0b7; background:#272937; border-color:#393b4d;}
            QToolButton:checked {background:#cecce9;color:#141621;}
        """)
        self.panel_button.clicked.connect(self.toggle_panel)
        self._card_pointer = _CardPointer(self)
        self.view.scrolled.connect(self.reposition)
        self.view.pointer_moved.connect(self.request_hover)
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
            self.detail.keep_above()
            self.panel.keep_above()

    def request_hover(self):
        # Moving to a detail panel can cross unrelated words. Let the card timer
        # decide whether the pointer actually stopped on another annotation.
        view = self.view
        if (
            not view.isVisible()
            or self.detail.isVisible()
            or self.panel.isVisible()
            or self.waiting_detail
            or view.pointer is None
        ):
            return
        point = view.mapFromGlobal(view.pointer)
        number = view.target_at(point)
        if number is None:
            return
        fragment = view.fragment_at(number, point)
        if self.current == number and self.preview.isVisible():
            if view.fragment != fragment:
                view.fragment = fragment
                self.reposition()
            return
        if self.preview.isVisible() and self._card_pointer.crossing_to_preview(view.pointer):
            return
        view.fragment = fragment
        self.preview_requested.emit(number)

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
            self.selected.emit(number, False)
            self.panel_button.setChecked(self.detail.isVisible())
        else:
            self.detail.show_empty()

    def set_content(self, source, items, enabled=None):
        # Remap before geometry changes can synchronously trigger resize/move events.
        previous_items = self.items
        if source != self.source:
            self.view.pointer = None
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
        # A real hover can predate the first streamed range. Do not reopen on
        # metadata-only updates, layer toggles, or a render after pressing Esc.
        if self.current is None and self.view.pointer is not None and self.view.pointer == QCursor.pos():
            number = self.view.target_at(self.view.mapFromGlobal(self.view.pointer))
            if number is not None:
                key = core.annotation_key(items[number])
                if not any(core.annotation_key(item) == key for item in previous_items):
                    self.view.focus(number)
                    self.request_hover()
        self.update()

    def fit_content(self):
        """The host decides whether a text update should resize its window."""

    def dismiss(self):
        self.current = None
        self.waiting_detail = False
        self.panel_button.setChecked(False)
        self.preview.hide()
        self.detail.slide.stop()
        self.detail.hide()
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
        elif self.detail.isVisible() and (anchor is not None or self.current is None):
            self.detail.place(anchor if anchor is not None else self.window().frameGeometry())
        elif anchor is None and self.current is not None:
            self.dismiss()
        elif self.preview.isVisible():
            self.preview.place(anchor)

    def moveEvent(self, event):
        super().moveEvent(event)
        self.view.last_position = QCursor.pos()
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
