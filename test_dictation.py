"""Offline checks with synthetic text. No microphone or GUI access."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import engine
import wordbook
from check_setup import MODEL_FILES, check_file, LEXICON, ROOT


class DictationTests(unittest.TestCase):
    def test_empty_personal_dictionary(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(engine, '__file__', str(Path(d) / 'engine.py')):
                self.assertIsNone(engine.rules())
                self.assertEqual(engine.clean('轻听', light=False), '轻听')

    def test_personal_dictionary_is_local(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(engine, '__file__', str(Path(d) / 'engine.py')):
                (Path(d) / '词典.txt').write_text('青亭软件=轻听软件\n', encoding='utf8')
                self.assertEqual(engine.clean('打开青亭软件', light=False), '打开轻听软件')

    def test_corrected_name(self):
        b = wordbook.Wordbook(':memory:')
        b.load_lexicon()
        self.assertGreater(len(b.lex), 300000)
        b.confirm('打开轻音项目', '打开轻听项目')
        self.assertEqual(b.apply('打开轻音项目'), '打开轻听项目')
        self.assertEqual(b.apply('倾听意见'), '倾听意见')

    def test_private_text_not_learned(self):
        b = wordbook.Wordbook(':memory:')
        b.confirm('验证码测试', '验证码示例')
        self.assertFalse(b.edits)
        self.assertFalse(b.words)

    def test_vocabulary_and_missing_model(self):
        self.assertIsNone(check_file(ROOT / 'sv/punct/terms.json.gz', LEXICON, 'vocab'))
        with tempfile.TemporaryDirectory() as d:
            self.assertIn('缺少', check_file(Path(d) / 'empty', MODEL_FILES['model.int8.onnx'], 'mock'))


if __name__ == '__main__':
    unittest.main()

