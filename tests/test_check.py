import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from check import routes_intersect

REPO = Path(__file__).resolve().parents[1]

def run(root, origin='https://example.com'):
    return subprocess.run([sys.executable, str(REPO / 'check.py'), str(root), '--origin', origin], capture_output=True, text=True, check=False)

class CheckTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def put(self, name, content):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding='utf-8')

    def routes(self, include, exclude):
        self.put('_routes.json', json.dumps({'version': 1, 'include': include, 'exclude': exclude}))

    def test_demo(self):
        self.assertEqual(run(REPO / 'examples' / 'demo').returncode, 0)

    def test_same_list_overlap(self):
        self.routes(['/*'], ['/en/', '/en/*'])
        result = run(self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("exclude[0] '/en/' overlaps exclude[1] '/en/*'", result.stdout)

    def test_intentional_cross_list_overlap(self):
        self.routes(['/*'], ['/en/*', '/fr/*'])
        self.assertEqual(run(self.root).returncode, 0)

    def test_globs_can_intersect_without_containment(self):
        self.assertTrue(routes_intersect('/api/*/details', '/*/log/*'))
        self.assertTrue(routes_intersect('/en/*', '/en/'))
        self.assertTrue(routes_intersect('/api/*', '/api/*'))
        self.assertFalse(routes_intersect('/*/detail.json', '/*/detail.html'))
        self.assertFalse(routes_intersect('/en/*', '/en'))

    def test_invalid_routes_json(self):
        self.put('_routes.json', '{')
        result = run(self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn('Could not read rules', result.stdout)

    def test_bad_canonicals(self):
        self.put('index.html', '<link rel="CANONICAL" href="//branch.project.pages.dev/">')
        self.put('about.html', '<link rel="canonical" href="http://localhost:8788/about">')
        result = run(self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn('default/preview hostname', result.stdout)
        self.assertIn('local development hostname', result.stdout)

    def test_valid_relative_canonical_and_missing_tags(self):
        self.put('index.html', '<link rel="canonical alternate" href="/about">')
        self.put('404.html', '<h1>Not found</h1>')
        self.assertEqual(run(self.root).returncode, 0)

    def test_missing_and_external_sitemap_targets(self):
        self.put('sitemap.xml', '<urlset><url><loc>https://example.com/no-such-page/</loc></url><url><loc>https://example.net/</loc></url></urlset>')
        result = run(self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn('no matching build file', result.stdout)
        self.assertIn('outside the production origin', result.stdout)

    def test_nested_sitemap_and_clean_paths(self):
        self.put('sitemap.xml', '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>https://example.com/children/first.xml</loc></sitemap></sitemapindex>')
        self.put('children/first.xml', '<urlset><url><loc>https://example.com/shop/</loc></url><url><loc>https://example.com/about</loc></url><url><loc>https://example.com/caf%C3%A9/?source=a&amp;view=1</loc></url></urlset>')
        self.put('shop/index.html', '<h1>Shop</h1>')
        self.put('about.html', '<h1>About</h1>')
        self.put('café/index.html', '<h1>Café</h1>')
        self.assertEqual(run(self.root).returncode, 0)

    def test_sitemap_cycle(self):
        self.put('sitemap.xml', '<sitemapindex><sitemap><loc>https://example.com/sitemap.xml</loc></sitemap></sitemapindex>')
        result = run(self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn('cycle', result.stdout)

    def test_traversal_is_rejected(self):
        self.put('sitemap.xml', '<urlset><url><loc>https://example.com/%2e%2e/example.html</loc></url></urlset>')
        result = run(self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn('unsafe segments', result.stdout)

    def test_bad_origin_and_missing_directory(self):
        self.assertEqual(run(self.root, 'https://example.com/sub').returncode, 2)
        self.assertEqual(run(self.root / 'missing').returncode, 2)

if __name__ == '__main__':
    unittest.main()
