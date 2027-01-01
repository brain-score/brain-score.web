from django.test import RequestFactory, SimpleTestCase

from benchmarks.context_processors import domain_processor


class DomainProcessorTests(SimpleTestCase):
    def domain(self, url):
        return domain_processor(RequestFactory().get(url))["domain"]

    def test_domain_comes_from_the_path(self):
        self.assertEqual(self.domain("/language/leaderboard/"), "language")
        self.assertEqual(self.domain("/model/language/2074"), "language")
        self.assertEqual(self.domain("/vision/explore/"), "vision")
        self.assertEqual(self.domain("/faq/"), "vision")

    def test_query_string_does_not_change_the_domain(self):
        self.assertEqual(self.domain("/faq/?design=language"), "vision")
        self.assertEqual(self.domain("/vision/compare/?q=language"), "vision")
