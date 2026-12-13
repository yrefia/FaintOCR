"""Dictionary previews from complete and streamed annotations, without Qt or network."""

import json
from pathlib import Path
import re
import runpy
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packages'))
from ia_learning_core import PROMPT_ROOT, core

PREVIEW_KEYS = {
    'word': {'ipa', 'pos', 'zh', 'en'},
    'phrase': {'zh', 'en'},
    'grammar': {'pos', 'zh'},
}


class LexicalAnnotationTests(unittest.TestCase):
    def test_default_examples_provide_previews_and_round_trip_into_detail_requests(self):
        prompt = (PROMPT_ROOT / 'annotation.txt').read_text(encoding='utf-8')
        detail = (PROMPT_ROOT / 'detail.txt').read_text(encoding='utf-8')
        examples = re.findall(r'```json\s*(.*?)```', prompt, re.S)[1:]  # Skip the template.
        self.assertTrue(examples)
        for raw in examples:
            source = json.loads(raw)['sentences'][0]['source']
            document = core.parse_annotation(source, raw)
            self.assertFalse(document['warnings'])
            self.assertTrue(document['items'])
            for item in document['items']:
                fields = core.preview_fields(item)
                self.assertEqual(set(fields), PREVIEW_KEYS[item['category']])
                payload = core.compose_discussion_payload(source, item, detail, 'test')
                context = json.loads(payload['messages'][1]['content'])
                self.assertEqual(context['annotation']['preview'], fields)
                self.assertEqual(context['english'], source)

    def test_complete_record_releases_preview_before_end_of_sentence(self):
        source = 'She is devoted to teaching.'
        prefix = '{"sentences":[{"annotated":"She <#E1>is devoted to</#E1> teaching.","annotations":['
        preview = {
            'zh': '致力于',
            'en': 'giving much time and effort to something',
        }
        record = {'id': 'E1', 'category': 'Fixed Phrases', 'canonical': 'be devoted to ...', 'preview': preview}
        raw = prefix + json.dumps(record)
        [pending] = core.parse_annotation(source, raw[:-1], partial=True)['items']
        self.assertTrue(pending['metadata_pending'])
        self.assertEqual(core.preview_fields(pending), {})
        [ready] = core.parse_annotation(source, raw, partial=True)['items']
        self.assertEqual(core.annotation_key(pending), core.annotation_key(ready))
        self.assertNotIn('metadata_pending', ready)
        self.assertEqual(core.preview_fields(ready), preview)
        self.assertEqual(ready, core.parse_annotation(source, raw + ']}]}')['items'][0])
        text = core.preview_text(ready)
        for value in preview.values():
            self.assertIn(value, text)

    def test_legacy_records_and_bad_optional_previews_keep_their_ranges(self):
        record = {'id': 'W1', 'category': 'Beyond Top 2000', 'canonical': 'cherish'}
        for extra in ({}, {'preview': 'unexpected'}, {'preview': [5]}, {'preview': {'ipa': None, 'zh': '  '}}):
            group = {'annotated': '<#W1>Cherish</#W1> it.', 'annotations': [{**record, **extra}]}
            document = core.parse_annotation('Cherish it.', json.dumps({'sentences': [group]}))
            self.assertFalse(document['warnings'])
            [item] = document['items']
            self.assertEqual(item['ranges'], [(0, 7)])
            self.assertNotIn('metadata_pending', item)
            self.assertEqual(core.preview_text(item), '')

    def test_preview_is_bounded_without_rewriting_model_output(self):
        preview = {'ipa': [], 'pos': ' v.   [I] ', 'zh': '\n 到达  ', 'en': 'a' * 1000, 'unknown': 'ignore'}
        item = {'annotation': {'preview': preview.copy()}}
        fields = core.preview_fields(item)
        self.assertEqual(set(fields), {'pos', 'zh', 'en'})
        self.assertEqual(fields['pos'], 'v. [I]')
        self.assertEqual(fields['zh'], '到达')
        self.assertLess(len(fields['en']), 100)
        self.assertTrue(fields['en'].endswith('…'))
        self.assertEqual(item['annotation']['preview'], preview)

    def test_preview_filters_irrelevant_fields_by_category(self):
        preview = {'ipa': '/a/', 'pos': 'n. [C]', 'zh': '词义', 'en': 'sense', 'extra': 'ignored'}
        for category, keys in PREVIEW_KEYS.items():
            item = {'category': category, 'annotation': {'preview': preview}}
            self.assertEqual(set(core.preview_fields(item)), keys)
            for key in preview.keys() - keys:
                self.assertNotIn(preview[key], core.preview_text(item))

    def test_offline_fixture_covers_grammar_phrase_and_lexical_labels(self):
        demo = runpy.run_path(str(ROOT / 'projects/faintocr-demo/demo_data.py'))
        document = core.parse_annotation(demo['SAMPLE'], json.dumps(demo['DEMO']))
        self.assertFalse(document['warnings'])
        entries = [core.preview_fields(item) for item in document['items']]
        for item, entry in zip(document['items'], entries, strict=True):
            self.assertEqual(set(entry), PREVIEW_KEYS[item['category']])
            self.assertEqual(entry, item['annotation']['preview'])
        self.assertEqual(entries[1], {'zh': '质疑', 'en': 'to cast doubt on something'})
        self.assertTrue({'v. [T]', 'n. [C]', 'n. [U]'} <= {entry.get('pos') for entry in entries})
        self.assertEqual(len(entries), len(demo['DEMO_DETAILS']))

    def test_offline_details_round_trip_as_structured_responses(self):
        demo = runpy.run_path(str(ROOT / 'projects/faintocr-demo/demo_data.py'))
        items = core.parse_annotation(demo['SAMPLE'], json.dumps(demo['DEMO']))['items']
        details = demo['DEMO_DETAILS']
        for item, detail in zip(items, details, strict=True):
            with self.subTest(unit=item['unit']):
                body = json.dumps({'choices': [{'message': {'content': json.dumps(detail)}, 'finish_reason': 'stop'}]})
                decoded = core.parse_explanation(body, category=item['category'], require_complete=True)
                self.assertEqual(decoded, detail)
                preview = core.preview_fields(item)
                if item['category'] == 'grammar':
                    self.assertEqual(detail['grammar']['name'], preview['pos'])
                    self.assertNotEqual(detail['grammar']['pattern'], detail['extension']['pattern'])
                    for section in ('grammar', 'extension'):
                        self.assertEqual(len(detail[section]['examples']), 2)
                    continue
                if item['category'] == 'word':
                    for key in ('ipa', 'pos'):
                        self.assertEqual(detail['senses'][0][key], preview[key])
                entries = [detail]
                if item['category'] == 'phrase':
                    self.assertIn(detail['core']['word'], item['unit'].split())
                    entries.append(detail['core'])
                for entry in entries:
                    for sense in entry['senses']:
                        self.assertRegex(sense['ipa'], r'^/[^/]+/$')
                        self.assertIn(len(sense['phrases']), (1, 2))
                        self.assertEqual(len(sense['examples']), 2)
        self.assertEqual([s['role'] for s in details[2]['senses']], ['context', 'distinctive', 'common'])
        self.assertTrue(any('cherished' in pair['en'] for pair in details[2]['senses'][0]['examples']))


if __name__ == '__main__':
    unittest.main()
