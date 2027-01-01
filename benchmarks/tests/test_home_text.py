from django.test import SimpleTestCase

from benchmarks.templatetags.home_text import break_at_separators


class BreakAtSeparatorsTests(SimpleTestCase):
    def test_break_after_each_separator(self):
        self.assertEqual(break_at_separators("a_b-c:d/e"), "a_<wbr>b-<wbr>c:<wbr>d/<wbr>e")

    def test_plain_text_is_unchanged(self):
        self.assertEqual(break_at_separators("resnet50"), "resnet50")

    def test_text_is_escaped_first(self):
        self.assertEqual(break_at_separators('<script>"x"&'),
                         "&lt;script&gt;&quot;x&quot;&amp;")
