"""محدوده‌ی ایران در جاوااسکریپت باید از همان منبع پایتون بیاید (common.geo.IRAN_BOUNDS)."""
import json
import re
from pathlib import Path

from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase, tag

from common.context_processors import maps
from common.geo import IRAN_BOUNDS

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = [
    ROOT / 'templates' / 'common' / '_geo_js.html',
    ROOT / 'stores' / 'templates' / 'stores' / 'store_register.html',
]


@tag('geo')
class IranBoundsInTemplatesTests(TestCase):
    def test_context_processor_exposes_python_bounds(self):
        ctx = maps(RequestFactory().get('/'))
        self.assertEqual(json.loads(ctx['iran_bounds_json']), list(IRAN_BOUNDS))

    def test_no_hardcoded_bounds_left_in_templates(self):
        for path in TEMPLATES:
            text = path.read_text(encoding='utf-8')
            self.assertNotRegex(text, r'lat\s*>=\s*24', path.name)
            self.assertNotRegex(text, r'lng\s*>=\s*43', path.name)
            self.assertIn('IRAN_BOUNDS = {{ iran_bounds_json|safe }}', text, path.name)

    def test_rendered_geo_js_embeds_bounds_from_python(self):
        html = render_to_string('common/_geo_js.html', maps(RequestFactory().get('/')))
        match = re.search(r'var IRAN_BOUNDS = (\[[^\]]*\]);', html)
        self.assertIsNotNone(match)
        self.assertEqual(json.loads(match.group(1)), list(IRAN_BOUNDS))
