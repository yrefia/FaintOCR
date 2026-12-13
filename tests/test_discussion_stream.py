"""Exercise detail and follow-up streaming without a server or a Qt event loop."""

import io
import json
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'packages'))
from ia_learning_core import core


def chunk(text='', reason=None):
    choice = {'delta': {'content': text}, 'finish_reason': reason}
    return ('data: ' + json.dumps({'choices': [choice]}, ensure_ascii=False) + '\n\n').encode()


DONE = b'data: [DONE]\n\n'
SENSE = {
    'ipa': '/həˈləʊ/',
    'pos': 'interj.',
    'zh': '你好',
    'en': 'used to greet someone',
    'phrases': [{'en': 'hello there', 'zh': '你好呀'}],
    'examples': [{'en': 'Hello, Sam!', 'zh': '萨姆，你好！'}],
}
GRAMMAR = {
    'name': '部分倒装',
    'rule': '否定副词置于句首时助动词前移。',
    'pattern': 'Never + 助动词 + 主语 + 动词',
    'examples': [{'en': 'Never have I seen this.', 'zh': '我从未见过这个。'}],
}


def body(value):
    return json.dumps({'choices': [{'message': {'content': json.dumps(value)}, 'finish_reason': 'stop'}]})


class DiscussionStreamTests(unittest.TestCase):
    def setUp(self):
        self.session = core.LearningCore()
        self.addCleanup(self.session.close)
        self.session.apply_json(
            'Hello.',
            json.dumps(
                {
                    'sentences': [
                        {
                            'annotated': '<#W1>Hello</#W1>.',
                            'annotations': [{'id': 'W1', 'category': 'Beyond Top 2000', 'canonical': 'hello'}],
                        }
                    ]
                }
            ),
        )

    def wait_for_final(self):
        deadline = time.monotonic() + 3
        events = []
        while time.monotonic() < deadline:
            events.extend(self.session.poll())
            if events and not events[-1].get('partial'):
                return events
            time.sleep(0.005)
        self.fail('No terminal event')

    def test_decodes_only_complete_string_units_at_every_boundary(self):
        answer = '**引号** "quote"\n路径 \\text\t/ə/ 😀'
        for ascii_only in (True, False):
            raw = ' \n{ "explanation" : ' + json.dumps(answer, ensure_ascii=ascii_only) + ' }'
            previous = ''
            for end in range(len(raw) + 1):
                current = core._discussion_preview(raw[:end])
                self.assertTrue(current.startswith(previous))
                self.assertTrue(answer.startswith(current))
                current.encode('utf-8')
                previous = current
            self.assertEqual(previous, answer)

    def test_detail_and_followup_show_markdown_before_done(self):
        session = self.session
        token = session.explanation_token(0, 'JSON detail', 'test')
        for turns in ([], [{'role': 'user', 'content': '搭配呢？'}]):
            waiting = threading.Event()
            resume = threading.Event()

            class Response(io.BytesIO):
                def __iter__(self):
                    if turns:
                        yield from io.BytesIO(chunk('**搭配**\n') + chunk('devoted'))
                    else:
                        yield from io.BytesIO(chunk('{"explanation":"**') + chunk('搭配**\\n') + chunk('devoted'))
                    waiting.set()
                    if resume.wait(3):
                        yield from io.BytesIO(chunk(' to' if turns else ' to"}', 'stop') + DONE)

            response = Response()
            prompt = '直接用中文回答' if turns else 'JSON detail'
            with patch.object(core.urllib.request, 'urlopen', return_value=response) as opened:
                payload = session.discuss(0, prompt, 'test', turns, key='test-key', detail_prompt='JSON detail')
                try:
                    self.assertTrue(waiting.wait(3))
                    self.assertTrue(payload['stream'])
                    self.assertEqual('response_format' in payload, not turns)
                    self.assertEqual(payload, json.loads(opened.call_args.args[0].data))
                    self.assertEqual(payload['messages'][2:], turns)
                    self.assertEqual(payload['messages'][0]['content'], prompt)
                    [partial] = session.poll()
                    self.assertTrue(partial['partial'])
                    self.assertEqual(partial['data'], '**搭配**\ndevoted')
                    self.assertEqual(session.poll(), [])
                finally:
                    resume.set()
                final = self.wait_for_final()[-1]
            for event in (partial, final):
                self.assertEqual(event['kind'], 'discussion')
                self.assertEqual(event['token'], token)
                self.assertTrue(event['success'])
            self.assertEqual(final['data'], '**搭配**\ndevoted to')
            self.assertFalse(session.explanation_cache)
            self.assertTrue(response.closed)

    def test_structured_stream_shows_only_closed_fields_and_can_retry_after_truncation(self):
        session = self.session
        raw = json.dumps({'sense': SENSE})
        cut = raw.index('Hello,') + 3
        with patch.object(core.urllib.request, 'urlopen', return_value=io.BytesIO(chunk(raw[:cut], 'length') + DONE)):
            payload = session.discuss(0, 'JSON', 'test', [], key='test-key')
            self.assertEqual(payload['max_tokens'], 4096)
            partial, failed = self.wait_for_final()
        self.assertTrue(partial['partial'])
        self.assertEqual(partial['data'], {'sense': {k: v for k, v in SENSE.items() if k != 'examples'}})
        self.assertFalse(failed['success'])
        with patch.object(core.urllib.request, 'urlopen', return_value=io.BytesIO(chunk(raw, 'stop') + DONE)):
            session.discuss(0, 'JSON', 'test', [], key='test-key')
            final = self.wait_for_final()[-1]
        self.assertTrue(final['success'])
        self.assertEqual(final['data'], {'sense': SENSE})

    def test_closed_fields_in_nested_objects_are_available_before_their_containers_close(self):
        prefix = '{"sense":{"examples":[{"en":"Try it.","zh":'
        encoded = json.dumps('试试 "它" 😀')
        for end in range(len(encoded)):
            data = core._discussion_preview(prefix + encoded[:end], 'phrase')
            self.assertEqual(data['sense']['examples'], [{'en': 'Try it.'}])
        complete = core._discussion_preview(prefix + encoded, 'phrase')
        self.assertEqual(complete['sense']['examples'][0]['zh'], '试试 "它" 😀')
        grammar = core._discussion_preview('{"grammar":{"name":"倒装","rule":"未完', 'grammar')
        self.assertEqual(grammar, {'grammar': {'name': '倒装'}})

    def test_selected_category_filters_the_initial_reply_and_followup_requires_text(self):
        detail = {
            'sense': SENSE,
            'core': {'word': 'hello', 'senses': [SENSE]},
            'grammar': GRAMMAR,
            'extension': dict(GRAMMAR, name='否定状语前置'),
        }
        session = self.session
        session.transport = lambda key, payload: body(detail)
        for tag, category, fields in (
            ('W1', 'Beyond Top 2000', ('sense',)),
            ('E1', 'Fixed Phrases', ('sense',)),
            ('S1', 'Inversion', ('grammar',)),
        ):
            sentence = {
                'annotated': f'<#{tag}>Hello there</#{tag}>.',
                'annotations': [{'id': tag, 'category': category, 'canonical': 'hello there'}],
            }
            session.apply_json('Hello there.', json.dumps({'sentences': [sentence]}))
            session.discuss(0, 'JSON', 'test', [], key='test-key')
            [final] = self.wait_for_final()
            self.assertEqual(final['data'], {field: detail[field] for field in fields})
        session.discuss(0, 'JSON', 'test', [{'role': 'user', 'content': '举例'}], key='test-key')
        [followup] = self.wait_for_final()
        self.assertTrue(followup['success'])
        self.assertEqual(followup['data'], json.dumps(detail))

    def test_legacy_senses_return_only_context_and_omit_incomplete_pairs(self):
        distinctive = dict(SENSE, role='distinctive', en='used when answering the phone', zh='喂')
        common = dict(SENSE, role='common', en='used to get attention', zh='嘿')
        cleanable = dict(
            SENSE,
            role='context',
            extra=1,
            ipa='  /həˈləʊ/ ',
            examples=[None, {'en': 'Only English'}, *SENSE['examples']],
        )
        value = {'senses': [common, None, {}, cleanable, distinctive, common, dict(SENSE, role='unknown')]}
        data = core.parse_explanation(body(value), category='word')
        self.assertEqual(data, {'sense': SENSE})
        preview = core._discussion_preview(json.dumps(value), 'phrase')
        self.assertEqual(set(preview), {'sense'})
        self.assertEqual(preview['sense']['zh'], SENSE['zh'])
        self.assertEqual(preview['sense']['examples'][0], {'en': 'Only English'})
        self.assertEqual(core._discussion_preview(json.dumps({'senses': [common, distinctive]}), 'word'), {})

    def test_rejects_missing_or_invalid_required_fields(self):
        for field, bad in (
            ('ipa', '  '),
            ('pos', []),
            ('zh', None),
            ('en', 3),
            ('phrases', [{'en': 'hello', 'zh': ' '}]),
            ('examples', 'not an array'),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                core.parse_explanation(body({'sense': {**SENSE, field: bad}}), category='word')
        for entry in (None, {}, {'word': '', 'senses': [SENSE]}, {'word': 'hello', 'senses': [{}]}):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                core.parse_explanation(body({'core': entry}), category='phrase')
        for section in (None, {}, dict(GRAMMAR, pattern=''), dict(GRAMMAR, examples=[{'zh': '翻译'}])):
            with self.subTest(section=section), self.assertRaises(ValueError):
                core.parse_explanation(body({'grammar': section, 'extension': GRAMMAR}), category='grammar')

    def test_stream_errors_do_not_become_completed_answers(self):
        complete = '{"explanation":"例句"}'
        for response, expected in (
            (chunk(complete), '意外中断'),
            (chunk(complete, 'length') + DONE, '未完整生成'),
            (chunk(complete[:-1], 'stop') + DONE, '无法读取为 JSON'),
            (chunk(complete) + b'data: {"error":{"message":"busy test-key"}}\n\n', 'busy [API Key]'),
        ):
            with (
                self.subTest(expected=expected),
                patch.object(core.urllib.request, 'urlopen', return_value=io.BytesIO(response)),
            ):
                self.session.discuss(0, 'JSON', 'test', [], key='test-key')
                events = self.wait_for_final()
                self.assertTrue(events[0]['partial'])
                self.assertFalse(events[-1]['success'])
                self.assertIn(expected, events[-1]['data'])
                self.assertEqual(self.session.poll(), [])

    def test_independent_snapshots_drop_on_document_change(self):
        session = self.session
        tokens = [session.explanation_token(0, 'JSON', model) for model in ('model1', 'model2')]
        for token in tokens:
            for i in range(50):
                session._publish_discussion(token, str(i), time.monotonic())
        self.assertEqual({event['token']: event['data'] for event in session.poll()}, {token: '49' for token in tokens})
        session._publish_discussion(tokens[0], 'old', time.monotonic())
        session.set_text('New.')
        session._publish_discussion(tokens[1], 'late', time.monotonic())
        session._events.put({'kind': 'discussion', 'token': tokens[0], 'success': True, 'data': 'late'})
        self.assertEqual(session.poll(), [])

    def test_two_argument_transport_still_delivers_a_single_final(self):
        answer = json.dumps({'explanation': '旧接口'})
        self.session.transport = lambda key, payload: json.dumps({'choices': [{'message': {'content': answer}}]})
        self.session.discuss(0, 'JSON', 'test', [], key='test-key')
        [final] = self.wait_for_final()
        self.assertTrue(final['success'])
        self.assertEqual(final['data'], '旧接口')
