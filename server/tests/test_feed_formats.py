import unittest
from datetime import UTC, datetime
from unittest.mock import patch

from nex.news_sources import parse_stories

NOW = datetime(2026, 11, 28, 12, tzinfo=UTC)


class FeedFormatTests(unittest.TestCase):
    def test_atom_uses_alternate_article_link_and_preserves_source(self):
        xml = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Ölçüm</title>
          <link rel="self" href="https://example.com/atom/1"/><link rel="alternate" href="https://example.com/s/1"/>
          <updated>2026-11-28T10:30:00Z</updated><summary>Yerel ölçüm.</summary>
          <source><title>Science Desk</title></source></entry></feed>"""
        row, = parse_stories(xml, "Science", None, NOW)
        self.assertEqual((row["title"], row["summary"], row["source"], row["url"]),
                         ("Ölçüm", "Yerel ölçüm.", "Science Desk", "https://example.com/s/1"))

    def test_rdf_dates_and_duplicate_story_ids_are_stable_across_formats(self):
        rdf = """<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
            xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">
          <item><title>One</title><link>https://example.com/one</link><dc:date>2026-11-28T09:00:00Z</dc:date>
          </item></rdf:RDF>"""
        rss = """<rss version="2.0"><channel><item><title>One</title><link>https://example.com/one</link>
          <pubDate>Sat, 28 Nov 2026 09:00:00 GMT</pubDate></item></channel></rss>"""
        first, = parse_stories(rdf, "Science", "Desk", NOW)
        other, = parse_stories(rss, "Science", "Desk", NOW)
        self.assertEqual(first, other)

    def test_filename_url_and_entity_are_never_fetched_by_the_parser(self):
        with patch("feedparser.http.get", side_effect=AssertionError):
            for body in ("/private/tmp/publisher.xml", "https://example.com/news.xml", '<!DOCTYPE x SYSTEM "private"><x/>'):
                self.assertEqual(parse_stories(body, "Science", "Desk", NOW), [])

    def test_legacy_publisher_encoding_survives_transport_and_uses_the_xml_declaration(self):
        title = "Işık ölçümü"
        for encoding in ("iso-8859-9", "utf-16"):
            xml = f"""<?xml version="1.0" encoding="{encoding}"?><rss version="2.0"><channel>
              <item><title>{title}</title><link>https://example.com/one</link>
              <pubDate>Sat, 28 Nov 2026 09:00:00 GMT</pubDate></item></channel></rss>"""
            row, = parse_stories(xml.encode(encoding), "Science", "Desk", NOW)
            self.assertEqual(row["title"], title)
