import sys
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/bridge'))
from file_preview import PreviewError
from svg_preview import static_svg, MAX_BYTES


class SvgPreviewTests(unittest.TestCase):
    def test_static_geometry_labels_and_local_markers_survive(self):
        raw = b'''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="900" viewBox="0 0 1200 900">
        <defs><marker id="arrow" markerWidth="8" markerHeight="8"><path d="M0 0L8 4L0 8Z"/></marker></defs>
        <g font-family="Arial" paint-order="stroke"><path d="M0 0L40 40" marker-end="url(#arrow)"/>
        <text x="20" y="30">Static diagram</text></g></svg>'''
        tree = ET.fromstring(static_svg(raw))
        self.assertEqual(tree.get('viewBox'), '0 0 1200 900')
        self.assertIn('Static diagram', ''.join(tree.itertext()))
        self.assertEqual(next(node for node in tree.iter() if node.get('marker-end')).get('marker-end'), 'url(#arrow)')

    def test_scripts_events_foreign_content_animation_and_external_resources_removed(self):
        raw = b'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" onload="alert(1)">
        <script>alert(2)</script><foreignObject><div xmlns="http://www.w3.org/1999/xhtml">unsafe</div></foreignObject>
        <image href="https://example.invalid/private"/><use xlink:href="file:///etc/passwd"/>
        <animate attributeName="href" to="javascript:alert(1)"/><text onclick="alert(1)">Visible</text>
        <rect style="fill:url(https://example.invalid/pixel)" fill="url(data:text/html,evil)"/>
        <style>@import 'https://example.invalid/style';</style></svg>'''
        clean = static_svg(raw)
        self.assertIn(b'Visible', clean)
        for value in (b'<script', b'foreignObject', b'onload', b'onclick', b'https:', b'file:', b'javascript:', b'data:', b'<image', b'<animate'):
            self.assertNotIn(value, clean)

    def test_css_escape_obfuscation_and_external_urls_are_not_preserved(self):
        for css in [r'fill:u\72l(http://example.invalid)', 'fill:u/**/rl(https://example.invalid)',
                    'fill:url("data:image/svg+xml,evil")', 'behavior:expression(alert(1))']:
            with self.subTest(css=css):
                tree = ET.fromstring(static_svg(('<svg xmlns="http://www.w3.org/2000/svg"><rect style="' + css.replace('"', '&quot;') + '"/></svg>').encode()))
                self.assertNotIn('style', list(tree)[0].attrib)

    def test_invalid_root_entities_encoding_and_source_size_rejected(self):
        for raw in [b'<html/>', b'<svg', b'<!DOCTYPE svg [<!ENTITY x "expansion">]><svg>&x;</svg>',
                    '<svg/>'.encode('utf-16'), b'x' * (MAX_BYTES + 1)]:
            with self.subTest(raw=raw[:40]), self.assertRaises(PreviewError):
                static_svg(raw)

    def test_nested_and_exponentially_expanded_references_are_bounded(self):
        for body in ['<g>' * 66 + '</g>' * 66,
                     '<defs><g id="a"><use href="#a"/></g></defs><use href="#a"/>',
                     '<defs><g id="x0"><rect/></g>' + ''.join('<g id="x%d"><use href="#x%d"/><use href="#x%d"/></g>' % (n,n-1,n-1) for n in range(1,18)) + '</defs><use href="#x17"/>']:
            with self.subTest(body=body[:60]), self.assertRaises(PreviewError) as result:
                static_svg(('<svg xmlns="http://www.w3.org/2000/svg">' + body + '</svg>').encode())
            self.assertEqual(result.exception.status, 413)

    def test_local_symbol_reference_and_static_css_work(self):
        tree = ET.fromstring(static_svg(b'<svg xmlns="http://www.w3.org/2000/svg"><style>.line {stroke: #123; fill: url(#shade)}</style><defs><g id="shape"><rect width="10" height="10"/></g></defs><use href="#shape"/></svg>'))
        self.assertEqual(list(tree)[-1].get('href'), '#shape')
        self.assertIn('stroke: #123', list(tree)[0].text)


if __name__ == '__main__':
    unittest.main()
