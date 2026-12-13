"""Real Qt widgets and OCR signal path, with generated input and a local transport."""

from dataclasses import replace
import importlib.util
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import numpy as np

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packages'))
from ia_learning_core import core, application_version
from ia_learning_core.controller import LearningController
from ia_learning_core.subtitle import LearningWidget

spec = importlib.util.spec_from_file_location('learning_checks', ROOT / 'projects/faintocr/main.py')
ocr = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ocr
spec.loader.exec_module(ocr)
demo = runpy.run_path(str(ROOT / 'projects/faintocr-demo/main.py'))
SAMPLE = demo['SAMPLE']
SOURCE = '多行原文😀\n第二行'
RESULT = ocr.SubtitleResult('Genshin Impact', 'CHS', 'EN').with_text('OCR', SOURCE, SAMPLE, 94)


def response(content):
    return json.dumps({'choices': [{'message': {'content': json.dumps(content)}, 'finish_reason': 'stop'}]})


class LearningIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ocr.QApplication.instance() or ocr.QApplication([])
        ocr.load_system_fonts()

    def patched(self, obj, name, **kwargs):
        p = patch.object(obj, name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def setUp(self):
        key_folder = tempfile.TemporaryDirectory()
        self.addCleanup(key_folder.cleanup)
        self.key_path = Path(key_folder.name) / 'deepseek_api_key.json'
        key_env = patch.dict(os.environ, {core.CONFIG_PATH_ENV: str(self.key_path), core.API_KEY_ENV: ''})
        key_env.start()
        self.addCleanup(key_env.stop)
        self.errors = []
        self.patched(sys, 'excepthook', side_effect=lambda *args: self.errors.append(args))
        self.patched(ocr, 'RapidOCR')
        self.patched(ocr.UserConfigManager, 'load', return_value=ocr.UserConfigManager.default_config())
        self.save = self.patched(ocr.UserConfigManager, 'save')
        self.exclude = self.patched(ocr.CaptureExclusion, 'register')
        self.key = self.patched(core, 'load_deepseek_api_key', return_value='local-test-key')
        self.http = self.patched(core.urllib.request, 'urlopen', side_effect=AssertionError('Unexpected network'))
        self.patched(ocr.requests, 'get', side_effect=AssertionError('Unexpected GitLab request'))
        self.ui = ocr.FaintOCRApplication()
        self.key.assert_called_once()
        self.key.reset_mock()
        self.host = self.ui.subtitle
        self.settings = self.ui.settings
        self.adapter = self.ui.learning
        self.host.resize(1080, 400)
        self.host.show()
        self.app.processEvents()
        self.calls = []

    def tearDown(self):
        self.ui.cleanup()
        for w in (self.host, self.settings, self.ui.ball):
            w.close()
            w.deleteLater()
        self.app.processEvents()
        self.http.assert_not_called()
        self.assertFalse(self.errors, self.errors)

    def wait_for(self, predicate):
        deadline = time.monotonic() + 3
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertTrue(predicate(), (self.adapter.state, self.adapter.error, self.errors))

    def transport(self, key, payload):
        self.calls.append((key, payload))
        data = json.loads(payload['messages'][1]['content'])
        if 'response_format' not in payload:
            return json.dumps({'choices': [{'message': {'content': 'plain answer'}, 'finish_reason': 'stop'}]})
        if 'annotation' in data:
            return response({'explanation': 'context answer'})
        if data['english'] == SAMPLE:
            return response(demo['DEMO'])
        return response({'sentences': [{'source': data['english'], 'annotated': data['english'], 'annotations': []}]})

    def mode(self, mode):
        self.settings.learning_mode.setCurrentIndex(mode)
        self.assertEqual(self.adapter.mode, mode)
        if mode:
            self.adapter.controller.core.transport = self.transport
        self.app.processEvents()

    def publish(self, result=RESULT, *, allow=True, source='manual', session=None):
        self.ui.controller._on_ocr_task_completed(True, result, '', allow, source, session, None)

    def manual(self):
        self.mode(1)
        self.publish()
        self.assertEqual(self.calls, [])
        self.adapter.study_button.click()
        self.wait_for(lambda: self.adapter.state == 'ready')
        return self.adapter.widget

    def test_disabled_is_lazy_and_keeps_plain_output(self):
        self.assertEqual(self.settings.learning_mode.currentIndex(), 0)
        self.ui.auto_save = True
        with patch.object(self.ui, 'write_subtitle_to_file') as save:
            self.publish()
            save.assert_called_once_with(SOURCE + '\n' + SAMPLE)
            self.publish(allow=False)
            self.assertEqual(save.call_count, 1)
        self.assertIsNone(self.adapter.controller)
        self.assertEqual(self.host.subtitle_text, RESULT.display_text)
        self.assertFalse(self.adapter.delay.isActive())
        self.key.assert_not_called()
        self.assertFalse(self.host.grab().isNull())

    def test_capture_mode_persists_and_resets(self):
        capture = self.ui.controller.capture
        combo = self.settings.capture_mode
        self.assertEqual(capture.mode, 'always')
        for mode in ('ocr', 'off', 'always', 'ocr'):
            combo.setCurrentIndex(combo.findData(mode))
            self.assertEqual(capture.mode, mode)
            config = self.ui.create_user_config_snapshot()
            self.assertEqual(ocr.UserConfigManager.validate(config)['ui']['capture_mode'], mode)
        self.ui.set_interface_language('en_US')
        self.assertEqual(combo.currentText(), 'During OCR capture')
        self.ui.set_interface_language('zh_CN')
        self.ui.restore_default_settings()
        self.assertEqual(combo.currentData(), 'always')
        self.assertEqual(capture.mode, 'always')
        for ui in ({}, {'capture_mode': 'invalid'}):
            self.assertEqual(ocr.UserConfigManager.validate({'ui': ui})['ui']['capture_mode'], 'always')

    def test_ball_menu_and_settings_share_capture_mode(self):
        ball = self.ui.ball
        combo = self.settings.capture_mode
        combo.setCurrentIndex(combo.findData('off'))

        checked = []

        def choose_mode():
            menu = self.app.activePopupWidget()
            try:
                actions = menu.actions()[0].menu().actions()
                checked.extend(a.isChecked() for a in actions)
                actions[combo.findData('ocr')].trigger()
            finally:
                menu.close()

        event = ocr.QtGui.QContextMenuEvent(
            ocr.QtGui.QContextMenuEvent.Mouse, ball.ball_rect().center().toPoint(), ocr.QPoint(50, 50)
        )
        ocr.QTimer.singleShot(0, choose_mode)
        ball.contextMenuEvent(event)
        self.assertEqual(checked, [False, False, True])
        self.assertEqual(combo.currentData(), 'ocr')
        self.assertEqual(self.ui.controller.capture.mode, 'ocr')

    def test_capture_handles_keep_learning_text_on_the_subtitle_surface(self):
        # Use real Qt handles even on offscreen CI, without calling Win32.
        self.exclude.side_effect = lambda card, _label: ocr.capture_window_id(card)
        self.host.set_controls_visible_immediate(False)
        self.mode(1)
        self.publish()
        widget = self.adapter.widget
        self.assertTrue(widget.isVisible())
        handles = {ocr.capture_window_id(self.host)}
        for card in (widget.preview, widget.detail, widget.panel):
            self.assertTrue(card.isHidden())
            self.assertIsNotNone(card.windowHandle())
            handles.add(int(card.windowHandle().winId()))
        self.assertNotIn(0, handles)
        self.assertEqual(len(handles), 4)
        for child in (widget, widget.view, self.adapter.study_button, widget.panel_button):
            self.assertIsNone(child.windowHandle(), type(child).__name__)
            self.assertFalse(child.testAttribute(Qt.WA_NativeWindow))

    def test_both_hosts_share_controller_and_english_ranges(self):
        self.publish()
        self.mode(1)
        self.assertEqual(self.adapter.state, 'manual')
        self.assertFalse(self.calls)
        self.adapter.study_button.click()
        self.wait_for(lambda: self.adapter.state == 'ready')
        standalone = demo['AnnotationWindow']()
        self.addCleanup(standalone.close)
        standalone.demo()
        w = self.adapter.widget
        self.assertIs(type(self.adapter.controller), LearningController)
        self.assertIs(type(standalone.learning), LearningController)
        self.assertIsInstance(w, LearningWidget)
        self.assertIs(type(w.view), type(standalone.subtitle.view))
        self.assertIs(type(w.panel), type(standalone.subtitle.panel))
        self.assertEqual(w.items, standalone.items)
        self.assertEqual(w.source, SAMPLE)
        self.assertEqual(w.view.source, RESULT.display_text)
        self.assertEqual(self.host.subtitle_text, RESULT.display_text)
        for visible, item in zip(w.view.items, w.items):
            self.assertEqual(
                [w.view.source[a:b] for a, b in visible['ranges']], [SAMPLE[a:b] for a, b in item['ranges']]
            )
        self.assertEqual(json.loads(self.calls[0][1]['messages'][1]['content']), {'english': SAMPLE})
        self.assertEqual(self.exclude.call_count, 3)
        self.assertEqual(application_version(), (ROOT / 'VERSION').read_text().strip())
        self.assertIn(application_version(), standalone.windowTitle())
        self.assertIn(application_version(), ocr.I18n.get('app_title'))
        self.assertFalse(self.host.grab().isNull())

    def test_saved_demo_prompt_invalidates_formal_cache_but_drafts_are_private(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'IA_PROMPT_DIR': folder}):
            standalone = demo['AnnotationWindow']()
            self.addCleanup(standalone.close)
            self.manual()
            controller = self.adapter.controller
            old = controller.settings.prompt('annotation.txt')
            updated = 'JSON updated instructions'
            standalone.prompt.setPlainText(updated)
            self.assertEqual(controller.settings.prompt('annotation.txt'), old)
            standalone.annotation_library.save_prompt()
            self.assertEqual(controller.settings.prompt('annotation.txt'), updated)
            self.publish(replace(RESULT, translated='Other.'))
            self.publish()
            self.adapter.study_button.click()
            self.wait_for(lambda: self.adapter.state == 'ready')
            self.assertEqual(len(self.calls), 2)
            self.assertEqual(self.calls[-1][1]['messages'][0]['content'], updated)

    def test_preview_detail_followup_and_read_lock(self):
        w = self.manual()
        point = w.view.displayed_rect(w.view.rects[2][0]).center().toPoint()
        QTest.mouseMove(w.view, point)
        self.assertEqual(w.preview.body.text(), '珍视')
        self.assertEqual(w.preview.english.text(), 'to hold something dear')
        self.assertIn('及物', w.preview.meta.text())
        self.assertEqual(len(self.calls), 1)
        QTest.mouseClick(w.view, Qt.LeftButton, pos=point)
        self.wait_for(lambda: w.detail.isVisible() and w.detail.log.toPlainText() == 'context answer')
        self.assertTrue(w.panel.isHidden())
        self.assertFalse(w.panel.input.isVisible())
        QTest.mouseClick(w.view, Qt.LeftButton, pos=point)
        self.assertTrue(w.detail.isHidden())
        self.assertTrue(w.panel.input.isVisible())
        self.assertEqual(len(self.calls), 2)
        self.assertIs(w.panel.parentWidget(), self.host)
        self.assertIs(w.panel.windowHandle().transientParent(), self.host.windowHandle())
        self.assertEqual(w.current, 2)
        self.assertEqual(w.panel.log.toPlainText(), 'context answer')
        w.panel.input.setText('why?')
        next_line = replace(RESULT, translated='Next sentence.')
        self.ui.auto_save = True
        with patch.object(self.ui, 'write_subtitle_to_file') as save:
            self.publish(replace(RESULT, translated='An intermediate line.'))
            self.publish(next_line)
            save.assert_called_with(next_line.display_text)
        self.assertEqual(w.panel.input.text(), 'why?')
        self.assertEqual(self.host.subtitle_text, RESULT.display_text)
        self.assertEqual(self.adapter.study_button.text(), '跟随')
        w.panel.send.click()
        self.wait_for(lambda: w.panel.input.isEnabled())
        self.assertEqual(len(self.calls), 3)
        self.assertIn('plain answer', w.panel.log.toPlainText())
        self.assertEqual(self.calls[-1][1]['messages'][-1]['content'], 'why?')
        for _, payload in self.calls:
            self.assertTrue(payload['stream'])
            data = json.loads(payload['messages'][1]['content'])
            self.assertEqual(data['english'], SAMPLE)
            if 'annotation' in data:
                self.assertEqual(data['annotation']['preview'], w.items[2]['annotation']['preview'])
                self.assertEqual(data['annotation']['source'], SAMPLE)
                self.assertEqual(data['annotation']['spans'][0]['text'], 'cherished')
        w.panel.close()
        self.wait_for(lambda: self.host.subtitle_text == next_line.display_text)
        self.assertEqual(self.adapter.state, 'manual')
        self.assertFalse(w.items)
        self.assertFalse(self.adapter.controller.chats)

    def test_auto_waits_coalesces_and_reuses_completed_results(self):
        self.mode(2)
        self.assertEqual(self.adapter.delay.interval(), 500)
        self.adapter.delay.setInterval(60)
        self.publish(replace(RESULT, translated='Only by'))
        self.assertTrue(self.adapter.delay.isActive())
        self.publish()
        timer = self.adapter.delay.timerId()
        self.publish(replace(RESULT, raw_text='OCR noise'))
        self.assertEqual(self.adapter.delay.timerId(), timer)
        self.assertEqual(self.calls, [])
        self.wait_for(lambda: self.adapter.state == 'ready')
        self.publish()
        self.assertFalse(self.adapter.delay.isActive())
        self.assertEqual(len(self.calls), 1)
        self.publish(replace(RESULT, translated='New line.'))
        self.wait_for(lambda: self.adapter.state == 'ready')
        self.publish()
        self.wait_for(lambda: self.adapter.state == 'ready')
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(self.adapter.widget.items), 6)
        self.settings.learning_model.setCurrentIndex(1)
        self.wait_for(lambda: self.adapter.state == 'ready')
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(self.calls[-1][1]['model'], self.settings.learning_model.currentText())

    def test_no_english_empty_stale_hidden_and_disabled_do_not_submit(self):
        self.mode(2)
        for line in (
            replace(RESULT, translated=''),
            replace(RESULT, target_lang='JP'),
            replace(RESULT, translated='123...'),
            replace(RESULT, generation=5),
        ):
            self.publish(line)
            self.assertFalse(self.adapter.delay.isActive())
        self.publish(source='detect', session=-1)
        self.assertFalse(self.adapter.delay.isActive())
        self.publish()
        self.publish(ocr.SubtitleResult('Star Rail', 'JP', 'EN'))
        self.assertFalse(self.adapter.delay.isActive())
        self.assertEqual(self.host.subtitle_text, '...')
        self.publish()
        self.host.hide()
        self.assertFalse(self.adapter.delay.isActive())
        self.host.show()
        self.assertTrue(self.adapter.delay.isActive())
        self.ui.set_languages('EN', 'JP')
        self.assertFalse(self.adapter.delay.isActive())
        self.publish()
        self.assertFalse(self.adapter.delay.isActive())
        self.mode(0)
        self.assertFalse(self.adapter.widget.isVisible())
        self.assertFalse(self.adapter.controller.poll_timer.isActive())
        self.key.assert_not_called()
        self.assertFalse(self.calls)

    def test_english_source_with_or_without_match(self):
        self.mode(1)
        for target in ('', '日本語訳'):
            result = ocr.SubtitleResult('Star Rail', 'EN', 'JP').with_text('OCR', SAMPLE, target, 85)
            self.publish(result, allow=False)
            if not self.adapter.widget.items:
                self.adapter.study_button.click()
                self.wait_for(lambda: self.adapter.state == 'ready')
            self.assertEqual(self.adapter.widget.view.source, result.display_text)
            self.assertEqual(self.adapter.widget.items, self.adapter.widget.view.items)
        self.assertEqual(len(self.calls), 1)

    def test_settings_layers_model_reset_and_local_key(self):
        edit = self.settings.learning_key
        self.assertEqual(edit.text(), 'local-test-key')
        self.assertTrue(edit.isReadOnly())
        edit.visibility_button.click()
        self.assertTrue(edit.isReadOnly())
        edit.selectAll()
        QTest.keyClicks(edit, 'blocked')
        edit.visibility_button.click()
        self.assertTrue(edit.isReadOnly())
        self.assertFalse(self.key_path.exists())
        w = self.manual()
        self.key.assert_not_called()
        self.assertEqual(self.calls[0][0], 'local-test-key')
        self.settings.learning_layers['word'].click()
        self.assertFalse(w.view.rects[2])
        self.assertTrue(w.view.rects[0])
        self.settings.subtitle_font_size.setValue(18)
        self.assertEqual(w.view.text_font.pointSize(), 18)
        self.ui.set_interface_language('en_US')
        self.assertEqual(self.adapter.study_button.text(), 'Study')
        self.assertEqual(self.settings.learning_mode.currentText(), 'Manual')
        self.assertIn('500 ms', self.settings.learning_hint.text())
        self.ui.set_interface_language('zh_CN')
        self.assertIn('500 毫秒', self.settings.learning_hint.text())
        self.settings.learning_model.setCurrentIndex(1)
        config = self.ui.create_user_config_snapshot()
        self.assertNotIn('local-test-key', str(config))
        self.assertEqual(ocr.UserConfigManager.validate(config)['learning'], self.settings.learning_config())
        self.ui.restore_default_settings()
        self.assertTrue(w.isHidden())
        self.assertFalse(self.adapter.study_button.isVisible())
        self.assertFalse(w.panel_button.isVisible())
        self.assertEqual(self.settings.learning_key.text(), 'local-test-key')
        self.assertEqual(self.settings.learning_config(), ocr.UserConfigManager.default_config()['learning'])
        self.assertEqual(self.adapter.mode, 0)

    def test_failure_missing_key_and_retry_leave_output_intact(self):
        self.mode(1)
        self.publish()
        self.settings.learning_key.clear()
        self.adapter.study_button.click()
        self.assertEqual(self.adapter.state, 'error')
        self.assertIn('API Key', self.adapter.status())
        self.assertEqual(self.calls, [])
        self.settings.learning_key.setText('temp-key')

        def fail(key, payload):
            raise ValueError('bad ' + key)

        self.adapter.controller.core.transport = fail
        self.adapter.study_button.click()
        self.wait_for(lambda: self.adapter.state == 'error')
        self.assertNotIn('temp-key', self.adapter.status())
        self.assertEqual(self.host.subtitle_text, RESULT.display_text)
        self.adapter.controller.core.transport = self.transport
        self.adapter.study_button.click()
        self.wait_for(lambda: self.adapter.state == 'ready')

    def test_manual_reply_survives_new_ocr_and_can_resume(self):
        self.mode(1)
        self.publish()
        session = self.adapter.controller.core
        with patch.object(session, '_launch') as launch:
            self.adapter.study_button.click()
            token = launch.call_args.args[1]
            later = replace(RESULT, translated='Another line.')
            self.publish(later)
            self.app.processEvents()
            self.assertEqual(self.host.subtitle_text, RESULT.display_text)
            session._publish_annotation(
                {
                    'kind': 'annotation',
                    'token': token,
                    'success': True,
                    'finish_reason': 'stop',
                    'document': core.parse_annotation(SAMPLE, json.dumps(demo['DEMO'])),
                }
            )
            self.adapter.controller.poll()
            self.assertEqual(len(self.adapter.widget.items), 6)
            self.assertTrue(self.adapter.study_button.isEnabled())
            self.adapter.study_button.click()
            self.assertEqual(self.host.subtitle_text, later.display_text)
            self.assertEqual(self.adapter.state, 'manual')
            self.assertEqual(launch.call_count, 1)

    def test_general_shortcut_and_draft_survive_first_automatic_annotation(self):
        self.mode(2)
        self.publish()
        widget = self.adapter.widget
        widget.panel_button.click()
        widget.panel.input.setText('我的草稿')
        widget.panel.suggestions[0].click()
        self.adapter.auto_study()
        self.wait_for(lambda: self.adapter.state == 'ready' and widget.panel.send.isEnabled())
        self.assertTrue(widget.panel.isVisible())
        self.assertIsNone(widget.current)
        self.assertEqual(widget.panel.input.text(), '我的草稿')
        self.assertIn('plain answer', widget.panel.log.toPlainText())
        self.assertEqual(len(self.calls), 2)
        [payload] = [payload for _, payload in self.calls if 'response_format' not in payload]
        self.assertEqual(payload['messages'][-1]['content'], '翻译这段英文')
        self.assertEqual(json.loads(payload['messages'][1]['content']), {'english': SAMPLE, 'annotation': None})

    def test_automatic_mode_resumes_latest_after_reading_and_does_not_rebill(self):
        self.mode(2)
        self.adapter.delay.setInterval(15)
        self.publish()
        self.wait_for(lambda: self.adapter.state == 'ready')
        self.adapter.controller.select_item(2, double=True)
        self.wait_for(lambda: self.adapter.widget.panel.send.isEnabled())
        self.publish(replace(RESULT, translated='Skipped subtitle.'))
        self.publish(replace(RESULT, translated='Latest subtitle.'))
        self.assertFalse(self.adapter.delay.isActive())
        self.assertEqual(self.adapter.widget.source, SAMPLE)
        widget = self.adapter.widget
        widget.panel.slide.setCurrentTime(widget.panel.slide.duration())
        with patch('ia_learning_core.subtitle.QCursor') as cursor:
            cursor.pos.return_value = widget.panel.geometry().center()
            widget._card_pointer.check()
            cursor.pos.return_value = widget.anchor().center()
            widget._card_pointer.check()
        self.assertTrue(widget.panel.isHidden())
        self.wait_for(lambda: self.adapter.widget.source == 'Latest subtitle.' and self.adapter.state == 'ready')
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(json.loads(self.calls[2][1]['messages'][1]['content']), {'english': 'Latest subtitle.'})

    def test_auto_drops_superseded_stream_and_does_not_cache_partial(self):
        self.mode(2)
        session = self.adapter.controller.core
        document = core.parse_annotation(SAMPLE, json.dumps(demo['DEMO']))
        with patch.object(session, '_launch') as launch:
            self.publish()
            self.adapter.auto_study()
            old = launch.call_args.args[1]
            session._publish_annotation(
                dict(kind='annotation', token=old, success=True, partial=True, document=document)
            )
            self.adapter.controller.poll()
            self.assertEqual(self.adapter.state, 'pending')
            self.assertEqual(len(self.adapter.widget.items), 6)
            self.publish(replace(RESULT, translated='Next.'))
            session._publish_annotation(dict(kind='annotation', token=old, success=True, document=document))
            self.adapter.controller.poll()
            self.assertEqual(self.adapter.widget.source, 'Next.')
            self.assertFalse(self.adapter.widget.items)
            self.publish()
            self.adapter.auto_study()
            self.assertEqual(launch.call_count, 2)

    def test_unknown_saved_modes_are_off_and_never_save_secrets(self):
        for bad in ('2', 2.5, [], None, -1, True, 3):
            config = ocr.UserConfigManager.validate({'learning': {'mode': bad, 'api_key': 'private'}})
            self.assertEqual(config['learning']['mode'], 0)
            self.assertNotIn('private', str(config))

    def test_pending_response_after_disable_does_not_reopen(self):
        self.mode(1)
        self.publish()
        session = self.adapter.controller.core
        with patch.object(session, '_launch') as launch:
            self.adapter.study_button.click()
            token = launch.call_args.args[1]
            self.mode(0)
            session._publish_annotation(
                {
                    'kind': 'annotation',
                    'token': token,
                    'success': True,
                    'document': core.parse_annotation(SAMPLE, json.dumps(demo['DEMO'])),
                }
            )
            self.adapter.controller.poll()
            self.assertFalse(self.adapter.widget.isVisible())
            self.assertEqual(self.host.subtitle_text, RESULT.display_text)
            self.assertFalse(session.document['items'])
        self.ui.cleanup()
        self.assertFalse(self.adapter.widget._card_pointer.timer.isActive())
        self.assertFalse(self.adapter.controller.poll_timer.isActive())

    def test_shutdown_drains_running_ocr_and_drops_waiting_and_late_results(self):
        controller = self.ui.controller
        manager = controller.task_manager
        image = np.zeros((100, 200, 3), dtype=np.uint8)
        started, finished = threading.Event(), threading.Event()
        results = []
        manager.task_completed.connect(lambda *args: results.append(args))

        def recognize(*args):
            started.set()
            manager.stopping.wait(3)
            finished.set()
            return 'late result'

        with patch.object(ocr.OCRWorker, 'run_rapidocr', side_effect=recognize) as infer:
            try:
                self.assertTrue(controller.request_ocr_image(image))
                self.assertTrue(started.wait(2))
                self.assertTrue(controller.request_ocr_image(image))
                self.assertEqual(len(manager.task_queue), 1)
                self.ui.cleanup()
                self.assertTrue(finished.is_set(), 'cleanup returned before OCR finished')
                self.assertFalse(controller.request_ocr_image(image))
                self.app.processEvents()
                self.assertEqual(manager.active_tasks, 0)
                self.assertFalse(manager.task_queue)
                self.assertFalse(results)
                infer.assert_called_once()
            finally:
                manager.stopping.set()
                manager.wait_for_completion()

    def test_shutdown_ignores_completion_already_queued_for_gui(self):
        manager = self.ui.controller.task_manager
        results = []
        manager.task_completed.connect(lambda *args: results.append(args))
        with patch.object(ocr.OCRWorker, 'run_rapidocr', return_value=''):
            self.assertTrue(self.ui.controller.request_ocr_image(np.zeros((100, 200, 3), dtype=np.uint8)))
            self.assertTrue(manager.wait_for_completion())
        self.assertEqual(manager.active_tasks, 1)
        self.ui.cleanup()
        self.app.processEvents()
        self.assertFalse(results)
        self.assertEqual(manager.active_tasks, 0)

    def test_worker_carries_language_and_original_output_through_matching(self):
        self.mode(1)
        matcher = ocr.TextMatcher()
        matcher.set_data({'你好': [SAMPLE]}, ['你好'], 'Genshin Impact', 'CHS', 'EN')
        worker = ocr.OCRWorker(
            dict(
                img_cv=np.zeros((100, 200, 3), dtype=np.uint8),
                text_matcher=matcher,
                source_lang='CHS',
                target_lang='EN',
                game_key='Genshin Impact',
                match_mode=1,
                similarity_threshold=80,
            )
        )
        worker.signals.finished.connect(self.ui.controller._on_ocr_task_completed)
        with patch.object(worker, 'run_rapidocr', return_value='你好'):
            worker.run()
        self.assertTrue(self.adapter.current.matched)
        self.assertEqual(self.adapter.current.raw_text, '你好')
        self.assertEqual(self.adapter.current.english, SAMPLE)
        self.assertEqual(self.host.subtitle_text, '你好\n' + SAMPLE)
        self.assertEqual(self.calls, [])


class AnnotationWorkerTests(unittest.TestCase):
    def test_only_latest_queued_request_runs_and_close_discards_waiting(self):
        for close in (False, True):
            with self.subTest(close=close):
                started = threading.Event()
                release = threading.Event()
                sources = []

                def transport(key, payload):
                    text = json.loads(payload['messages'][1]['content'])['english']
                    sources.append(text)
                    if text == 'First':
                        started.set()
                        release.wait(3)
                    return response({'sentences': []})

                session = core.LearningCore(transport=transport)
                session.annotate('First', 'JSON', 'test', key='test')
                self.assertTrue(started.wait(2))
                try:
                    session.annotate('Replaced', 'JSON', 'test', key='test')
                    session.annotate('Latest', 'JSON', 'test', key='test')
                    if close:
                        session.close()
                finally:
                    release.set()
                until = time.monotonic() + 3
                while session._annotation_running and time.monotonic() < until:
                    time.sleep(0.005)
                self.assertFalse(session._annotation_running)
                self.assertEqual(sources, ['First'] if close else ['First', 'Latest'])
                self.assertEqual(len(session.poll()), 0 if close else 1)
                session.close()
