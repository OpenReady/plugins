"""Read an RSS 2.0 or Atom feed, and find the feed of a web page. Standard library only."""

import codecs
import re
import xml.etree.ElementTree as ElementTree
from collections import namedtuple
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from xml.parsers import expat

Item = namedtuple("Item", "title link when")  # link can be "", when can be None

ATOM = "{http://www.w3.org/2005/Atom}"
RSS1 = "{http://purl.org/rss/1.0/}"
DC = "{http://purl.org/dc/elements/1.1/}"
FEED_TYPES = ("application/rss+xml", "application/atom+xml")


class NotAFeed(Exception):
    pass


def refuse_entities(*_):
    raise NotAFeed("entities")


def parse_xml(data):
    """The root element. A DOCTYPE with entities is refused: a small file can make them fill the memory."""
    # expat does not read encodings of several bytes, such as Big5.
    declared = re.match(rb"""(?:\xef\xbb\xbf)?\s*<\?xml[^>]*?encoding=["']([A-Za-z0-9._-]+)["']""", data)
    try:
        if declared:
            name = codecs.lookup(declared.group(1).decode("ascii")).name
            if name not in ("utf-8", "iso8859-1", "ascii") and not name.startswith("utf-16"):
                text = data.decode(name, errors="replace")
                data = re.sub(r"""\sencoding=["'][^"']*["']""", "", text, count=1).encode("utf-8")
        data = data.lstrip()  # some feeds begin with empty lines
        check = expat.ParserCreate()
        check.EntityDeclHandler = refuse_entities
        check.UnparsedEntityDeclHandler = refuse_entities
        check.Parse(data, True)
        return ElementTree.fromstring(data)
    except (expat.ExpatError, ElementTree.ParseError, LookupError, ValueError) as error:
        raise NotAFeed(str(error)) from None


def text_of(element, *names):
    for name in names:
        found = element.find(name)
        if found is not None:
            text = "".join(found.itertext()).strip()
            if text:
                return text
    return ""


def parse_time(text):
    """A time of RSS (RFC 822) or of Atom (ISO), with a zone. None when it is neither."""
    if not text:
        return None
    try:
        if re.match(r"\d{4}-\d\d-\d\d", text):
            # Python 3.10 reads neither Z nor every number of digits in the fraction.
            text = re.sub(r"\.\d+", "", text.replace("Z", "+00:00").replace("z", "+00:00"))
            when = datetime.fromisoformat(text)
        else:
            when = parsedate_to_datetime(text)
    except (ValueError, TypeError, OverflowError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def atom_link(entry):
    for link in entry.findall(ATOM + "link"):
        if link.get("rel", "alternate") == "alternate" and link.get("href"):
            return link.get("href").strip()
    return ""


def parse_feed(data):
    """(title of the site, items in the order of the file)"""
    root = parse_xml(data)
    items = []
    if root.tag == ATOM + "feed":
        for entry in root.findall(ATOM + "entry"):
            when = parse_time(text_of(entry, ATOM + "published", ATOM + "updated"))
            items.append(Item(text_of(entry, ATOM + "title"), atom_link(entry), when))
        return text_of(root, ATOM + "title"), items
    if root.tag == "rss":
        channel, space = root.find("channel"), ""
        found = channel.findall("item") if channel is not None else []
    elif root.tag.endswith("}RDF"):  # RSS 1.0
        channel, space = root.find(RSS1 + "channel"), RSS1
        found = root.findall(RSS1 + "item")
    else:
        raise NotAFeed(root.tag)
    if channel is None:
        raise NotAFeed("no channel")
    for item in found:
        link = text_of(item, space + "link")
        guid = item.find("guid")
        if not link and guid is not None and guid.get("isPermaLink", "true") != "false":
            link = (guid.text or "").strip()
        when = parse_time(text_of(item, "pubDate", DC + "date"))
        items.append(Item(text_of(item, space + "title"), link, when))
    return text_of(channel, space + "title"), items


class Head(HTMLParser):
    def __init__(self):
        super().__init__()
        self.feeds = []

    def handle_starttag(self, tag, attrs):
        found = {key: value or "" for key, value in attrs}
        if (tag == "link" and "alternate" in found.get("rel", "").lower().split()
                and found.get("type", "").strip().lower() in FEED_TYPES and found.get("href", "").strip()):
            self.feeds.append(found["href"].strip())


def feed_links(data):
    """The feed addresses that a web page offers, in its order."""
    parser = Head()
    parser.feed(data.decode("utf-8", errors="replace"))
    parser.close()
    return parser.feeds
