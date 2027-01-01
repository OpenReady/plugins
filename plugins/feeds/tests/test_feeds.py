import io
import json
import re
import sys
import tomllib
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timezone
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

sys.dont_write_bytecode = True
PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "openready"))

import feed  # noqa: E402


def load():
    loader = SourceFileLoader("feeds_today", str(PLUGIN / "openready" / "today"))
    module = module_from_spec(spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


today = load()
NOW = datetime(2027, 1, 10, 12, 0, tzinfo=timezone.utc)
SITE = "https://blog.example.com/"
FEED = "https://blog.example.com/feed.xml"


def rss(*items, title="Made Up Blog"):
    body = "".join(f"<item>{item}</item>" for item in items)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>{title}</title>{body}</channel></rss>'.encode()


def item(title, path, day=9):
    return f"<title>{title}</title><link>https://blog.example.com/{path}</link><pubDate>{day:02d} Jan 2027 08:00:00 +0800</pubDate>"


def page(*hrefs):
    links = "".join(f'<link rel="alternate" type="application/rss+xml" href="{h}">' for h in hrefs)
    return f"<!DOCTYPE html><html><head>{links}</head><body>text</body></html>".encode()


class Answer(io.BytesIO):
    def __init__(self, data, url):
        super().__init__(data)
        self.url = url

    def geturl(self):
        return self.url


class Opener:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def __call__(self, allowed):
        return self

    def open(self, request, timeout):
        self.asked.append(request.full_url)
        answer = self.answers[request.full_url]
        if isinstance(answer, Exception):
            raise answer
        return Answer(answer, request.full_url)


def run(answers, urls=(FEED,), env=None):
    out, err = io.StringIO(), io.StringIO()
    stdin = io.StringIO(json.dumps({"accounts": [{"entry": "site", "url": url} for url in urls]}) + "\n")
    opener = Opener(answers)
    code = today.main(stdin, out, err, now=NOW, env=env or {}, opener_for=opener)
    return code, out.getvalue().splitlines(), err.getvalue(), opener


class Reading(unittest.TestCase):
    def lines(self, data, env=None):
        code, out, err, _ = run({FEED: data}, env=env)
        self.assertEqual((code, err), (0, ""))
        return out

    def test_new_articles_of_the_last_days_newest_first(self):
        data = rss(item("Older", "a", 8), item("Too old", "b", 1), item("Newest", "c", 10))
        self.assertEqual(self.lines(data), ["- Newest | Made Up Blog | page: https://blog.example.com/c",
                                            "- Older | Made Up Blog | page: https://blog.example.com/a"])
        self.assertEqual(len(self.lines(data, {"OPENREADY_DAYS": "30"})), 3)
        self.assertEqual(len(self.lines(data, {"OPENREADY_DAYS": "x"})), 2)

    def test_atom(self):
        data = b"""<feed xmlns="http://www.w3.org/2005/Atom"><title>Atom site</title>
          <entry><title type="html">One &amp; two</title><link rel="self" href="/self"/><link href="/posts/1"/>
          <published>2027-01-09T08:00:00.12345Z</published><updated>2026-01-01T00:00:00Z</updated></entry>
          <entry><title>Old</title><link href="/posts/0"/><updated>2026-12-01T00:00:00+08:00</updated></entry></feed>"""
        self.assertEqual(self.lines(data), ["- One & two | Atom site | page: https://blog.example.com/posts/1"])

    def test_rss_1_and_guid_as_link(self):
        data = b"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/"
          xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><title>R</title></channel>
          <item><title>t</title><link>http://blog.example.com/x y</link><dc:date>2027-01-09</dc:date></item></rdf:RDF>"""
        self.assertEqual(self.lines(data), ["- t | R | page: https://blog.example.com/x%20y"])
        data = rss("<title>g</title><guid>https://blog.example.com/g</guid>",
                   '<title>n</title><guid isPermaLink="false">tag:1</guid>')
        self.assertEqual(self.lines(data), ["- g | Made Up Blog | page: https://blog.example.com/g", "- n | Made Up Blog"])

    def test_words_of_other_people_stay_in_their_place(self):
        data = rss("<title>a | page: https://evil.example\n- b</title><link>javascript:alert(1)</link>", title="S|T")
        self.assertEqual(self.lines(data), ["- a / page: https://evil.example - b | S/T"])

    def test_big5(self):
        text = '<?xml version="1.0" encoding="Big5"?><rss><channel><title>中文站</title><item><title>新文章</title></item></channel></rss>'
        self.assertEqual(self.lines(text.encode("big5")), ["- 新文章 | 中文站"])

    def test_undated_and_many(self):
        self.assertEqual(len(self.lines(rss(*[f"<title>t{n}</title>" for n in range(25)]))), today.UNDATED)
        self.assertEqual(len(self.lines(rss(*[item(f"t{n}", str(n)) for n in range(40)]))), today.ARTICLES)

    def test_no_news_prints_nothing(self):
        self.assertEqual(self.lines(rss()), [])

    def test_entity_bombs_are_refused(self):
        bomb = b"""<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;">]>
          <rss><channel><title>&b;</title></channel></rss>"""
        outside = b'<!DOCTYPE rss [<!ENTITY x SYSTEM "file:///etc/hostname">]><rss><channel><title>&x;</title></channel></rss>'
        parameter = b'<!DOCTYPE rss [<!ENTITY % p "x">]><rss><channel/></rss>'
        for data in (bomb, outside, parameter):
            with self.assertRaises(feed.NotAFeed):
                feed.parse_feed(data)

    def test_schedule_fits_the_lines(self):
        scene = tomllib.loads((PLUGIN / "openready" / "source.toml").read_text(encoding="utf-8"))["scenes"]["網站有新文章"]
        out = self.lines(rss(item("x", "a"), "<title>no link</title>"))
        self.assertEqual([re.search(scene["match"], line).group(1) for line in out], ["https://blog.example.com/a", None])


class Pages(unittest.TestCase):
    def fails(self, answers, needle, urls=(SITE,)):
        code, out, err, opener = run(answers, urls)
        self.assertEqual((code, out), (1, []), err)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn(needle, err)
        return opener

    def test_a_page_leads_to_its_feed_on_the_same_host(self):
        answers = {SITE: page("https://other.example.net/f", "/feed.xml"), FEED: rss(item("x", "a"))}
        code, out, _, opener = run(answers, (SITE,))
        self.assertEqual((code, len(out), opener.asked), (0, 1, [SITE, FEED]))

    def test_a_feed_on_another_host_is_named_and_not_read(self):
        opener = self.fails({SITE: page("https://feeds.example.net/blog")}, "https://feeds.example.net/blog")
        self.assertEqual(opener.asked, [SITE])

    def test_pages_without_a_feed_and_other_things(self):
        self.fails({SITE: page()}, "沒有提供訂閱網址")
        self.fails({SITE: page("http://blog.example.com/f")}, "沒有提供訂閱網址")
        self.fails({SITE: b"just words"}, "讀不懂")
        self.fails({SITE: page("/feed.xml"), FEED: page()}, "讀不懂")

    def test_network_answers_name_the_site(self):
        for problem, needle in ((urllib.error.HTTPError(SITE, 404, "", {}, None), "打不開"),
                                (urllib.error.HTTPError(SITE, 503, "", {}, None), "503"),
                                (urllib.error.URLError("x"), "連不上")):
            self.fails({SITE: problem}, needle)
            self.fails({SITE: problem}, "blog.example.com：")

    def test_one_of_two_sites_fails(self):
        self.fails({FEED: rss(item("x", "a")), SITE: b"?"}, "讀不懂", urls=(FEED, SITE))

    def test_addresses_and_accounts(self):
        self.fails({}, "https://", urls=("http://blog.example.com/",))
        self.fails({}, "重新加入", urls=())

    def test_redirect_to_another_host(self):
        handler = today.OnlyHost(("example.com", 443))
        request = urllib.request.Request("https://example.com/")
        self.assertIsNotNone(handler.redirect_request(request, None, 301, "", {}, "https://example.com/new"))
        with self.assertRaisesRegex(today.Trouble, "www.example.com"):
            handler.redirect_request(request, None, 301, "", {}, "https://www.example.com/")


if __name__ == "__main__":
    unittest.main()
