"""Explicit FaintOCR integration check; temporary config, generated image, no game data.

Run normally for offscreen Qt checks; --native displays transient native windows.
--capture additionally grabs a 16x16 screen region without saving its contents.
OCR models remain managed by RapidOCR and may download on first use.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch


def check_learning(ui, app, image, recognized, finished):
    """Real OCR + matcher + Qt, with a deterministic local model stand-in."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    def wait_for(predicate):
        deadline = time.monotonic() + 30
        while not predicate() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        assert predicate(), 'Learning integration timed out'

    english = 'We cherish this moment.'
    calls = []

    def transport(key, payload):
        request = json.loads(payload['messages'][1]['content'])
        calls.append(request)
        if 'annotation' in request:
            content = {'explanation': '珍惜这一刻。'}
        else:
            content = {'sentences': [{
                'source': english, 'annotated': 'We <#W1>cherish</#W1> this moment.',
                'annotations': [{'id': 'W1', 'category': 'Beyond Top 2000', 'canonical': 'cherish'}],
            }]}
        return json.dumps({'choices': [{'message': {'content': json.dumps(content)}, 'finish_reason': 'stop'}]})

    ui.controller.match_mode = 1
    matcher = ui.controller.text_matcher
    matcher.set_data({recognized: [english]}, [matcher._normalize_ocr(recognized)], 'Genshin Impact', 'CHS', 'EN')
    ui.settings.learning_key.setText('integration-test-key')
    ui.settings.learning_mode.setCurrentIndex(1)
    adapter = ui.learning
    adapter.controller.core.transport = transport
    widget = adapter.widget

    def check_subtitle_surface():
        # QWidget.grab() can look correct while Windows separately composites
        # a native child over the same pixels in the translucent parent.
        for child in (widget, widget.view, widget.panel_button, adapter.study_button):
            assert child.windowHandle() is None, f'Unexpected native subtitle child: {type(child).__name__}'
        if app.platformName() == 'windows':
            import ctypes
            from ctypes import wintypes

            for window in (ui.subtitle, widget.preview, widget.panel):
                hwnd = wintypes.HWND(int(window.windowHandle().winId()))
                affinity = wintypes.DWORD()
                assert ctypes.windll.user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(affinity))
                assert affinity.value == 0x11, f'Capture exclusion missing: {type(window).__name__}'

    finished.clear()
    assert ui.controller.request_ocr_image(image)
    wait_for(lambda: bool(finished))
    assert finished[0][0] and adapter.current.matched and adapter.current.english == english
    check_subtitle_surface()
    assert not calls
    adapter.study_button.click()
    wait_for(lambda: adapter.state != 'pending')
    assert adapter.state == 'ready' and len(widget.items) == 1, adapter.status()
    assert widget.view.source == ui.subtitle.subtitle_text
    assert calls == [{'english': english}]
    point = widget.view.displayed_rect(widget.view.rects[0][0]).center().toPoint()
    QTest.mouseDClick(widget.view, Qt.LeftButton, pos=point)
    wait_for(lambda: widget.panel.isVisible() and widget.panel.input.isEnabled())
    assert widget.panel.log.toPlainText() == '珍惜这一刻。'
    assert len(calls) == 2 and calls[-1]['english'] == english
    assert not widget.panel.grab().isNull()
    check_subtitle_surface()
    ui.settings.learning_mode.setCurrentIndex(0)
    assert widget.panel.isHidden() and ui.subtitle.subtitle_text.endswith(english)
    print('PASS: threaded OCR -> dictionary -> English annotation -> detail (mock DeepSeek)')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', action='store_true')
    parser.add_argument('--capture', action='store_true')
    args = parser.parse_args()
    os.environ['QT_QPA_PLATFORM'] = 'windows' if args.native else 'offscreen'
    import numpy as np
    from check_rapidocr import _render_target
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location('faintocr_integration', root / 'projects/faintocr/main.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    app = module.QApplication([])
    errors = []
    original_hook = sys.excepthook
    sys.excepthook = lambda *event: errors.append(event)
    try:
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            module.RUNTIME_DIR = directory / 'runtime'
            module.Config.USER_CONFIG_FILE = str(module.RUNTIME_DIR / 'config/settings.json')
            module.Config.TEXTMAP_ROOT = str(module.RUNTIME_DIR / 'data/dictionaries')
            module.setup_logging()
            module.load_system_fonts()
            module.set_windows_app_user_model_id()
            with patch.dict(os.environ, {'IA_LEARNING_CONFIG_PATH': str(directory / 'key.json'), 'DEEPSEEK_API_KEY': ''}):
                ui = module.FaintOCRApplication()
            try:
                # Onboarding and GitLab are outside this local compatibility check.
                with patch.object(ui, 'maybe_show_tutorial'), patch.object(
                    module.requests, 'get', side_effect=AssertionError('Unexpected GitLab request')
                ):
                    if args.native:
                        ui.show()
                    else:
                        ui.ball.show()
                        ui.subtitle.show()
                    ui.settings.show()
                    app.processEvents()
                    for name in ('ball', 'subtitle', 'settings'):
                        assert not getattr(ui, name).grab().isNull(), name
                    print('PASS: native Qt rendering' if args.native else 'PASS: offscreen Qt rendering')
                    assert ui.controller.ocr_engine_std is not None
                    assert ui.controller.ocr_engine_light is not None
                    image_path = Path(_render_target(directory / 'target.png'))
                    bgr = module.cv2.imdecode(np.frombuffer(image_path.read_bytes(), dtype=np.uint8), module.cv2.IMREAD_COLOR)
                    worker = module.OCRWorker({})
                    for name in ('std', 'light'):
                        text = worker.run_rapidocr(getattr(ui.controller, 'ocr_engine_' + name), bgr,
                                                  'Genshin Impact', 'CHS', 0)
                        assert 'rapidocr' in text.lower() and '中文' in text, text
                        print('PASS: real bilingual inference,', name)
                    finished = []
                    ui.controller.ocr_result_signal.connect(lambda *event: finished.append(event))
                    assert ui.controller.request_ocr_image(bgr)
                    deadline = time.monotonic() + 30
                    while not finished and time.monotonic() < deadline:
                        app.processEvents()
                        time.sleep(.01)
                    assert finished and finished[0][0], finished
                    text = finished[0][1]
                    assert 'rapidocr' in text.lower(), text
                    assert 'rapidocr' in ui.subtitle.subtitle_text.lower()
                    output = ui.write_subtitle_to_file(text)
                    assert output and 'RapidOCR' in Path(output).read_text(encoding='utf-8')
                    print('PASS: threaded OCR -> subtitle -> UTF-8 export')
                    with patch('urllib.request.urlopen', side_effect=AssertionError('Unexpected model request')):
                        check_learning(ui, app, bgr, text, finished)
                    if args.capture:
                        with module.mss.MSS() as capture:
                            screen = capture.monitors[1]
                            shot = capture.grab({'left': screen['left'], 'top': screen['top'],
                                                 'width': 16, 'height': 16})
                            assert np.asarray(shot).shape == (16, 16, 4)
                        print('PASS: native MSS capture (not saved)')
            finally:
                ui.cleanup()
                for widget in app.topLevelWidgets():
                    widget.close()
                app.processEvents()
                module.logger.complete()
                module.logger.remove()
            assert 'integration-test-key' not in Path(module.Config.USER_CONFIG_FILE).read_text(encoding='utf-8')
            print('PASS: settings save and shutdown')
    finally:
        sys.excepthook = original_hook
    for error in errors:
        original_hook(*error)
    assert not errors, 'Qt callback errors occurred'
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
