"""The "What does my score mean?" FAQ entry and the links to it.

These tests render templates only and read no database rows, so they give the
same result on an empty and on a populated database.
"""
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase
from django.urls import resolve

ANCHOR = 'score-meaning'
LINK = '/faq/#' + ANCHOR
LINK_TEXT = 'What does my score mean?'
MODEL_TEMPLATE = Path(settings.BASE_DIR) / 'benchmarks' / 'templates' / 'benchmarks' / 'model.html'


VOID = {'br', 'img', 'input', 'meta', 'link', 'hr', 'source', 'area', 'base', 'col', 'embed', 'wbr'}


class _Elements(HTMLParser):
    """Each element with its attributes, its text and the classes of its ancestors."""

    def __init__(self, html):
        super().__init__()
        self.elements, self.stack = [], []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        element = {'tag': tag, 'attrs': attrs, 'text': '',
                   'ancestor_classes': {c for e in self.stack for c in e['attrs'].get('class', '').split()}}
        self.elements.append(element)
        if tag not in VOID:
            self.stack.append(element)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]['tag'] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        for element in self.stack:
            element['text'] += data

    def find_all(self, **attrs):
        return [e for e in self.elements if all(e['attrs'].get(k) == v for k, v in attrs.items())]


def _text(element):
    return ' '.join(element['text'].split())


def _render(template, context=None, path='/'):
    request = RequestFactory().get(path)
    request.user = AnonymousUser()
    return render_to_string(template, context or {}, request=request)


class ScoreGuideTests(SimpleTestCase):
    def assert_link_targets_anchor(self, link):
        self.assertEqual(_text(link), LINK_TEXT)
        url = urlsplit(link['attrs']['href'])
        self.assertEqual(url.fragment, ANCHOR)
        self.assertEqual(resolve(url.path, urlconf='benchmarks.urls').url_name, 'faq')

    def test_faq_has_one_score_meaning_anchor_inside_a_collapsible_section(self):
        html = _render('benchmarks/faq.html', path='/faq/')
        anchors = _Elements(html).find_all(id=ANCHOR)
        self.assertEqual(len(anchors), 1)
        self.assertEqual(_text(anchors[0]), LINK_TEXT)
        # The script that opens a collapsed section for a fragment link needs this structure.
        self.assertTrue({'faq_box', 'content'} <= anchors[0]['ancestor_classes'])
        self.assertIn("closest('.faq_box > .content')", html)

    def test_faq_entry_has_next_step_links(self):
        html = _render('benchmarks/faq.html', path='/faq/')
        entry = html[html.index('id="%s"' % ANCHOR):]
        entry = entry[:entry.index('</ul>')]
        hrefs = [e['attrs']['href'] for e in _Elements(entry).elements if e['tag'] == 'a']
        self.assertEqual(hrefs, ['/vision/compare/', '/vision/explore/', '/language/explore/'])
        for href in hrefs:
            resolve(href, urlconf='benchmarks.urls')

    def test_success_page_links_to_anchor(self):
        html = _render('benchmarks/success.html', {'domain': 'vision'}, path='/profile/vision/submit/')
        links = _Elements(html).find_all(href=LINK)
        self.assertEqual(len(links), 1)
        self.assert_link_targets_anchor(links[0])

    def test_model_page_links_to_anchor_beside_the_scores(self):
        # The full model page needs scoring rows; the link is static markup in the scores header.
        links = _Elements(MODEL_TEMPLATE.read_text()).find_all(href=LINK)
        self.assertEqual(len(links), 1)
        self.assert_link_targets_anchor(links[0])
        self.assertIn('model-card-scores', links[0]['ancestor_classes'])
