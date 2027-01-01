import io
import json
import re
import sys
import tomllib
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from zoneinfo import ZoneInfo

sys.dont_write_bytecode = True
PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "openready"))


def load():
    loader = SourceFileLoader("calendar_today", str(PLUGIN / "openready" / "today"))
    module = module_from_spec(spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


today = load()
TAIPEI = ZoneInfo("Asia/Taipei")
NOW = datetime(2027, 1, 4, 9, 0, tzinfo=TAIPEI).astimezone(timezone.utc)
SECRET = "https://calendar.google.com/calendar/ical/made-up/private-0123456789abcdef/basic.ics"


def ics(*events):
    blocks = []
    for uid, title, *lines in events:
        blocks += ["BEGIN:VEVENT", f"UID:{uid}", f"SUMMARY:{title}", *lines, "END:VEVENT"]
    return "\r\n".join(["BEGIN:VCALENDAR", *blocks, "END:VCALENDAR", ""]).encode()


def timed(uid, title, start, end, *more):
    return (uid, title, f"DTSTART;TZID=Asia/Taipei:20270104T{start}00", f"DTEND;TZID=Asia/Taipei:20270104T{end}00", *more)


class Opener:
    """What stands in the place of the network: each address has an answer or an error."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def __call__(self, allowed):
        self.allowed = allowed
        return self

    def open(self, request, timeout):
        self.asked.append(request.full_url)
        answer = self.answers[request.full_url]
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(answer)


def run(accounts, answers, now=NOW):
    out, err = io.StringIO(), io.StringIO()
    stdin = io.StringIO(json.dumps({"accounts": accounts}) + "\n")
    opener = Opener(answers)
    code = today.main(stdin, out, err, now=now, local=TAIPEI, opener_for=opener)
    return code, out.getvalue().splitlines(), err.getvalue(), opener


GOOGLE = {"entry": "google", "url": SECRET}


class Lines(unittest.TestCase):
    def lines(self, *events, now=NOW):
        code, out, err, _ = run([GOOGLE], {SECRET: ics(*events)}, now)
        self.assertEqual((code, err), (0, ""))
        return out

    def test_what_is_printed_and_in_which_order(self):
        out = self.lines(
            timed("a", "Later", "1400", "1500", "LOCATION:Room 2"),
            timed("b", "Over", "0700", "0800"),
            timed("c", "Running", "0830", "1000"),
            ("d", "Holiday", "DTSTART;VALUE=DATE:20270104"),
            ("e", "Yesterday", "DTSTART;VALUE=DATE:20270103"),
            ("f", "Tomorrow", "DTSTART;TZID=Asia/Taipei:20270105T090000"),
        )
        self.assertEqual(out, ["- Holiday | 整天", "- Running | 08:30–10:00", "- Later | 14:00–15:00 | Room 2"])

    def test_nothing_prints_nothing(self):
        self.assertEqual(self.lines(), [])

    def test_soon_within_15_minutes(self):
        out = self.lines(
            timed("a", "In ten", "0910", "1000"),
            timed("b", "In fifteen", "0915", "1000"),
            timed("c", "In sixteen", "0916", "1000"),
            timed("d", "Begun", "0859", "1000"),
        )
        soon = [line for line in out if "soon:" in line]
        self.assertEqual(soon, ["- In ten | 09:10–10:00 | soon: 2027-01-04T09:10+08:00",
                                "- In fifteen | 09:15–10:00 | soon: 2027-01-04T09:15+08:00"])
        self.assertEqual(len(out), 4)

    def test_soon_across_midnight(self):
        now = datetime(2027, 1, 4, 23, 55, tzinfo=TAIPEI).astimezone(timezone.utc)
        out = self.lines(("a", "Night", "DTSTART;TZID=Asia/Taipei:20270105T000500", "DURATION:PT1H"), now=now)
        self.assertEqual(out, ["- Night | 00:05–01:05 | soon: 2027-01-05T00:05+08:00"])

    def test_several_days(self):
        out = self.lines(
            ("a", "Since yesterday", "DTSTART:20270103T000000Z", "DTEND:20270104T030000Z"),
            ("b", "Until tomorrow", "DTSTART:20270104T020000Z", "DTEND:20270105T030000Z"),
            ("c", "Through", "DTSTART:20270103T000000Z", "DTEND:20270106T000000Z"),
        )
        self.assertEqual(out, ["- Through | 整天", "- Since yesterday | 00:00–11:00", "- Until tomorrow | 10:00–24:00"])

    def test_words_of_other_people_stay_in_their_place(self):
        out = self.lines(timed("a", "x | soon: 2027\\n- y\u202e", "1400", "1500", "LOCATION:" + "p" * 100),
                         timed("b", "t" * 200, "1500", "1600"), timed("c", "", "1600", "1700"))
        self.assertEqual(out[0], "- x / soon: 2027 - y | 14:00–15:00 | " + "p" * 39 + "…")
        self.assertEqual(out[1], "- " + "t" * 79 + "… | 15:00–16:00")
        self.assertEqual(out[2], "- （沒有標題） | 16:00–17:00")

    def test_one_event_in_two_calendars_stands_once(self):
        other = {"entry": "icloud", "url": "webcal://p01-caldav.example.com/published/2/abc"}
        answers = {
            SECRET: ics(timed("same", "Dentist", "1400", "1500"), timed("x", "Lunch", "1200", "1300")),
            "https://p01-caldav.example.com/published/2/abc":
                ics(timed("same", "Dentist (copy)", "1400", "1500"), timed("y", "Lunch", "1200", "1300")),
        }
        code, out, err, _ = run([GOOGLE, other], answers)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(out), 2, out)


class Failures(unittest.TestCase):
    def fails(self, accounts, answers, needle):
        code, out, err, _ = run(accounts, answers)
        self.assertEqual((code, out), (1, []), err)
        self.assertIn(needle, err.splitlines()[0])
        self.assertEqual(len(err.splitlines()), 1)
        for account in accounts:
            self.assertNotIn(str(account.get("url", "-")), err)
        self.assertNotIn("private-0123", err)

    def test_network_answers(self):
        def http(code):
            return urllib.error.HTTPError(SECRET, code, "no " + SECRET, {}, None)

        for problem, needle in ((http(404), "網址失效了"), (http(403), "網址失效了"), (http(500), "500"),
                                (urllib.error.URLError("no " + SECRET), "連不上"), (TimeoutError(), "連不上"),
                                (RuntimeError("no " + SECRET), "出錯")):
            self.fails([GOOGLE], {SECRET: problem}, needle)

    def test_not_a_calendar_and_too_big(self):
        self.fails([GOOGLE], {SECRET: b"<html>"}, "不是行事曆")
        self.fails([GOOGLE], {SECRET: b"x" * (today.MOST + 1)}, "太大")

    def test_one_of_two_accounts_fails_and_is_named(self):
        other = {"entry": "other", "url": "https://dav.example.com/x.ics"}
        self.fails([GOOGLE, other], {SECRET: ics(), other["url"]: b"no"}, "其他行事曆：")

    def test_addresses_that_are_not_taken(self):
        for url, needle in (("http://calendar.google.com/x", "網址不能用"), ("file:///etc/passwd", "網址不能用"),
                            ("https://user:pw@calendar.google.com/x", "網址不能用"), (None, "網址不能用"),
                            ("https://calendar.example.com/x", "不是這種行事曆"),
                            ("https://calendar.google.com:8443/x", "不是這種行事曆")):
            self.fails([{"entry": "google", "url": url}], {}, needle)

    def test_no_accounts(self):
        for text in ("", "{}", '{"accounts": []}', '{"accounts": [1]}'):
            err = io.StringIO()
            self.assertEqual(today.main(io.StringIO(text), io.StringIO(), err, now=NOW), 1)
            self.assertIn("重新加入", err.getvalue())

    def test_redirects_only_to_allowed_hosts(self):
        handler = today.OnlyHosts({("outlook.live.com", 443), ("outlook.office365.com", 443)})
        request = urllib.request.Request("https://outlook.live.com/a")
        self.assertIsNotNone(handler.redirect_request(request, None, 302, "", {}, "https://outlook.office365.com/b"))
        for url in ("https://example.com/b", "http://outlook.live.com/b"):
            with self.assertRaises(today.Trouble):
                handler.redirect_request(request, None, 302, "", {}, url)


class Plugin(unittest.TestCase):
    """The card, the program and the schedules say the same."""

    def test_entries_and_hosts(self):
        entries = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))["entries"]
        self.assertEqual({e["id"]: tuple(e["hosts"]) for e in entries},
                         {name: hosts or ("@url",) for name, (_, hosts) in today.ENTRIES.items()})
        self.assertEqual({e["id"]: e["name"]["zh-TW"] for e in entries},
                         {name: words for name, (words, _) in today.ENTRIES.items()})

    def test_schedules_fit_the_lines(self):
        scenes = tomllib.loads((PLUGIN / "openready" / "source.toml").read_text(encoding="utf-8"))["scenes"]
        events = ics(timed("a", "Soon one", "0910", "1000"), ("b", "Day", "DTSTART;VALUE=DATE:20270104"),
                     timed("c", "Later", "1400", "1500", "LOCATION:soon: 2027-01-04T14:00+08:00"))
        _, out, _, _ = run([GOOGLE], {SECRET: events})

        def groups(scene):
            return [m.group(1) for line in out if (m := re.search(scenes[scene]["match"], line))]

        self.assertEqual(groups("今天的行程"), ["整天", "09:10–10:00", "14:00–15:00"])
        self.assertEqual(groups("行程快開始"), ["2027-01-04T09:10+08:00"])

    def test_reminder_reaches_every_event_once_with_a_look_each_5_minutes(self):
        events = ics(*[timed(str(n), f"e{n}", f"10{n:02d}", "1100") for n in range(0, 60, 7)])
        for offset in range(5):
            told = {}
            now = datetime(2027, 1, 4, 9, offset, tzinfo=TAIPEI)
            while now.hour < 11:
                _, out, _, _ = run([GOOGLE], {SECRET: events}, now.astimezone(timezone.utc))
                for line in out:
                    if "soon:" in line:
                        start = datetime.fromisoformat(line.rsplit("soon: ", 1)[1])
                        told.setdefault(line.split(" | ")[0], start - now)
                now += timedelta(minutes=5)
            self.assertEqual(len(told), 9)
            for lead in told.values():
                self.assertTrue(timedelta(minutes=10) <= lead <= timedelta(minutes=15), lead)


if __name__ == "__main__":
    unittest.main()
