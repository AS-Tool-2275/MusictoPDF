import unittest

from lxml import etree

from musicxml_utils import (
    child_elements,
    element_text,
    first_child,
    local_name,
    nonempty_element_text,
)


class MusicXmlUtilsTests(unittest.TestCase):
    def setUp(self):
        self.root = etree.fromstring(
            b'<score xmlns="http://www.musicxml.org/ns/musicxml">'
            b'<part><measure><note><pitch><step>C</step></pitch></note>'
            b'<note><rest/></note></measure></part></score>'
        )

    def test_local_name_is_namespace_independent(self):
        self.assertEqual(local_name(self.root), "score")

    def test_first_child_uses_direct_children_and_local_names(self):
        part = first_child(self.root, "part")
        self.assertIsNotNone(part)
        self.assertEqual(local_name(first_child(part, "measure")), "measure")
        self.assertIsNone(first_child(None, "part"))

    def test_child_elements_returns_all_direct_matches(self):
        measure = first_child(first_child(self.root, "part"), "measure")
        self.assertEqual(len(child_elements(measure, "note")), 2)
        self.assertEqual(child_elements(None, "note"), [])

    def test_text_fallback_semantics_are_explicit(self):
        empty = etree.Element("empty")
        self.assertEqual(element_text(None, "fallback"), "fallback")
        self.assertEqual(element_text(empty, "fallback"), "")
        self.assertEqual(nonempty_element_text(empty, "fallback"), "fallback")
        self.assertEqual(element_text(etree.fromstring(b"<x>  C  </x>")), "C")


if __name__ == "__main__":
    unittest.main()
