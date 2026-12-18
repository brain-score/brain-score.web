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


class InvisibleCharacterTests(SimpleTestCase):
    def test_every_form_of_at_sign_is_hidden(self):
        for name in ("ada\U000e0040example.invalid", "ada\uff20example.invalid",
                     "ada\u200b@\u200bexample.invalid", "ada\u200d@\u200dexample.invalid",
                     "ada\u202e@example.invalid", "ada \U000e0040 example . invalid"):
            with self.subTest(name=ascii(name)):
                self.assertIsNone(public_display_name(name))

    def test_format_characters_are_removed_from_the_shown_name(self):
        self.assertEqual(public_display_name("Ada\u202eLovelace"), "AdaLovelace")
        self.assertEqual(public_display_name("A\u200bda Love\u200dlace\u2066"), "Ada Lovelace")
        self.assertEqual(initials(public_display_name("\u202eAda Lovelace")), "AL")

    def test_a_name_of_format_characters_only_is_no_name(self):
        for name in ("\u202e\u200b\u200d", "\U000e0001\U000e007f", "\ue000", "\u0007"):
            with self.subTest(name=ascii(name)):
                self.assertIsNone(public_display_name(name))

    def test_ordinary_names_stay_unchanged(self):
        for name in ("Jos\u00e9 Mu\u00f1oz", "\u674e\u5c0f\u9f99", "Jean-Luc Picard"):
            with self.subTest(name=name):
                self.assertEqual(public_display_name(name), name)
