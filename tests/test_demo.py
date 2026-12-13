"""Baseline comparison and real Qt checks for the active Demo application."""
import ast
import json
import os
from pathlib import Path
import re
import runpy
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QMessageBox, QLineEdit
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packages'))
from ia_learning_core import core, PROMPT_ROOT

# The isolated historical snapshot keeps the comparison runnable on CI.
DEFAULT_REFERENCE_PATH = ROOT / 'hover-isolation/snapshots/old.py'


def baseline_logic():
    path = Path(os.environ.get('FAINTOCR_REFERENCE_PATH') or DEFAULT_REFERENCE_PATH)
    if not path.is_file():
        raise unittest.SkipTest(f'5.4.3 对照文件不存在：{path}；请设置 FAINTOCR_REFERENCE_PATH')
    tree = ast.parse(path.read_text(encoding='utf-8-sig'))
    nodes = []
    constants = {'API_URL', 'CATEGORIES', 'MAX_EXPLANATION_CHARS',
                 'PHRASE_UNDERLINE_COLOR', 'TAG_CATEGORIES', 'TAG_RE',
                 'SAMPLE', 'DEMO', 'DEMO_EXPLANATIONS'}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name != 'rgba':
            nodes.append(node)
        elif isinstance(node, ast.ClassDef) and node.name == 'AnnotationError':
            nodes.append(node)
        elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in constants for t in node.targets):
            nodes.append(node)
    namespace = {'json': json, 're': re}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), namespace)
    return namespace


class DemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.module = runpy.run_path(str(ROOT / 'projects/faintocr-demo/main.py'))

    def setUp(self):
        key_folder = tempfile.TemporaryDirectory()
        self.addCleanup(key_folder.cleanup)
        self.key_path = Path(key_folder.name) / 'deepseek_api_key.json'
        key_env = patch.dict(os.environ, {core.CONFIG_PATH_ENV: str(self.key_path), core.API_KEY_ENV: ''})
        key_env.start()
        self.addCleanup(key_env.stop)
        self.errors = []
        self.hook = patch.object(sys, 'excepthook', lambda *args: self.errors.append(args))
        self.hook.start()
        with patch.object(core, 'load_deepseek_api_key', return_value='startup-test-key-1234'):
            self.window = self.module['AnnotationWindow']()
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Discard):
            self.window.close()
        self.app.processEvents()
        self.hook.stop()
        self.assertFalse(self.errors, self.errors)

    def wait_until(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            self.window.poll()
            time.sleep(.01)
        self.assertTrue(predicate(), 'Timed out waiting for background response')

    def test_baseline_parser_and_payload_equivalence(self):
        ref = baseline_logic()
        source = ref['SAMPLE']
        raw = json.dumps(ref['DEMO'], ensure_ascii=False)
        self.assertEqual(self.module['SAMPLE'], source)
        baseline = json.loads(json.dumps(self.module['DEMO']))
        for record in baseline['sentences'][0]['annotations']:
            self.assertTrue(record.pop('preview'))
        self.assertEqual(baseline, ref['DEMO'])
        expected = ref['resolve_items'](ref['DEMO'], source)
        self.assertEqual(core.parse_annotation(source, raw)['items'], expected)
        annotation = (PROMPT_ROOT / 'annotation.txt').read_text(encoding='utf-8-sig')
        explanation = (PROMPT_ROOT / 'explanation.txt').read_text(encoding='utf-8-sig')
        # 唯一有意的差异：标注输出预算从 5.4.3 的 8192 放宽，避免长文被截断。
        payload = core.build_payload(source, annotation, 'deepseek-chat')
        self.assertTrue(payload.pop('stream'))
        self.assertEqual(payload.pop('max_tokens'), core.ANNOTATION_MAX_TOKENS)
        reference = ref['build_payload'](source, annotation, 'deepseek-chat')
        self.assertFalse(reference.pop('stream'))
        self.assertEqual(reference.pop('max_tokens'), 8192)
        self.assertEqual(payload, reference)
        for item in expected:
            self.assertEqual(core.build_explanation_payload(source, item, explanation, 'deepseek-chat'),
                             ref['build_explanation_payload'](source, item, explanation, 'deepseek-chat'))
        for text in (raw, '```json\n' + raw + '\n```', raw[:-2], '{"sentences": [}'): 
            actual, locations, warnings = core.decode_best_effort(text)
            value, positions, issues = ref['decode_best_effort'](text)
            self.assertEqual(actual, value)
            self.assertEqual(locations, positions)
            self.assertEqual([str(x) for x in warnings], [str(x) for x in issues])

    def test_offline_render_and_selection(self):
        w = self.window
        self.assertEqual(w.key.echoMode(), w.key.EchoMode.Password)
        self.assertTrue(w.prompt.toPlainText().strip())
        self.assertTrue(w.detail_prompt.toPlainText().strip())
        w.demo()
        self.assertEqual(len(w.items), 6)
        self.assertEqual(w.tree.topLevelItemCount(), 6)
        for number in range(6):
            w.select_item(number)
            w.highlight_item_json(number)
            self.app.processEvents()
        w.show_subtitle()
        self.app.processEvents()
        self.assertFalse(w.grab().isNull())
        self.assertFalse(w.subtitle.grab().isNull())
        w.apply_result('{"sentences": [}', w.source, 'invalid JSON')
        self.app.processEvents()
        self.assertGreater(w.error_tree.topLevelItemCount(), 0)
        w.demo()
        self.assertEqual(len(w.items), 6)
        # The text layout must not shadow QWidget.layout().
        self.assertIsNone(w.subtitle.view.layout())

    def test_hover_lift_animation_completes_and_resets(self):
        w = self.window
        w.demo()
        view = w.subtitle.view
        view.focus(0)
        deadline = time.monotonic() + 1
        while view.timer.isActive() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.01)
        self.assertEqual(view.lift, 1.0)
        self.assertFalse(view.timer.isActive())
        view.focus(None)
        self.assertEqual(view.lift, 0)
        self.assertIsNone(view.hovered)

    def test_outline_text_changes_at_fractional_vertical_positions(self):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QImage, QPainter
        view = self.window.subtitle.view
        view.set_content('be', [])
        images = []
        cached = view.glyph_outlines
        for shift in (0, .2, .4, .6, .8, 1):
            image = QImage(1100, 100, QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.Antialiasing)
            view._draw_text_outlines(painter, QPointF(0, 30-shift))
            painter.end()
            images.append(bytes(image.constBits()))
        self.assertEqual(len(set(images)), 6)
        self.assertIs(view.glyph_outlines, cached)
        view.set_font_size(20)
        self.assertIsNot(view.glyph_outlines, cached)

    def test_outline_formats_and_out_cubic_animation(self):
        from PySide6.QtGui import QColor
        from ia_learning_core.view import PALETTE
        self.window.demo()
        view = self.window.subtitle.view
        self.assertTrue(any(color == QColor(*PALETTE['word']) for _, color in view.glyph_outlines))
        view.focus(0)
        view.started = 100
        with patch('ia_learning_core.view.time.monotonic', return_value=100.064):
            view.animate()
        self.assertAlmostEqual(view.lift, view.lift_curve.valueForProgress(.5))
        self.assertAlmostEqual(view.lift, .875)
        view.focus(None)

    def test_hover_configuration_is_validated_and_snapshotted(self):
        from PySide6.QtCore import QEasingCurve
        from ia_learning_core.view import HoverAnimationConfig
        view = self.window.subtitle.view
        self.window.demo()
        view.set_hover_animation(HoverAnimationConfig(3, 1000, QEasingCurve.Linear))
        view.focus(0)
        view.started = 100
        view.set_hover_animation(HoverAnimationConfig(7, 0))
        with patch('ia_learning_core.view.time.monotonic', return_value=100.5):
            view.animate()
        self.assertEqual(view.lift, 1.5)
        view.focus(None)
        view.focus(0)
        self.assertEqual(view.lift, 7)
        self.assertFalse(view.timer.isActive())
        view.focus(None)
        view.set_hover_animation(HoverAnimationConfig(0, 1000))
        view.focus(0)
        self.assertEqual(view.lift, 0)
        self.assertFalse(view.timer.isActive())
        for value in (-1, float('nan'), float('inf'), True):
            with self.assertRaises(ValueError):
                HoverAnimationConfig(height_px=value)
            with self.assertRaises(ValueError):
                HoverAnimationConfig(duration_ms=value)

    def test_culled_outlines_match_full_drawing(self):
        from PySide6.QtCore import QPointF, QRectF, Qt
        from PySide6.QtGui import QImage, QPainter
        view = self.window.subtitle.view
        view.resize(420, 240)
        view.set_content(('office italic café 中文 words and letters. ' * 150), [])
        class CountingPainter(QPainter):
            count = 0
            def fillPath(self, path, brush):
                self.count += 1
                super().fillPath(path, brush)
        for dpr in (1, 1.5, 2):
            for offset in (0, -105.4, -340.8):
                results = []
                for optimized in (False, True):
                    image = QImage(int(420*dpr), int(240*dpr), QImage.Format_ARGB32_Premultiplied)
                    image.setDevicePixelRatio(dpr)
                    image.fill(Qt.transparent)
                    painter = CountingPainter(image)
                    painter.setRenderHint(QPainter.Antialiasing)
                    painter.setClipRect(QRectF(25, 35, 340, 140))
                    origin = QPointF(31, offset)
                    if optimized:
                        view._draw_text_outlines(painter, origin)
                        self.assertLess(painter.count, len(view.glyph_outlines)//2)
                    else:
                        painter.translate(origin)
                        for outline, color in view.glyph_outlines:
                            painter.fillPath(outline, color)
                    painter.end()
                    results.append(bytes(image.constBits()))
                self.assertEqual(*results)

    def test_hover_damage_covers_old_and_new_positions(self):
        from PySide6.QtCore import QRectF
        self.window.demo()
        view = self.window.subtitle.view
        view.focus(0)
        view.lift = 20.5
        damage = QRectF(view._hover_damage(1.25))
        for rect in view.rects[0]:
            bounds = view.displayed_rect(rect).adjusted(-4, -4, 4, 4)
            self.assertTrue(damage.contains(bounds.translated(0, -1.25)))
            self.assertTrue(damage.contains(bounds.translated(0, -20.5)))
        view.focus(None)

    def test_subtitle_first_content_uses_window_width(self):
        subtitle = self.module['SubtitleWindow']()
        self.addCleanup(subtitle.close)
        self.assertEqual(subtitle.view.width(), 980)
        subtitle.set_content('A short sentence.', [])
        self.assertEqual((subtitle.width(), subtitle.height()), (980, 180))
        subtitle.show()
        self.app.processEvents()
        self.assertEqual((subtitle.width(), subtitle.height()), (980, 180))

    def test_blank_drag_moves_shell_without_screen_clamping(self):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        subtitle = self.window.subtitle
        subtitle.show()
        self.app.processEvents()
        start = QPointF(subtitle.pos()) + QPointF(10, 10)
        target = QPointF(-30, -20)
        press = QMouseEvent(QEvent.MouseButtonPress, QPointF(10, 10), start,
                            Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        move = QMouseEvent(QEvent.MouseMove, QPointF(10, 10), target + QPointF(10, 10),
                           Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
        release = QMouseEvent(QEvent.MouseButtonRelease, QPointF(10, 10), target + QPointF(10, 10),
                              Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
        self.app.sendEvent(subtitle.view, press)
        with patch.object(subtitle, 'move', wraps=subtitle.move) as move_shell:
            self.app.sendEvent(subtitle.view, move)
            move_shell.assert_called_once_with(target.toPoint())
        self.app.sendEvent(subtitle.view, release)
        self.assertIsNone(subtitle.drag_origin)
        self.assertFalse(subtitle.view._blank_pressed)

    def test_subtitle_layout_and_utf16_selection(self):
        w, subtitle = self.window, self.window.subtitle
        w.demo()
        self.app.processEvents()
        self.assertTrue(subtitle.preview.isHidden())
        self.assertEqual(subtitle.view.height(), subtitle.height())
        self.assertGreaterEqual(subtitle.height(), subtitle.view.preferred_height())
        w.learning.hover_item(0)
        self.app.processEvents()
        self.assertFalse(subtitle.preview.isHidden())
        self.assertEqual(subtitle.view.height(), subtitle.height())
        self.assertTrue(subtitle.preview.body.text().strip())
        # Characters outside the BMP take two UTF-16 units in Qt; selections must still match Python indices.
        text = '前😀后 {"a": "😀x"}'
        w.raw.setPlainText(text)
        start = text.index('x')
        self.module['select_range'](w.raw, start, start + 1)
        self.assertEqual(w.raw.textCursor().selectedText(), 'x')

    def test_layer_colors_clickable_preview_and_double_click(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from ia_learning_core.view import PALETTE
        w, s = self.window, self.window.subtitle
        w.demo()
        self.app.processEvents()
        size = s.size()
        with patch.object(w.core, 'transport') as transport:
            for n in (0, 1, 2):
                s.dismiss()
                w.learning.hover_item(n)
                self.assertTrue(s.preview.isVisible())
                self.assertFalse(s.preview.windowFlags() & Qt.WindowTransparentForInput)
                self.assertFalse(s.preview.testAttribute(Qt.WA_TransparentForMouseEvents))
                self.assertTrue(s.preview.windowFlags() & Qt.WindowDoesNotAcceptFocus)
                rgb = PALETTE[w.items[n]['category']][:3]
                self.assertEqual(s.preview.accent.getRgb()[:3], rgb)
                origin = s.preview.geometry()
                QTest.mouseClick(s.preview, Qt.LeftButton, pos=s.preview.rect().center())
                self.assertTrue(s.preview.isHidden())
                self.assertTrue(s.detail.isVisible())
                self.assertFalse(s.detail.windowFlags() & Qt.WindowTransparentForInput)
                self.assertEqual(s.detail.accent.getRgb()[:3], rgb)
                self.assertIn('例句', s.detail.log.toPlainText())
                self.assertNotIn('<', s.detail.title.text())
                if n == 0:
                    self.assertIn('部分倒装', s.detail.title.text())
                    self.assertIn('本句规则', s.detail.log.toPlainText())
                    self.assertNotIn('同类扩展', s.detail.log.toPlainText())
                elif n == 1:
                    self.assertEqual(s.detail.title.text(), 'call … into question')
                    self.assertNotIn('核心词', s.detail.log.toPlainText())
                self.assertEqual(s.size(), size)
                self.assertTrue(s.panel.isHidden())
                self.assertIsNone(s.detail.findChild(QLineEdit))
                self.assertTrue(s.detail.windowFlags() & Qt.WindowDoesNotAcceptFocus)
                self.assertEqual(s.detail.slide.startValue(), origin)
                s.detail.slide.setCurrentTime(s.detail.slide.duration())
                self.assertGreater(s.detail.height(), origin.height())
                self.assertFalse(s.detail.grab().isNull())
            s.dismiss()
            point = s.view.displayed_rect(s.view.rects[2][0]).center().toPoint()
            QTest.mouseClick(s.view, Qt.LeftButton, pos=point)
            self.assertEqual(s.current, 2)
            self.assertTrue(s.detail.isVisible())
            self.assertTrue(s.panel.isHidden())
            QTest.mouseDClick(s.view, Qt.LeftButton, pos=point)
            self.assertTrue(s.panel.input.isVisible())
            QTest.mouseClick(s.view, Qt.LeftButton, pos=s.view.rect().topLeft())
            self.assertTrue(s.panel.isHidden())
            QTest.mouseDClick(s.view, Qt.LeftButton, pos=point)
            self.assertTrue(s.panel.input.isVisible())
            s.close()
            self.assertTrue(s.panel.isHidden())
            transport.assert_not_called()

    def test_card_edge_placement_and_offline_reapply(self):
        from PySide6.QtCore import QRect
        w, s = self.window, self.window.subtitle
        w.demo()
        w.apply_json()
        self.assertTrue(w.offline)
        with patch('ia_learning_core.explanations.available', return_value=QRect(0, 0, 1920, 1080)) as screen:
            s.move(160, 0)
            w.learning.hover_item(2)
            self.assertTrue(screen.return_value.contains(s.preview.geometry()))
            self.assertGreater(s.preview.y(), s.anchor().bottom())
            w.select_item(2)
            s.detail.slide.setCurrentTime(s.detail.slide.duration())
            self.assertGreater(s.detail.y(), s.anchor().bottom())
            self.assertLessEqual(abs(s.detail.geometry().center().x() - s.anchor().center().x()), 1)
            self.assertFalse(s.panel.isVisible())
            w.select_item(2)
            s.panel.slide.setCurrentTime(s.panel.slide.duration())
            self.assertGreater(s.panel.x(), s.frameGeometry().right())
            for area, x, y in [(QRect(0, 0, 1920, 1080), 900, 850),
                               (QRect(-1366, 0, 1366, 768), -1300, 560)]:
                screen.return_value = area
                s.move(x, y)
                self.app.processEvents()
                self.assertTrue(area.contains(s.panel.geometry()))
                self.assertFalse(s.panel.geometry().intersects(s.frameGeometry()))
            s.panel.close()
            self.assertIsNone(s.current)

    def test_discussion_history_retry_and_cache(self):
        w, s = self.window, self.window.subtitle
        calls = []
        def transport(key, payload):
            calls.append((key, payload))
            if len(calls) == 2:
                raise ValueError('失败 ' + key)
            answer = '**重点** 学习' if len(calls) == 1 else '回答 ' + str(len(calls))
            return json.dumps({'choices': [{'message': {'content': json.dumps({'explanation': answer}) if len(calls) == 1 else answer}}]})
        w.core.transport = transport
        w.apply_result(json.dumps(self.module['DEMO']), self.module['SAMPLE'], 'test')
        w.select_item(2)
        w.select_item(2)
        self.assertTrue(s.preview.isHidden())
        self.wait_until(lambda: s.panel.send.isEnabled())
        self.assertIn('重点', s.panel.log.toPlainText())
        self.assertNotIn('**', s.panel.log.toPlainText())
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0][1]['stream'])
        self.assertEqual(json.loads(calls[0][1]['messages'][1]['content'])['annotation'], w.items[2]['annotation'])
        w.key.setText('next-key')
        s.panel.input.setText('再举个例子')
        s.panel.send.click()
        self.wait_until(lambda: '失败' in s.panel.status.text())
        self.assertNotIn('next-key', s.panel.status.text())
        self.assertEqual(s.panel.input.text(), '再举个例子')
        s.panel.send.click()
        self.wait_until(lambda: '回答 3' in s.panel.log.toPlainText())
        s.panel.input.setText('翻译一下')
        s.panel.input.returnPressed.emit()
        self.wait_until(lambda: '回答 4' in s.panel.log.toPlainText())
        key, payload = calls[-1]
        self.assertEqual(key, 'next-key')
        self.assertNotIn(key, str(w.request_history))
        self.assertEqual(payload['messages'][-3]['content'], '再举个例子')
        self.assertEqual(payload['messages'][-2]['content'], '回答 3')
        self.assertEqual(payload['messages'][-1]['content'], '翻译一下')
        s.dismiss()
        w.select_item(2, double=True)
        self.assertIn('回答 4', s.panel.log.toPlainText())
        self.assertEqual(len(calls), 4)
        w.demo()
        self.assertFalse(w.chats)
        self.assertTrue(s.panel.isHidden())

    def test_late_replies_cannot_replace_another_panel(self):
        w, s = self.window, self.window.subtitle
        w.apply_result(json.dumps(self.module['DEMO']), self.module['SAMPLE'], 'test')
        with patch.object(w.core, '_launch') as launch:
            w.learning.hover_item(2)
            launch.assert_not_called()
            w.select_item(2)
            old = launch.call_args.args[1]
            w.select_item(3, double=True)
            current = launch.call_args.args[1]
            for token, text in [(current, '当前详解'), (old, '旧详解')]:
                w.core._events.put(dict(kind='discussion', token=token, success=True, data=text))
            w.poll()
            self.assertEqual(s.panel.log.toPlainText(), '当前详解')
            self.assertTrue(s.preview.isHidden())
            w.select_item(2, double=True)
            self.assertEqual(s.panel.log.toPlainText(), '旧详解')
            self.assertEqual(launch.call_count, 2)

    def test_streamed_detail_followup_retry_and_draft(self):
        w, s = self.window, self.window.subtitle
        w.apply_result(json.dumps(self.module['DEMO']), self.module['SAMPLE'], 'test')
        with patch.object(w.core, '_launch') as launch:
            w.select_item(3, double=True)
            _, token, _, payload = launch.call_args.args
            self.assertIn(core.format_request(payload), w.detail_preview.toPlainText())
            self.assertIn('可数', s.panel.meta.text())
            chat = w.chats[token]

            def publish(text, partial=True, success=True):
                w.core._events.put(dict(kind='discussion', token=token, data=text, success=success, partial=partial))
                w.poll()

            publish('**读音** /əˈsʌmpʃən/')
            self.assertEqual(s.panel.log.toPlainText(), '读音 /əˈsʌmpʃən/')
            self.assertFalse(s.panel.send.isEnabled())
            self.assertTrue(chat.pending)
            self.assertFalse(chat.answer)
            s.dismiss()
            w.learning.hover_item(1)
            publish('**读音** /əˈsʌmpʃən/\n\n**用法** make an assumption')
            self.assertTrue(s.panel.isHidden())
            self.assertEqual(s.preview.body.text(), '质疑')
            w.select_item(3, double=True)
            self.assertIn('make an assumption', s.panel.log.toPlainText())
            self.assertEqual(launch.call_count, 1)
            publish('**释义** a belief — 假设', partial=False)
            self.assertTrue(s.panel.input.isEnabled())
            self.assertEqual(chat.answer, '**释义** a belief — 假设')
            s.panel.input.setText('不可数义呢？')
            s.dismiss()
            w.select_item(2, double=True)
            self.assertEqual(s.panel.input.text(), '')
            s.dismiss()
            w.select_item(3, double=True)
            self.assertEqual(s.panel.input.text(), '不可数义呢？')
            s.panel.send.click()
            publish('**用法** the assumption')
            publish('**用法** the assumption of')
            self.assertIn('the assumption of', s.panel.log.toPlainText())
            self.assertEqual(s.panel.log.toPlainText().count('不可数义呢？'), 1)
            self.assertFalse(chat.exchanges)
            publish('连接中断', partial=False, success=False)
            self.assertIn('连接中断', s.panel.status.text())
            self.assertEqual(s.panel.input.text(), '不可数义呢？')
            self.assertFalse(chat.exchanges)
            s.panel.send.click()
            self.assertNotIn('the assumption of', str(launch.call_args.args[3]['messages'][2:]))
            publish('**用法** the assumption of responsibility', partial=False)
            self.assertEqual(chat.exchanges, [('不可数义呢？', '**用法** the assumption of responsibility')])
            self.assertEqual(s.panel.log.toPlainText().count('the assumption'), 1)
            self.assertIn('释义 a belief', s.panel.log.toPlainText())

    def test_streamed_card_updates_columns_then_transfers_to_chat_without_rebilling(self):
        from PySide6.QtCore import QRect
        w, s = self.window, self.window.subtitle
        w.apply_result(json.dumps(self.module['DEMO']), self.module['SAMPLE'], 'test')
        detail = self.module['DEMO_DETAILS'][2]
        with patch.object(w.core, '_launch') as launch, patch(
            'ia_learning_core.explanations.available', return_value=QRect(0, 0, 1920, 1080)
        ):
            w.learning.hover_item(2)
            w.select_item(2)
            token = launch.call_args.args[1]
            self.assertIn('to hold something dear', s.detail.log.toPlainText())
            def publish(data, partial=True):
                w.core._events.put(dict(kind='discussion', token=token, partial=partial, success=True, data=data))
                w.poll()
                s.detail.slide.setCurrentTime(s.detail.slide.duration())
                self.app.processEvents()
            incoming = {'sense': {'zh': '珍爱'}}
            publish(incoming)
            self.assertIn('珍爱', s.detail.log.toPlainText())
            self.assertIn('to hold something dear', s.detail.log.toPlainText())
            self.assertNotIn('en', incoming['sense'])
            for count in (1, 2):
                publish({'sense': dict(detail['sense'], examples=detail['sense']['examples'][:count])})
                self.assertEqual(s.detail.log.toPlainText().count('本句义'), 1)
                self.assertEqual(s.detail.log.toPlainText().count('例句'), 1)
                self.assertFalse(s.panel.input.isVisible())
                self.assertFalse(s.detail.geometry().intersects(s.anchor()))
            publish(detail, partial=False)
            from PySide6.QtWidgets import QScrollBar
            self.assertFalse(s.detail.findChildren(QScrollBar))
            self.assertLessEqual(s.detail.log.doc.size().height(), s.detail.log.height())
            self.assertIn(detail['sense']['examples'][-1]['zh'], s.detail.log.toPlainText())
            self.assertNotIn('to hold something dear', s.detail.log.toPlainText())
            w.select_item(2)
            self.assertEqual(launch.call_count, 1)
            self.assertTrue(s.detail.isHidden())
            self.assertTrue(s.panel.input.isVisible())
            self.assertNotIn('特色义', s.panel.log.toPlainText())

    def test_detail_reflows_at_screen_edges_and_on_narrow_displays(self):
        from PySide6.QtCore import QRect
        w, s = self.window, self.window.subtitle
        w.demo()
        with patch('ia_learning_core.explanations.available', return_value=QRect(0, 0, 1920, 1080)) as screen:
            w.select_item(1)
            for area, anchor, wide in (
                (QRect(-1280, 0, 1280, 720), QRect(-1250, 478, 80, 24), True),
                (QRect(0, 0, 460, 720), QRect(370, 5, 80, 24), False),
                (QRect(0, 0, 1280, 720), QRect(1190, 478, 80, 24), True),
            ):
                screen.return_value = area
                s.detail.place(anchor)
                self.assertEqual(s.detail.log.wide, wide)
                self.assertTrue(area.contains(s.detail.geometry()))
                self.assertFalse(anchor.intersects(s.detail.geometry()))
                self.assertEqual(s.detail.log.toPlainText().count('核心词'), 0)
                self.assertEqual(s.detail.log.toPlainText().count('例句'), 1)

    def test_detail_only_retry_cannot_submit_a_followup_or_replace_chat_draft(self):
        w, s = self.window, self.window.subtitle
        w.apply_result(json.dumps(self.module['DEMO']), self.module['SAMPLE'], 'test')
        with patch.object(w.core, '_launch') as launch:
            w.select_item(2)
            token = launch.call_args.args[1]
            w.core._events.put(dict(kind='discussion', token=token, success=False, data='连接中断'))
            w.poll()
            self.assertTrue(s.detail.retry.isVisible())
            self.assertFalse(s.panel.input.isVisible())
            s.detail.retry.click()
            self.assertEqual(launch.call_count, 2)
            w.core._events.put(dict(kind='discussion', token=token, success=True, data='详解已完成'))
            w.poll()
            self.assertFalse(s.detail.retry.isVisible())
            w.ask('意外发送')
            self.assertEqual(launch.call_count, 2)
            w.select_item(2)
            s.panel.input.setText('追问草稿')
            s.dismiss()
            w.select_item(3)
            s.dismiss()
            w.select_item(3, double=True)
            self.assertEqual(s.panel.input.text(), '')
            w.select_item(2, double=True)
            self.assertEqual(s.panel.input.text(), '追问草稿')

    def test_structured_detail_preserves_draft_and_becomes_followup_context(self):
        w, s = self.window, self.window.subtitle
        w.apply_result(json.dumps(self.module['DEMO']), self.module['SAMPLE'], 'test')
        detail = self.module['DEMO_DETAILS'][2]
        question = '这个动词可以接动名词吗？'
        with patch.object(w.core, '_launch') as launch:
            w.learning.hover_item(2)
            launch.assert_not_called()
            w.select_item(2)
            token = launch.call_args.args[1]
            self.assertFalse(s.panel.input.isVisible())
            self.assertTrue(s.detail.isVisible())
            self.assertFalse(s.panel.input.isVisible())
            self.assertIsNone(s.detail.findChild(QLineEdit))
            w.select_item(2)
            self.assertTrue(s.detail.isHidden())
            self.assertTrue(s.panel.input.isVisible())
            self.assertFalse(s.panel.send.isEnabled())
            s.panel.input.setText(question)
            w.core._events.put(dict(kind='discussion', token=token, partial=True, success=True,
                                    data={'sense': {'zh': '珍视'}}))
            w.poll()
            self.assertIn('珍视', s.panel.log.toPlainText())
            self.assertEqual(s.panel.input.text(), question)
            s.dismiss()
            w.core._events.put(dict(kind='discussion', token=token, success=True, data=detail))
            w.poll()
            self.assertFalse(s.panel.isVisible())
            w.select_item(2, double=True)
            self.assertEqual(launch.call_count, 1)
            self.assertEqual(s.panel.input.text(), question)
            entry = s.panel.log.toPlainText()
            for label in ('本句义', '搭配', '例句'):
                self.assertIn(label, entry)
            self.assertNotIn('"senses"', entry)
            s.panel.send.click()
            self.assertEqual(launch.call_count, 2)
            messages = launch.call_args.args[3]['messages']
            self.assertEqual(json.loads(messages[2]['content']), detail)
            self.assertEqual(messages[-1], {'role': 'user', 'content': question})
            self.assertIn(question, s.panel.log.toPlainText())
            self.assertTrue(s.panel.log.toPlainText().startswith(entry))

    def test_first_answer_stream_keeps_read_position_and_selection(self):
        from PySide6.QtGui import QTextCursor
        w, s = self.window, self.window.subtitle
        w.apply_result(json.dumps(self.module['DEMO']), self.module['SAMPLE'], 'test')
        with patch.object(w.core, '_launch') as launch:
            w.select_item(3, double=True)
            token = launch.call_args.args[1]
        s.panel.slide.setCurrentTime(s.panel.slide.duration())
        self.app.processEvents()
        log = s.panel.log
        content = 'assumption\n\n' + ('**用法** make an assumption\n\n' * 50)
        for step, partial in enumerate((True, True, False)):
            w.core._events.put(dict(kind='discussion', token=token, success=True, partial=partial,
                                    data=content + 'Example ' + str(step)))
            w.poll()
            self.app.processEvents()
            bar = log.verticalScrollBar()
            self.assertGreater(bar.maximum(), 120)
            if not step:
                self.assertEqual(bar.value(), 0)
                cursor = log.textCursor()
                cursor.setPosition(0)
                cursor.setPosition(10, QTextCursor.KeepAnchor)
                log.setTextCursor(cursor)
                bar.setValue(100)
            self.assertEqual(log.textCursor().selectedText(), 'assumption')
            self.assertEqual(bar.value(), 100)

    def test_legacy_annotation_never_bills_a_separate_preview(self):
        w, s = self.window, self.window.subtitle
        old = baseline_logic()
        w.apply_result(json.dumps(old['DEMO']), old['SAMPLE'], 'test')
        with patch.object(w.core, '_launch') as launch:
            w.learning.hover_item(2)
            self.assertIn('未附速览', s.preview.body.text())
            launch.assert_not_called()
            w.select_item(2)
            self.assertEqual(launch.call_count, 1)
            self.assertEqual(launch.call_args.args[0], 'discussion')

    def publish_stream(self, count, *, drop_first=False, final=False):
        w = self.window
        sample = json.loads(json.dumps(self.module['DEMO']))
        sentence = sample['sentences'][0]
        del sentence['annotations'][count:]
        if drop_first:
            sentence['annotated'] = sentence['annotated'].replace('<#S1>', '').replace('</#S1>', '')
            del sentence['annotations'][0]
        raw = json.dumps(sample)
        document = core.parse_annotation(self.module['SAMPLE'], raw, partial=not final)
        w.core._publish_annotation(dict(kind='annotation', token=(w.core.revision,), document=document,
                                        partial=not final, success=True, elapsed=.2, data=(raw, None)))
        w.poll()
        self.app.processEvents()

    def test_streaming_preserves_selection_panel_and_reply_after_reindex(self):
        w, s = self.window, self.window.subtitle
        w.core.set_text(self.module['SAMPLE'])
        self.publish_stream(3)
        with patch.object(w.core, '_launch') as launch:
            w.select_item(2, double=True)
            token = launch.call_args.args[1]
            with patch.object(s.panel, 'hide', wraps=s.panel.hide) as hide, patch.object(s, 'raise_') as raised:
                self.publish_stream(4)
                self.publish_stream(5, drop_first=True)
                self.assertEqual(s.current, 1)
                self.assertEqual(w.preview_item.currentData(), 1)
                self.assertTrue(s.panel.isVisible())
                w.core._events.put(dict(kind='discussion', token=token, success=True, data='详解已完成'))
                w.poll()
                self.assertEqual(s.panel.log.toPlainText(), '详解已完成')
                s.panel.input.setText('追问草稿')
                self.publish_stream(6, final=True)
                self.assertEqual(s.current, 2)
                self.assertEqual(s.panel.input.text(), '追问草稿')
                hide.assert_not_called()
                raised.assert_not_called()
            self.assertEqual(launch.call_count, 1)
            s.panel.send.click()
            self.assertEqual(launch.call_args.args[1], token)
            self.assertEqual(json.loads(launch.call_args.args[3]['messages'][1]['content'])['annotation']['id'], 'W1')

    def test_pending_preview_and_detail_wait_for_metadata(self):
        w, s = self.window, self.window.subtitle
        w.core.set_text(self.module['SAMPLE'])
        self.publish_stream(1)
        with patch.object(w.core, '_launch') as launch:
            w.learning.hover_item(2)
            self.publish_stream(2)
            self.assertTrue(s.preview.isVisible())
            launch.assert_not_called()
            self.publish_stream(3)
            self.assertEqual(s.preview.body.text(), '珍视')
            self.assertIn('to hold something dear', w.explanation_preview.toPlainText())
            self.assertNotIn('cherish a belief', w.explanation_preview.toPlainText())
            self.publish_stream(4, drop_first=True)
            self.assertEqual(s.preview.body.text(), '珍视')
            self.assertEqual(s.current, 1)
            w.select_item(4, double=True)
            launch.assert_not_called()
            self.publish_stream(6)
            self.assertEqual(launch.call_count, 1)
            self.assertEqual(launch.call_args.args[0], 'discussion')
            payload = launch.call_args.args[3]
            data = json.loads(payload['messages'][1]['content'])
            self.assertEqual(data['annotation']['preview']['zh'], '谦逊')
            self.assertEqual(data['english'], self.module['SAMPLE'])
            self.assertEqual(s.current, 5)
            self.assertTrue(s.panel.isVisible())
            self.assertTrue(s.panel.input.isVisible())
            s.close()
            self.publish_stream(6, final=True)
            self.assertFalse(s.isVisible())
            self.assertFalse(s.panel.isVisible())

    def test_panel_button_opens_ai_with_or_without_selection(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        w, s = self.window, self.window.subtitle
        w.demo()
        self.app.processEvents()
        QTest.mouseClick(s.panel_button, Qt.LeftButton)
        self.assertTrue(s.panel.input.isVisible())
        self.assertIsNone(s.current)
        self.assertIs(s.panel.parentWidget(), s)
        self.assertIs(s.panel.windowHandle().transientParent(), s.windowHandle())
        self.assertTrue(s.panel.windowFlags() & Qt.WindowStaysOnTopHint)
        self.assertFalse(s.detail.isVisible())
        s.panel_button.click()
        self.assertFalse(s.panel.isVisible())
        w.select_item(2)
        self.assertFalse(s.panel_button.isChecked())
        s.panel_button.click()
        self.assertTrue(s.panel_button.isChecked())
        self.assertEqual(s.current, 2)
        self.assertIn('cherished', s.panel.log.toPlainText())
        self.assertEqual(s.panel.input.text(), '')
        s.panel.close()
        self.assertFalse(s.panel_button.isChecked())
        w.learning.hover_item(3)
        s.panel_button.click()
        self.assertEqual(s.current, 3)
        self.assertTrue(s.panel.isVisible())
        s.hide()
        self.assertTrue(s.panel.isHidden())
        self.assertFalse(s.panel_button.isChecked())

    def test_direct_ai_without_marks_and_shortcuts_never_overwrite_a_draft(self):
        from PySide6.QtWidgets import QTextBrowser
        w, s = self.window, self.window.subtitle
        w.apply_result(json.dumps({'sentences': []}), 'Hello there.', 'test')
        w.show_subtitle()
        w.followup_prompt.setPlainText('直接用中文回答')
        with patch.object(w.core, '_launch') as launch:
            s.panel_button.click()
            self.assertEqual(len(s.panel.findChildren(QTextBrowser)), 1)
            self.assertEqual(len(s.panel.suggestions), 3)
            self.assertEqual(s.panel.input.text(), '')
            launch.assert_not_called()
            s.panel.input.setText('未写完的问题')
            button = s.panel.suggestions[0]
            button.click()
            token = launch.call_args.args[1]
            payload = launch.call_args.args[3]
            self.assertNotIn('response_format', payload)
            self.assertEqual(payload['messages'][-1]['content'], button.text())
            self.assertEqual(json.loads(payload['messages'][1]['content']), {'english': 'Hello there.', 'annotation': None})
            self.assertEqual(s.panel.input.text(), '未写完的问题')
            button.click()
            self.assertEqual(launch.call_count, 1)
            w.core._events.put(dict(kind='discussion', token=token, partial=True, success=True, data='你好'))
            w.poll()
            self.assertIn('你好', s.panel.log.toPlainText())
            w.core._events.put(dict(kind='discussion', token=token, success=True, data='你好。'))
            w.poll()
            self.assertEqual(s.panel.input.text(), '未写完的问题')
            s.panel.suggestions[1].click()
            self.assertEqual(launch.call_count, 2)
            self.assertEqual(launch.call_args.args[3]['messages'][-2]['content'], '你好。')
            w.core._events.put(dict(kind='discussion', token=token, success=False, data='连接中断'))
            w.poll()
            self.assertEqual(s.panel.input.text(), '未写完的问题')
            self.assertIn('你好。', s.panel.log.toPlainText())
            s.dismiss()
            s.panel_button.click()
            self.assertEqual(s.panel.input.text(), '未写完的问题')
            self.assertIn('你好。', s.panel.log.toPlainText())

    def test_editable_detail_and_followup_prompts(self):
        w, s = self.window, self.window.subtitle
        w.apply_result(json.dumps(self.module['DEMO']), self.module['SAMPLE'], 'test')
        w.detail_prompt.setPlainText('JSON 详解草稿')
        w.followup_prompt.setPlainText('JSON 追问草稿')
        with patch.object(w.core, '_launch') as launch:
            w.select_item(2, double=True)
            first = launch.call_args.args[1]
            self.assertEqual(launch.call_args.args[3]['messages'][0]['content'], 'JSON 详解草稿')
            self.assertIn('JSON 详解草稿', w.detail_preview.toPlainText())
            w.core._events.put(dict(kind='discussion', token=first, success=True, data='详解完成'))
            w.poll()
            w.ask('问题')
            self.assertEqual(launch.call_args.args[3]['messages'][0]['content'], 'JSON 追问草稿')
            self.assertEqual(launch.call_args.args[1], first)
            w.detail_prompt.setPlainText('JSON 详解草稿二')
            s.dismiss()
            w.select_item(2, double=True)
            self.assertNotEqual(launch.call_args.args[1], first)
            self.assertEqual(launch.call_count, 3)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Cancel):
            self.assertFalse(w.close())

    def test_streaming_preview_stays_busy_until_terminal_event(self):
        w = self.window
        w.core.set_text(self.module['SAMPLE'])
        w.core.annotation_pending = True
        w.set_busy(True)
        token = (w.core.revision,)
        raw = json.dumps(self.module['DEMO'])
        def publish(event):
            text, reason = event['data']
            event['document'] = core.parse_annotation(w.core.document['source'], text, partial=bool(event.get('partial')))
            event['finish_reason'] = reason
            w.core._publish_annotation(event)
        publish({'kind': 'annotation', 'token': token, 'success': True,
                            'partial': True, 'data': (raw[:raw.index(', "annotations"')], None), 'elapsed': .1})
        w.poll()
        self.assertTrue(w.busy)
        self.assertTrue(w.core.annotation_pending)
        self.assertEqual(len(w.items), 6)
        self.assertIn('流式标注中', w.status.text())
        with patch.object(w, 'render', wraps=w.render) as render:
            with patch.object(w.subtitle.view, 'relayout', wraps=w.subtitle.view.relayout) as layout:
                w.show_document(dict(w.core.document, raw=w.core.document['raw'] + ' '))
                render.assert_not_called()
                layout.assert_not_called()
        publish({'kind': 'annotation', 'token': token, 'success': True,
                            'data': (raw, 'stop'), 'elapsed': .2})
        w.poll()
        self.assertFalse(w.busy)
        self.assertFalse(w.core.annotation_pending)
        self.assertEqual(len(w.items), 6)

    def test_mock_annotation_explanation_cache_and_failure(self):
        w = self.window
        calls = []
        def transport(key, payload):
            calls.append(payload)
            user = json.loads(payload['messages'][1]['content'])
            content = {'explanation': 'Mock explanation'} if 'annotation' in user else self.module['DEMO']
            return json.dumps({'choices': [{'message': {'content': json.dumps(content)}, 'finish_reason': 'stop'}]})
        w.core.transport = transport
        self.config_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.config_dir.cleanup)
        config = Path(self.config_dir.name) / 'deepseek_api_key.json'
        config.write_text(json.dumps({'api_key': 'test-key'}), encoding='utf-8')
        w.core.config_path = config
        w.key.setText('test-key')
        w.english.setPlainText(self.module['SAMPLE'])
        w.submit()
        self.wait_until(lambda: not w.busy)
        self.assertEqual(len(w.items), 6)
        w.learning.hover_item(0)
        self.assertIn('助动词或情态动词移到主语前', w.details.text())
        self.assertEqual(len(calls), 1)
        w.subtitle.dismiss()
        w.learning.hover_item(0)
        self.app.processEvents()
        self.assertIn('助动词或情态动词移到主语前', w.subtitle.preview.body.text())
        self.assertEqual(len(calls), 1)
        w.select_item(0)
        self.wait_until(lambda: 'Mock explanation' in w.subtitle.detail.log.toPlainText())
        w.subtitle.dismiss()
        w.select_item(0, double=True)
        self.assertEqual(w.subtitle.panel.log.toPlainText(), 'Mock explanation')
        self.assertEqual(len(calls), 2)
        def failure(key, payload):
            raise ValueError('failure test-key')
        w.core.transport = failure
        w.submit()
        self.wait_until(lambda: not w.busy)
        self.assertNotIn('test-key', w.status.text())
        self.assertIn('failure', w.status.text())

    def test_truncated_annotation_asks_for_shorter_text(self):
        w = self.window
        body = {'choices': [{'message': {'content': json.dumps(self.module['DEMO'])}, 'finish_reason': 'length'}]}
        w.core.transport = lambda key, payload: json.dumps(body)
        w.key.setText('test-key')
        w.english.setPlainText(self.module['SAMPLE'])
        w.submit()
        self.wait_until(lambda: not w.busy)
        self.assertIn('token 上限', w.status.text())

    def test_ui_key_overrides_config_for_both_requests(self):
        w = self.window
        keys = []
        def transport(key, payload):
            keys.append(key)
            user = json.loads(payload['messages'][1]['content'])
            content = {'explanation': 'Override explanation'} if 'annotation' in user else self.module['DEMO']
            return json.dumps({'choices': [{'message': {'content': json.dumps(content)}, 'finish_reason': 'stop'}]})
        w.core.transport = transport
        w.key.setText(' ui-test-key ')
        w.english.setPlainText(self.module['SAMPLE'])
        with patch.object(core, 'load_deepseek_api_key', side_effect=AssertionError('Override must not read config')):
            w.submit()
            self.wait_until(lambda: not w.busy)
            w.learning.hover_item(0)
            self.assertEqual(keys, ['ui-test-key'])
            w.select_item(0)
            self.wait_until(lambda: 'Override explanation' in w.subtitle.detail.log.toPlainText())
        self.assertEqual(keys, ['ui-test-key', 'ui-test-key'])

    def test_key_startup_mask_and_no_fallback(self):
        w = self.window
        self.assertEqual(w.key.text(), 'startup-test-key-1234')
        self.assertEqual(w.key.echoMode(), QLineEdit.Password)
        w.key.setText('short')
        self.assertNotEqual(w.key.displayText(), 'short')
        w.key.clear()
        w.english.setPlainText(self.module['SAMPLE'])
        with patch.object(core, 'load_deepseek_api_key', side_effect=AssertionError('No reload')):
            with patch.object(w.core, 'transport') as transport:
                w.submit()
                self.assertFalse(w.busy)
                self.assertIn('请在本地配置文件中填写 API Key', w.status.text())
                w.apply_result(json.dumps(self.module['DEMO']), self.module['SAMPLE'], 'test')
                w.learning.hover_item(0)
                self.assertIn('助动词或情态动词移到主语前', w.details.text())
                w.select_item(0)
                self.assertIn('请在本地配置文件中填写 API Key', w.subtitle.detail.status.text())
                transport.assert_not_called()

    def test_key_is_read_only_even_when_visible(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        edit = self.window.key
        for _ in range(2):
            self.assertTrue(edit.isReadOnly())
            edit.selectAll()
            QTest.keyClicks(edit, 'blocked')
            QTest.keyClick(edit, Qt.Key_Delete)
            self.assertEqual(edit.text(), 'startup-test-key-1234')
            edit.visibility_button.click()
        self.assertFalse(self.key_path.exists())

    def test_key_clear_focus_loss_and_close_never_write_configuration(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        for content in (b'{"api_key":"sample-key","other":42}', b'{', None):
            with self.subTest(content=content):
                self.key_path.unlink(missing_ok=True)
                if content is not None:
                    self.key_path.write_bytes(content)
                edit = type(self.window.key)()
                edit.show()
                edit.setFocus()
                self.app.processEvents()
                self.assertEqual(edit.text(), 'sample-key' if content and content.endswith(b'}') else '')
                edit.visibility_button.click()
                edit.setText('replacement')
                edit.clear()
                QTest.keyClick(edit, Qt.Key_Return)
                edit.clearFocus()
                edit.visibility_button.click()
                edit.close()
                self.app.processEvents()
                if content is None:
                    self.assertFalse(self.key_path.exists())
                else:
                    self.assertEqual(self.key_path.read_bytes(), content)

    def test_key_visibility_toggle_preserves_selection(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        edit = self.window.key
        secret = 'abcdefgh1234567890wxyz'
        edit.setText(secret)
        edit.setSelection(8, 4)
        self.assertEqual(edit.echoMode(), QLineEdit.Password)
        QTest.mouseClick(edit.visibility_button, Qt.LeftButton)
        self.assertEqual(edit.echoMode(), QLineEdit.Normal)
        self.assertEqual(edit.displayText(), secret)
        self.assertEqual(edit.selectedText(), '1234')
        self.assertEqual(edit.visibility_button.text(), '隐藏')
        QTest.mouseClick(edit.visibility_button, Qt.LeftButton)
        self.assertEqual(edit.echoMode(), QLineEdit.Password)
        self.assertEqual(edit.selectedText(), '1234')
        self.assertEqual(edit.text(), secret)
        self.assertNotEqual(edit.displayText(), secret)
        self.assertEqual(edit.visibility_button.text(), '显示')
        edit.setText('x' * 120)
        edit.setCursorPosition(60)
        QTest.mouseClick(edit.visibility_button, Qt.LeftButton)
        self.assertEqual(edit.cursorPosition(), 60)
        self.assertEqual(edit.text(), 'x' * 120)
        self.assertFalse(edit.grab().isNull())

    def test_editor_save_reload_conflict_and_cancel(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            path = Path(folder) / 'annotation.txt'
            path.write_text('original', encoding='utf-8')
            editor = self.module['PromptEditor'](path)
            editor.editor.setPlainText('edited')
            self.assertTrue(editor.has_unsaved())
            editor.save_prompt()
            self.assertEqual(path.read_text(encoding='utf-8'), 'edited')
            path.write_text('external', encoding='utf-8')
            editor.editor.setPlainText('draft')
            editor.save_prompt()
            self.assertIn('外部修改', editor.note.text())
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.Cancel):
                editor.reload_prompt()
            self.assertEqual(editor.editor.toPlainText(), 'draft')
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.Discard):
                editor.reload_prompt()
            self.assertEqual(editor.editor.toPlainText(), 'external')
            self.assertFalse(editor.has_unsaved())
            editor.close()


if __name__ == '__main__':
    unittest.main()
