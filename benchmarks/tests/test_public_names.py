from django.test import SimpleTestCase

from benchmarks.public_names import initials, public_display_name


class PublicDisplayNameTests(SimpleTestCase):
    def test_ordinary_names_are_shown(self):
        self.assertEqual(public_display_name("Ada Lovelace"), "Ada Lovelace")
        self.assertEqual(public_display_name("niels-c"), "niels-c")
        self.assertEqual(public_display_name("  Ada   Lovelace "), "Ada Lovelace")

    def test_missing_empty_and_anonymous_names_are_hidden(self):
        for name in (None, "", "   ", "___", "-", "\u200b", "Anonymous User", "anonymous user",
                     " ANONYMOUS  USER ", "anonymous_user"):
            with self.subTest(name=name):
                self.assertIsNone(public_display_name(name))

    def test_any_form_of_at_sign_is_hidden(self):
        for name in ("ada@example.org", "ada @ example . org", "ada\uff20example.org",
                     "ada\ufe6bexample.org", "ada\u200b@example.org", "@ada"):
            with self.subTest(name=name):
                self.assertIsNone(public_display_name(name))

    def test_full_email_and_its_domain_are_hidden_when_the_email_is_known(self):
        email = "Ada.Lovelace@Example.org"
        for name in ("example.org", "EXAMPLE.ORG", " example . org "):
            with self.subTest(name=name):
                self.assertIsNone(public_display_name(name, email))
        self.assertEqual(public_display_name("example.org"), "example.org")

    def test_the_local_part_alone_is_shown(self):
        self.assertEqual(public_display_name("Ada.Lovelace", "ada.lovelace@example.org"), "Ada.Lovelace")
        self.assertEqual(public_display_name("org", "ada@example.org"), "org")


class InitialsTests(SimpleTestCase):
    def test_initials(self):
        self.assertEqual(initials("Ada Lovelace"), "AL")
        self.assertEqual(initials("niels-c"), "NI")
        self.assertEqual(initials("ada_lovelace"), "AL")
        self.assertEqual(initials(""), "")
        self.assertEqual(initials(None), "")
        self.assertEqual(initials("___"), "")
