"""Exercise both floating cards with a simulated desktop pointer and clock."""

import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QEnterEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'packages'))
from ia_learning_core.controller import LearningController
from ia_learning_core.core import parse_annotation
from ia_learning_core.settings import LearningSettings
from ia_learning_core.subtitle import LearningWidget


class CardPointerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        cursor = patch('ia_learning_core.subtitle.QCursor')
        clock = patch('ia_learning_core.subtitle.monotonic', return_value=1.0)
        screen = patch('ia_learning_core.explanations.available', return_value=QRect(0, 0, 1920, 1080))
        self.cursor = cursor.start().pos
        self.cursor.return_value = QPoint()
        self.clock = clock.start()
        screen.start()
        self.addCleanup(screen.stop)
        self.addCleanup(clock.stop)
        self.addCleanup(cursor.stop)
        self.widget = w = LearningWidget()
        self.addCleanup(w.close)
        self.controller = LearningController(w, LearningSettings(lambda: 'mock', lambda: 'unused'))
        self.addCleanup(self.controller.close)
        w.setGeometry(230, 410, 500, 180)
        w.show()
        sentence = {
            'source': 'Turn the lights off.',
            'annotated': '<#E1>Turn</#E1> the <#W1>lights</#W1> <#E1><#W2>off</#W2></#E1>.',
            'annotations': [
                {'id': 'E1', 'canonical': 'turn off', 'category': 'Multiword Verbs'},
                {'id': 'W1', 'canonical': 'light', 'category': 'Beyond Top 2000'},
                {'id': 'W2', 'canonical': 'off', 'category': 'Less Common Senses'},
            ],
        }
        self.controller.apply_json(
            sentence['source'], json.dumps({'sentences': [sentence]}), local_answer=lambda *_: '离线测试'
        )
        self.app.processEvents()

    def position(self, number=0, fragment=0):
        view = self.widget.view
        return view.displayed_rect(view.rects[number][fragment]).center().toPoint()

    def move(self, local, *, enter=False):
        view = self.widget.view
        self.cursor.return_value = view.mapToGlobal(local)
        pos, screen = QPointF(local), QPointF(self.cursor.return_value)
        event = (
            QEnterEvent(pos, pos, screen)
            if enter
            else QMouseEvent(QEvent.MouseMove, pos, screen, Qt.NoButton, Qt.NoButton, Qt.NoModifier)
        )
        self.app.sendEvent(view, event)
        return self.cursor.return_value

    def hover(self, number=0):
        return self.move(self.position(number))

    def click(self, number=0, *, double=False):
        view = self.widget.view
        local = self.position(number)
        self.cursor.return_value = view.mapToGlobal(local)
        if double:
            QTest.mouseDClick(view, Qt.LeftButton, pos=local)
            QTest.mouseRelease(view, Qt.LeftButton, pos=local)
        else:
            QTest.mouseClick(view, Qt.LeftButton, pos=local)
        self.assertTrue(self.widget._card_pointer.timer.isActive())
        return self.cursor.return_value

    def sample(self, point, seconds=0.04):
        self.cursor.return_value = point
        self.clock.return_value += seconds
        self.widget._card_pointer.timer.timeout.emit()

    def assert_dismissed(self):
        w = self.widget
        self.assertIsNone(w.current)
        self.assertTrue(w.preview.isHidden())
        self.assertTrue(w.panel.isHidden())
        self.assertTrue(w.detail.isHidden())
        self.assertFalse(w.panel_button.isChecked())
        self.assertFalse(w._card_pointer.timer.isActive())

    def test_enter_and_move_preview_once_and_layout_does_not_reopen(self):
        w = self.widget
        requests = []
        w.preview_requested.connect(requests.append)
        self.move(self.position(1), enter=True)
        self.hover(1)
        self.move(self.position(1) + QPoint(1, 0))
        self.assertTrue(w.preview.isVisible())
        self.assertTrue(w.panel.isHidden())
        self.assertTrue(w.detail.isHidden())
        self.assertEqual(requests, [1])
        w.dismiss()
        self.controller.render()
        self.move(self.position(1) + QPoint(1, 0), enter=True)
        self.assertEqual(requests, [1])
        self.assert_dismissed()

    def test_stationary_hover_gets_newly_streamed_range_but_ignores_metadata_after_dismiss(self):
        w, core = self.widget, self.controller.core
        complete = core.document
        position = self.position()
        core.document = parse_annotation(complete['source'], '', partial=True)
        core.annotation_pending = True
        self.controller.render()
        self.move(position)
        self.assert_dismissed()
        core.document = parse_annotation(complete['source'], complete['raw'].split('"annotations"')[0], partial=True)
        self.controller.render()
        self.assertEqual(w.current, 0)
        self.assertTrue(w.preview.isVisible())
        w.dismiss()
        core.document, core.annotation_pending = complete, False
        self.controller.render()
        self.assert_dismissed()

    def test_late_annotations_cannot_open_a_card_for_a_hidden_window(self):
        w, core = self.widget, self.controller.core
        complete = core.document
        position = self.position()
        core.document = parse_annotation(complete['source'], '', partial=True)
        self.controller.render()
        self.move(position)
        w.hide()
        core.document = complete
        self.controller.render()
        self.assert_dismissed()

    def test_direct_click_opens_detail_and_repeat_or_double_requests_ai(self):
        w = self.widget
        clicks = []
        w.selected.connect(lambda number, double: clicks.append((number, double)))
        self.click(1)
        self.assertTrue(w.detail.isVisible())
        self.assertTrue(w.preview.isHidden())
        self.assertFalse(w.panel.isVisible())
        self.click(1)
        self.assertTrue(w.panel.ai.isVisible())
        w.dismiss()
        self.click(0, double=True)
        self.assertTrue(w.panel.ai.isVisible())
        self.assertEqual(clicks, [(1, False), (1, False), (0, True)])

    def test_passing_other_marks_toward_chat_preserves_selection_and_draft(self):
        w = self.widget
        self.hover()
        self.click(double=True)
        w.panel.input.setText('常见搭配')
        for number in (1, 2):
            self.sample(self.hover(number))
            self.assertEqual(w.current, 0)
            self.assertTrue(w.panel.isVisible())
            self.assertTrue(w.preview.isHidden())
        w.panel.slide.setCurrentTime(w.panel.slide.duration())
        self.sample(w.panel.geometry().center())
        self.assertEqual(w.panel.input.text(), '常见搭配')
        self.sample(w.panel.geometry().bottomLeft() + QPoint(-3, 0))
        self.assert_dismissed()

    def test_stopping_on_a_different_mark_opens_its_preview_after_crossing_grace(self):
        w = self.widget
        self.click()
        self.sample(self.hover(1))
        self.assertTrue(w.detail.isVisible())
        self.sample(self.cursor.return_value, 0.4)
        self.assertEqual(w.current, 1)
        self.assertTrue(w.preview.isVisible())
        self.assertTrue(w.detail.isHidden())

    def test_leaving_detail_straight_onto_another_mark_shows_its_preview(self):
        w = self.widget
        self.click()
        w.detail.slide.setCurrentTime(w.detail.slide.duration())
        self.sample(w.detail.geometry().center())
        self.sample(self.hover(1))
        self.assertTrue(w.detail.isHidden())
        self.assertEqual(w.current, 1)
        self.assertTrue(w.preview.isVisible())

    def test_moving_away_from_either_level_closes_it(self):
        for detail in (False, True):
            with self.subTest(detail=detail):
                start = self.click() if detail else self.hover()
                away = start + QPoint(-70, 60)
                self.sample(away)
                self.sample(away, 0.18)
                self.assert_dismissed()

    def test_fragments_gap_and_preview_exit(self):
        w = self.widget
        requests = []
        w.preview_requested.connect(requests.append)
        self.hover()
        initial = w.anchor()
        other = w.view.displayed_rect(w.view.rects[0][1])
        underline = QPoint(other.center().toPoint().x(), int(other.bottom() - 2))
        self.sample(self.move(underline))
        self.assertEqual(w.view.fragment, 1)
        self.assertNotEqual(w.anchor(), initial)
        self.assertEqual(requests, [0])
        self.sample(self.move(other.center().toPoint()))
        # Crossing the nested word on the way to the preview keeps the phrase.
        self.assertEqual(w.current, 0)
        self.sample(self.cursor.return_value, 0.16)
        self.assertEqual(w.current, 2)
        self.move(underline)
        self.assertEqual(requests, [0, 2, 0])
        self.sample(self.cursor.return_value, 1)
        self.assertTrue(w.preview.isVisible())
        gap = w.preview.geometry().bottomRight() + QPoint(-80, 6)
        self.sample(gap)
        self.sample(gap, 0.19)
        self.assertTrue(w.preview.isVisible())
        self.sample(w.preview.geometry().center())
        self.sample(gap)
        self.assert_dismissed()

    def test_nested_word_does_not_steal_preview_while_moving_up_from_underline(self):
        w = self.widget
        rect = w.view.displayed_rect(w.view.rects[0][1])
        self.move(QPoint(rect.center().toPoint().x(), int(rect.bottom() - 2)))
        self.assertEqual(w.current, 0)
        self.sample(self.move(rect.center().toPoint()))
        self.sample(w.preview.geometry().center())
        self.assertEqual(w.current, 0)
        self.assertTrue(w.preview.isVisible())
        self.sample(w.preview.geometry().topLeft() - QPoint(2, 2))
        self.assert_dismissed()

    def test_crossing_toward_chat_allows_diagonal_motion_but_not_stopping_in_gap(self):
        w = self.widget
        for left, direction in ((230, 1), (1320, -1)):
            with self.subTest(direction=direction):
                w.move(left, 410)
                start = self.click(number=1, double=True)
                for step in range(1, 5):
                    self.sample(start + QPoint(direction * 40, -35) * step, 0.2)
                    self.assertTrue(w.panel.isVisible())
                self.sample(self.cursor.return_value, 0.4)
                self.assert_dismissed()

    def test_click_preview_restarts_tracking_for_detail_and_button_can_reopen(self):
        w = self.widget
        self.hover()
        origin = w.preview.geometry().center()
        self.sample(origin)
        QTest.mouseClick(w.preview, Qt.LeftButton, pos=w.preview.rect().center())
        self.assertTrue(w.detail.isVisible())
        self.sample(origin, 1)
        self.sample(origin + QPoint(65, 0))
        w.detail.slide.setCurrentTime(w.detail.slide.duration())
        self.sample(w.detail.geometry().center())
        self.controller.render()
        self.sample(w.detail.geometry().bottomRight() - QPoint(15, 15), 2)
        self.assertTrue(w.detail.isVisible())
        self.sample(origin)
        self.assertTrue(w.detail.isVisible())
        self.sample(w.detail.geometry().topLeft() - QPoint(3, 3))
        self.assert_dismissed()
        button = w.panel_button
        clicks = []
        w.selected.connect(lambda number, double: clicks.append((number, double)))
        self.cursor.return_value = button.mapToGlobal(button.rect().center())
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertEqual(clicks, [(0, False)])
        self.sample(self.cursor.return_value + QPoint(2, 0))
        self.sample(self.cursor.return_value, 1)
        self.assertTrue(w.detail.isVisible())
        w.hide()
        self.assert_dismissed()

    def test_switching_mark_cancels_pending_dismissal(self):
        self.sample(self.hover() + QPoint(0, 60))
        point = self.hover(number=1)
        self.sample(point, 1)
        self.assertEqual(self.widget.current, 1)
        self.assertTrue(self.widget.preview.isVisible())

    def test_turning_away_even_while_getting_closer_to_the_chat(self):
        w = self.widget
        start = self.click(1, double=True)
        w.panel.slide.setCurrentTime(w.panel.slide.duration())
        self.assertGreater(w.panel.x(), start.x())
        # Distance to the left side decreases, but this path misses the panel.
        for step in range(1, 4):
            self.sample(start + QPoint(4, -34) * step, 0.08)
        self.assert_dismissed()

    def test_preview_to_detail_is_a_horizontal_expansion_with_fixed_near_edge(self):
        w = self.widget
        for top in (0, 600):
            with self.subTest(top=top):
                w.move(230, top)
                self.hover(1)
                origin = w.preview.geometry()
                self.click(1)
                slide = w.detail.slide
                self.assertEqual(slide.startValue(), origin)
                dest = slide.endValue()
                self.assertGreater(dest.width() - origin.width(), dest.height() - origin.height())
                self.assertEqual(dest.center().x(), origin.center().x())
                self.assertFalse(dest.intersects(w.anchor()))
                for t in (0, slide.duration() // 3, slide.duration()):
                    slide.setCurrentTime(t)
                    current = w.detail.geometry()
                    if top:
                        self.assertEqual(current.bottom(), origin.bottom())
                    else:
                        self.assertEqual(current.top(), origin.top())
                    if t == slide.duration() // 3:
                        self.assertEqual(current.width(), dest.width())
                        self.assertLess(current.height(), dest.height())
                self.sample(dest.center())
                self.sample(dest.topRight() + QPoint(5, -2))
                self.assert_dismissed()

    def test_empty_panel_allows_moving_from_button_to_first_selection(self):
        w = self.widget
        self.cursor.return_value = w.panel_button.mapToGlobal(w.panel_button.rect().center())
        QTest.mouseClick(w.panel_button, Qt.LeftButton)
        self.sample(w.view.mapToGlobal(w.view.rect().center()))
        self.sample(self.cursor.return_value, 1)
        self.assertTrue(w.detail.isVisible())
        self.click()
        self.assertTrue(w.detail.isVisible())
        self.assertEqual(w.current, 0)

    def test_preview_click_waits_for_metadata_unless_pointer_leaves(self):
        w, core = self.widget, self.controller.core
        complete = core.document
        partial = parse_annotation(complete['source'], complete['raw'].split('"annotations"')[0], partial=True)
        for leave in (True, False):
            with self.subTest(leave=leave):
                core.document, core.annotation_pending = partial, True
                self.controller.render()
                self.move(QPoint(4, 4))
                start = self.hover()
                self.sample(w.preview.geometry().center())
                QTest.mouseClick(w.preview, Qt.LeftButton, pos=w.preview.rect().center())
                self.assertTrue(w.waiting_detail)
                self.assertTrue(w.preview.isVisible())
                if leave:
                    self.sample(start)
                core.document, core.annotation_pending = complete, False
                self.controller.render()
                if leave:
                    self.assert_dismissed()
                else:
                    self.assertTrue(w.detail.isVisible())
                    self.assertTrue(w.preview.isHidden())
