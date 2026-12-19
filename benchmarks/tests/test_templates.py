from pathlib import Path

from django.template.loader import get_template
from django.test import SimpleTestCase

TEMPLATE_ROOT = Path(__file__).resolve().parent.parent / "templates"


class TemplateCompileTests(SimpleTestCase):
    def test_every_template_compiles(self):
        # Catches merge damage such as a block defined twice, without a database.
        for path in sorted(TEMPLATE_ROOT.rglob("*.html")):
            name = path.relative_to(TEMPLATE_ROOT).as_posix()
            with self.subTest(template=name):
                get_template(name)


class MobileShellTemplateTests(SimpleTestCase):
    """Issue 602: the site sends a device-width viewport and has a phone menu."""

    def render(self, name, **context):
        from django.template.loader import render_to_string
        from django.test import RequestFactory
        request = RequestFactory().get('/faq/')
        return render_to_string(name, context, request=request)

    def test_every_page_gets_a_device_width_viewport(self):
        html = self.render('benchmarks/base.html')
        self.assertIn('<meta name="viewport" content="width=device-width, initial-scale=1">', html)
        self.assertNotIn('width=1024', html)

    def test_the_mobile_warning_modal_is_gone(self):
        html = self.render('benchmarks/base.html')
        self.assertNotIn('mobile-warning-modal', html)
        self.assertNotIn('mobile_warning.js', html)
        self.assertFalse((TEMPLATE_ROOT.parent.parent / 'static/benchmarks/js/mobile_warning.js').exists())

    def test_app_pages_have_a_menu_button_for_the_drawer(self):
        html = self.render('benchmarks/components/app-view.html', domain='vision')
        self.assertIn('id="siteMenuButton"', html)
        self.assertIn('aria-controls="siteDrawer"', html)
        self.assertIn('aria-expanded="false"', html)
        self.assertIn('id="siteDrawer" class="left-sidebar"', html)
        self.assertIn('data-drawer-close', html)
        self.assertIn('id="siteDrawerBackdrop" class="site-drawer-backdrop" hidden', html)
        self.assertIn('benchmarks/js/mobile-nav.js', html)
        self.assertNotIn('{#', html)

    def test_app_pages_have_a_menu_that_works_without_script(self):
        html = self.render('benchmarks/components/app-view.html', domain='vision')
        # the checkbox comes before the drawer (CSS sibling rule) and has its labels
        self.assertLess(html.index('id="siteMenuToggle"'), html.index('id="siteDrawer"'))
        self.assertIn('class="site-menu-toggle" aria-label="Open menu" aria-controls="siteDrawer"', html)
        self.assertEqual(html.count('for="siteMenuToggle"'), 3)  # open, backdrop, close
        self.assertIn('class="site-topbar__menu site-menu-script"', html)

    def test_homepage_menu_button_is_a_button_with_a_no_script_fallback(self):
        source = (TEMPLATE_ROOT / 'benchmarks/landing_page.html').read_text()
        self.assertIn('<button type="button" class="navbar-burger navbar-burger-script" data-target="navMenu" '
                      'aria-controls="navMenu" aria-label="Open navigation" aria-expanded="false">', source)
        self.assertNotIn('<a role="button" class="navbar-burger"', source)
        self.assertLess(source.index('id="landingMenuToggle"'), source.index('id="navMenu"'))
        self.assertIn('<label for="landingMenuToggle" class="navbar-burger navbar-burger-fallback"', source)

    def test_narrow_screen_note(self):
        html = self.render('benchmarks/components/narrow-screen-note.html')
        self.assertIn('class="narrow-screen-note" role="note"', html)
        self.assertIn('This page works best on a larger screen.', html)
