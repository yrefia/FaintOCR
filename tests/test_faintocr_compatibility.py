"""RapidOCR 3.x adaptation checks using the real FaintOCR module."""
import importlib.util
import os
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, call, patch
import numpy as np

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('faintocr_compat_tests', ROOT / 'projects/faintocr/main.py')
faintocr = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = faintocr
SPEC.loader.exec_module(faintocr)


class CompatibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = faintocr.QApplication.instance() or faintocr.QApplication([])

    def setUp(self):
        self.worker = faintocr.OCRWorker({})
        self.image = np.zeros((200, 400, 3), dtype=np.uint8)

    def result(self, boxes, texts, scores=None):
        return types.SimpleNamespace(boxes=np.array(boxes), txts=tuple(texts),
                                     scores=tuple(scores or [.99] * len(texts)))

    def test_empty_output_is_normal(self):
        for result in (types.SimpleNamespace(boxes=None, txts=None, scores=None),
                       self.result([], [])):
            self.assertIsNone(self.worker.run_rapidocr(lambda _: result, self.image, 'Genshin Impact', 'CHS', 0))

    def test_new_output_keeps_line_joining(self):
        result = self.result([
            [[20, 10], [100, 10], [100, 40], [20, 40]],
            [[120, 10], [200, 10], [200, 40], [120, 40]],
            [[20, 60], [100, 60], [100, 90], [20, 90]],
        ], ['Hello', 'world', 'next line'])
        text = self.worker.run_rapidocr(lambda _: result, self.image, 'Genshin Impact', 'EN', 0)
        self.assertEqual(text, 'Hello world\nnext line')

    def test_height_filter_still_requires_crop(self):
        result = self.result([
            [[120, 10], [220, 10], [220, 40], [120, 40]],
            [[120, 60], [220, 60], [220, 70], [120, 70]],
        ], ['valid', 'too short'])
        engine = lambda _: result
        self.assertEqual(self.worker.run_rapidocr(engine, self.image, 'Genshin Impact', 'EN', 1, True), 'valid')
        self.assertEqual(self.worker.run_rapidocr(engine, self.image, 'Genshin Impact', 'EN', 1, False), 'valid\ntoo short')

    def test_misaligned_output_is_not_silently_truncated(self):
        result = self.result([[[0, 0], [10, 0], [10, 30], [0, 30]]], ['one', 'two'])
        with self.assertRaises(ValueError):
            self.worker.run_rapidocr(lambda _: result, self.image, 'Genshin Impact', 'EN', 0)

    def test_controller_passes_new_parameter_names(self):
        with patch.object(faintocr, 'RapidOCR') as factory:
            controller = faintocr.OCRController()
            self.addCleanup(controller.cleanup)
            params = [call.kwargs['params'] for call in factory.call_args_list]
        self.assertEqual(params, [
            {'EngineConfig.onnxruntime.intra_op_num_threads': 4},
            {'Det.limit_side_len': 1280, 'Det.limit_type': 'max',
             'EngineConfig.onnxruntime.intra_op_num_threads': 4},
        ])

    def test_rapidfuzz_matching_with_current_version(self):
        matcher = faintocr.TextMatcher()
        matcher.set_data({'Hello world': ['你好世界']}, ['Hello world'], 'Genshin Impact', 'EN', 'CHS')
        key, translation, score = matcher.match_text('Hello world', 1, 75)
        self.assertEqual(key, 'Hello world')
        self.assertIn('你好世界', translation)

    def test_only_ocr_grabs_hide_overlapping_windows(self):
        with patch.object(faintocr, 'RapidOCR'):
            controller = faintocr.OCRController()
        self.addCleanup(controller.cleanup)
        capture = controller.capture
        capture.set_mode('ocr')
        capture._windows = {'Subtitle': 1, 'Settings': 2}
        region = (10, 20, 3, 2)
        config = controller._build_detect_config(region, 10, 50)
        detector = faintocr.DetectorWorker(config, 1, capture)
        events = Mock()
        detector._sct = events.screen
        events.screen.grab.return_value = np.zeros((2, 3, 4), dtype=np.uint8)
        events.affinity.return_value = None
        with patch.object(capture, '_overlaps', side_effect=lambda hwnd, _: hwnd == 1), \
                patch.object(faintocr, 'apply_capture_exclusion', events.affinity), \
                patch.object(faintocr.mss, 'MSS') as factory, \
                patch.object(controller.task_manager, 'submit_task'):
            factory.return_value.__enter__.return_value = events.screen
            for source in ('manual', 'auto'):
                self.assertTrue(controller.request_ocr(region, source))
            detector._capture()
            self.assertEqual(events.mock_calls, [
                call.affinity(1, 'Subtitle', True),
                call.screen.grab(detector._monitor),
                call.affinity(1, 'Subtitle', False),
            ] * 3)
            for mode in ('always', 'off'):
                events.reset_mock()
                capture.set_mode(mode)
                detector._capture()
                self.assertEqual(events.mock_calls, [
                    call.affinity(1, 'Subtitle', mode == 'always'),
                    call.affinity(2, 'Settings', mode == 'always'),
                    call.screen.grab(detector._monitor),
                ])

    def test_temporary_exclusion_restored_on_error(self):
        capture = faintocr.CaptureExclusion()
        capture.set_mode('ocr')
        capture._windows = {'Subtitle': 1, 'LearningDetail': 2}
        screen = Mock()
        screen.grab.side_effect = OSError('capture failed')
        with patch.object(capture, '_overlaps', return_value=True), \
                patch.object(faintocr, 'apply_capture_exclusion', return_value=None) as affinity:
            with self.assertRaises(OSError):
                capture.grab(screen, {})
            self.assertEqual(affinity.call_args_list, [
                call(1, 'Subtitle', True), call(2, 'LearningDetail', True),
                call(1, 'Subtitle', False), call(2, 'LearningDetail', False),
            ])
            affinity.side_effect = [None, 'exclusion failed', None]
            with self.assertRaisesRegex(RuntimeError, 'exclusion failed'):
                capture.grab(screen, {})
            affinity.assert_called_with(1, 'Subtitle', False)
            screen.grab.assert_called_once()


if __name__ == '__main__':
    unittest.main()
