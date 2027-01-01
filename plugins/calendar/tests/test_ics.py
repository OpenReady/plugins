import random
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "openready"))

import ics  # noqa: E402

UTC = timezone.utc
TAIPEI = ZoneInfo("Asia/Taipei")
DAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")


def calendar(*blocks):
    text = "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", *blocks, "END:VCALENDAR", ""])
    return text.encode("utf-8")


def event(*lines, uid="a", summary="Made up"):
    return "\r\n".join(["BEGIN:VEVENT", f"UID:{uid}", f"SUMMARY:{summary}", *lines, "END:VEVENT"])


def read(data, first, last=None, local=TAIPEI):
    return sorted(ics.events(data, first, last or first, local=local), key=lambda e: str(e.start))


def utc(*parts):
    return datetime(*parts, tzinfo=UTC)


def starts(data, first, last, local=TAIPEI):
    """The dates on which the events of these days start, as the local zone sees them."""
    found = []
    for one in read(data, first, last, local):
        day = one.start if one.all_day else one.start.astimezone(local).date()
        if first <= day <= last:
            found.append(day)
    return sorted(found)


class Text(unittest.TestCase):
    def test_folded_lines_and_escapes(self):
        summary = "一個很長的標題".encode("utf-8")
        data = calendar(event("DTSTART:20270104T010000Z", "LOCATION:Room\\, 2\\; left\\nup\\\\x", summary="X"))
        # a fold in the middle of one letter
        data = data.replace(b"SUMMARY:X", b"SUMMARY:" + summary[:4] + b"\r\n " + summary[4:])
        one = read(data, date(2027, 1, 4))[0]
        self.assertEqual(one.title, "一個很長的標題")
        self.assertEqual(one.place, "Room, 2; left\nup\\x")

    def test_parameters_with_quotes(self):
        data = calendar(event('DTSTART;X-A="a:b;c";TZID=Asia/Taipei:20270104T090000'))
        self.assertEqual(read(data, date(2027, 1, 4))[0].start, utc(2027, 1, 4, 1))

    def test_alarm_does_not_change_the_event(self):
        data = calendar(event("DTSTART:20270104T010000Z", "BEGIN:VALARM", "SUMMARY:alarm", "DURATION:PT5M", "END:VALARM"))
        one = read(data, date(2027, 1, 4))[0]
        self.assertEqual((one.title, one.end), ("Made up", one.start))

    def test_not_a_calendar(self):
        for data in (b"", b"<html>no</html>", b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\n", b"BEGIN:VCALENDAR\r\nEND:VEVENT\r\n"):
            with self.assertRaises(ics.NotACalendar):
                ics.events(data, date(2027, 1, 4), date(2027, 1, 4))

    def test_one_broken_event_does_not_hide_the_others(self):
        data = calendar(event("DTSTART:nonsense", uid="b"), event("SUMMARY:no start", uid="c"), event("DTSTART:20270104T010000Z"))
        self.assertEqual(len(read(data, date(2027, 1, 4))), 1)


class Times(unittest.TestCase):
    def one(self, *lines, extra=(), local=TAIPEI, day=date(2027, 7, 5)):
        found = read(calendar(*extra, event(*lines)), day, local=local)
        self.assertEqual(len(found), 1, found)
        return found[0]

    def test_utc_floating_and_named_zone(self):
        self.assertEqual(self.one("DTSTART:20270705T010000Z").start, utc(2027, 7, 5, 1))
        self.assertEqual(self.one("DTSTART:20270705T090000").start, utc(2027, 7, 5, 1))
        self.assertEqual(self.one("DTSTART;TZID=America/New_York:20270705T090000").start, utc(2027, 7, 5, 13))
        self.assertEqual(self.one("DTSTART;TZID=/example.org/x/Europe/Berlin:20270705T090000").start, utc(2027, 7, 5, 7))

    def test_windows_zone_names(self):
        for name, hour in (("Taipei Standard Time", 1), ("W. Europe Standard Time", 7), ("Pacific Standard Time", 16)):
            self.assertEqual(self.one(f"DTSTART;TZID={name}:20270705T090000").start, utc(2027, 7, 5, hour))
        for name in ics.WINDOWS.values():
            self.assertIsNotNone(ics.named_zone(name), name)

    def test_zone_of_the_file(self):
        zone = "\r\n".join([
            "BEGIN:VTIMEZONE", "TZID:Made Up Time",
            "BEGIN:STANDARD", "DTSTART:16011028T030000", "RRULE:FREQ=YEARLY;BYDAY=-1SU;BYMONTH=10",
            "TZOFFSETFROM:+0200", "TZOFFSETTO:+0100", "END:STANDARD",
            "BEGIN:DAYLIGHT", "DTSTART:16010325T020000", "RRULE:FREQ=YEARLY;BYDAY=-1SU;BYMONTH=3",
            "TZOFFSETFROM:+0100", "TZOFFSETTO:+0200", "END:DAYLIGHT", "END:VTIMEZONE"])
        berlin = ZoneInfo("Europe/Berlin")
        for month, day in ((1, 4), (3, 27), (3, 29), (7, 5), (10, 30), (11, 1)):
            found = self.one(f"DTSTART;TZID=Made Up Time:2027{month:02d}{day:02d}T090000", extra=[zone],
                             day=date(2027, month, day))
            self.assertEqual(found.start, datetime(2027, month, day, 9, tzinfo=berlin).astimezone(UTC))

    def test_zone_of_the_file_with_rules_that_ended(self):
        zone = "\r\n".join([
            "BEGIN:VTIMEZONE", "TZID:Old",
            "BEGIN:DAYLIGHT", "DTSTART:19700329T020000", "RRULE:FREQ=YEARLY;BYDAY=-1SU;BYMONTH=3;UNTIL=19800330T000000Z",
            "TZOFFSETFROM:+0800", "TZOFFSETTO:+0900", "END:DAYLIGHT",
            "BEGIN:STANDARD", "DTSTART:19701025T030000", "RRULE:FREQ=YEARLY;BYDAY=-1SU;BYMONTH=10;UNTIL=19801026T000000Z",
            "TZOFFSETFROM:+0900", "TZOFFSETTO:+0800", "END:STANDARD", "END:VTIMEZONE"])
        self.assertEqual(self.one("DTSTART;TZID=Old:20270705T090000", extra=[zone]).start, utc(2027, 7, 5, 1))

    def test_unknown_zone_is_the_zone_here(self):
        self.assertEqual(self.one("DTSTART;TZID=Nowhere:20270705T090000").start, utc(2027, 7, 5, 1))

    def test_all_day_end_and_duration(self):
        one = self.one("DTSTART;VALUE=DATE:20270704", "DTEND;VALUE=DATE:20270707")
        self.assertEqual((one.all_day, one.start, one.end), (True, date(2027, 7, 4), date(2027, 7, 7)))
        self.assertEqual(self.one("DTSTART;VALUE=DATE:20270705").end, date(2027, 7, 6))
        self.assertEqual(self.one("DTSTART;VALUE=DATE:20270705", "DURATION:P1W").end, date(2027, 7, 12))
        one = self.one("DTSTART:20270705T010000Z", "DURATION:P1DT1H30M")
        self.assertEqual(one.end, utc(2027, 7, 6, 2, 30))


class Repeats(unittest.TestCase):
    def test_every_day_with_count_and_exceptions(self):
        data = calendar(event("DTSTART;TZID=Asia/Taipei:20270101T090000", "RRULE:FREQ=DAILY;COUNT=5",
                              "EXDATE;TZID=Asia/Taipei:20270102T090000,20270104T090000"))
        self.assertEqual(starts(data, date(2026, 12, 1), date(2027, 2, 1)),
                         [date(2027, 1, 1), date(2027, 1, 3), date(2027, 1, 5)])

    def test_until_is_counted_in(self):
        for until in ("20270103T010000Z", "20270103"):
            data = calendar(event("DTSTART;TZID=Asia/Taipei:20270101T090000", f"RRULE:FREQ=DAILY;UNTIL={until}"))
            self.assertEqual(len(starts(data, date(2027, 1, 1), date(2027, 1, 20))), 3, until)
        data = calendar(event("DTSTART;TZID=Asia/Taipei:20270101T090000", "RRULE:FREQ=DAILY;UNTIL=20270103T005959Z"))
        self.assertEqual(len(starts(data, date(2027, 1, 1), date(2027, 1, 20))), 2)

    def test_dtstart_is_the_first_even_when_the_rule_does_not_name_it(self):
        data = calendar(event("DTSTART;VALUE=DATE:20270101", "RRULE:FREQ=WEEKLY;BYDAY=MO;COUNT=3"))
        self.assertEqual(starts(data, date(2027, 1, 1), date(2027, 3, 1)),
                         [date(2027, 1, 1), date(2027, 1, 4), date(2027, 1, 11)])

    def test_months_and_years(self):
        def of(start, rule, last=date(2029, 12, 31)):
            data = calendar(event(f"DTSTART;VALUE=DATE:{start}", f"RRULE:{rule}"))
            return [d.isoformat() for d in starts(data, date(2027, 1, 1), last)]

        self.assertEqual(of("20270131", "FREQ=MONTHLY;COUNT=3"), ["2027-01-31", "2027-03-31", "2027-05-31"])
        self.assertEqual(of("20270131", "FREQ=MONTHLY;BYMONTHDAY=-1;COUNT=3"), ["2027-01-31", "2027-02-28", "2027-03-31"])
        self.assertEqual(of("20270112", "FREQ=MONTHLY;BYDAY=2TU;COUNT=3"), ["2027-01-12", "2027-02-09", "2027-03-09"])
        self.assertEqual(of("20270129", "FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1;COUNT=3"),
                         ["2027-01-29", "2027-02-26", "2027-03-31"])
        self.assertEqual(of("20270101", "FREQ=YEARLY;COUNT=3"), ["2027-01-01", "2028-01-01", "2029-01-01"])
        self.assertEqual(of("20280229", "FREQ=YEARLY;COUNT=2", date(2033, 1, 1)), ["2028-02-29", "2032-02-29"])
        self.assertEqual(of("20270509", "FREQ=YEARLY;BYMONTH=5;BYDAY=2SU;COUNT=2"), ["2027-05-09", "2028-05-14"])
        self.assertEqual(of("20270517", "FREQ=YEARLY;BYDAY=20MO;COUNT=2"), ["2027-05-17", "2028-05-15"])

    def test_old_series_and_impossible_rules(self):
        data = calendar(event("DTSTART:19900101T010000Z", "RRULE:FREQ=DAILY"))
        self.assertEqual(starts(data, date(2027, 1, 4), date(2027, 1, 4)), [date(2027, 1, 4)])
        data = calendar(event("DTSTART;VALUE=DATE:20270101", "RRULE:FREQ=MONTHLY;BYMONTHDAY=30;BYMONTH=2"))
        self.assertEqual(starts(data, date(2027, 1, 2), date(2030, 1, 1)), [])

    def test_rules_that_are_not_understood_give_the_first_time_only(self):
        for rule in ("FREQ=HOURLY", "FREQ=YEARLY;BYWEEKNO=3", "nonsense", "FREQ=DAILY;BYDAY=XX"):
            data = calendar(event("DTSTART;VALUE=DATE:20270104", f"RRULE:{rule}"))
            self.assertEqual(starts(data, date(2027, 1, 1), date(2027, 2, 1)), [date(2027, 1, 4)], rule)

    def test_summer_time_keeps_the_wall_time(self):
        data = calendar(event("DTSTART;TZID=America/New_York:20270308T090000", "RRULE:FREQ=WEEKLY;COUNT=2"))
        found = read(data, date(2027, 3, 1), date(2027, 3, 30))
        self.assertEqual([e.start for e in found], [utc(2027, 3, 8, 14), utc(2027, 3, 15, 13)])

    def test_extra_days(self):
        data = calendar(event("DTSTART:20270104T010000Z", "DTEND:20270104T020000Z", "RDATE:20270110T030000Z",
                              "RDATE;VALUE=PERIOD:20270111T030000Z/PT3H"))
        found = read(data, date(2027, 1, 1), date(2027, 1, 31))
        self.assertEqual([(e.start.day, e.end - e.start) for e in found],
                         [(4, timedelta(hours=1)), (10, timedelta(hours=1)), (11, timedelta(hours=3))])

    def test_changed_and_cancelled_instances(self):
        series = event("DTSTART;TZID=Asia/Taipei:20270104T090000", "RRULE:FREQ=DAILY;COUNT=4")
        moved = event("RECURRENCE-ID;TZID=Asia/Taipei:20270105T090000", "DTSTART;TZID=Asia/Taipei:20270120T150000",
                      summary="Moved")
        gone = event("RECURRENCE-ID:20270106T010000Z", "DTSTART:20270106T010000Z", "STATUS:CANCELLED")
        data = calendar(series, moved, gone)
        self.assertEqual(starts(data, date(2027, 1, 1), date(2027, 1, 31)),
                         [date(2027, 1, 4), date(2027, 1, 7), date(2027, 1, 20)])
        self.assertEqual([e.title for e in read(data, date(2027, 1, 20))], ["Moved"])
        self.assertEqual(read(data, date(2027, 1, 5)), [e for e in read(data, date(2027, 1, 5)) if e.start.day != 5])

    def test_instance_moved_into_the_days_from_far_away(self):
        series = event("DTSTART;VALUE=DATE:20270104", "RRULE:FREQ=WEEKLY")
        moved = event("RECURRENCE-ID;VALUE=DATE:20270503", "DTSTART;VALUE=DATE:20270106")
        self.assertEqual(starts(calendar(series, moved), date(2027, 1, 6), date(2027, 1, 6)), [date(2027, 1, 6)])

    def test_cancelled_event(self):
        data = calendar(event("DTSTART:20270104T010000Z", "RRULE:FREQ=DAILY", "STATUS:CANCELLED"))
        self.assertEqual(read(data, date(2027, 1, 4)), [])

    def test_instance_that_began_days_ago(self):
        data = calendar(event("DTSTART;VALUE=DATE:20270101", "DURATION:P5D", "RRULE:FREQ=WEEKLY"))
        found = read(data, date(2027, 1, 12))
        self.assertIn((date(2027, 1, 8), date(2027, 1, 13)), [(e.start, e.end) for e in found])


def naive(rule, start, last):
    """The same rules once more, the slow way: look at every single day and ask whether it belongs."""
    freq, step = rule["FREQ"], rule.get("INTERVAL", 1)
    wkst = DAYS.index(rule.get("WKST", "MO"))
    wanted = [(int(v[:-2] or 0), DAYS.index(v[-2:])) for v in rule.get("BYDAY", [])]
    monthdays, bymonth = rule.get("BYMONTHDAY", []), rule.get("BYMONTH", [])

    def every(first, end):
        while first <= end:
            yield first
            first += timedelta(days=1)

    def week_of(day):
        while day.weekday() != wkst:
            day -= timedelta(days=1)
        return day

    def period(day):
        if freq == "DAILY":
            return day
        if freq == "WEEKLY":
            return week_of(day)
        return (day.year, day.month) if freq == "MONTHLY" else day.year

    def in_step(day):
        if freq == "DAILY":
            return (day - start).days % step == 0
        if freq == "WEEKLY":
            return (week_of(day) - week_of(start)).days // 7 % step == 0
        if freq == "MONTHLY":
            return ((day.year - start.year) * 12 + day.month - start.month) % step == 0
        return (day.year - start.year) % step == 0

    @lru_cache(maxsize=None)
    def days_of(year, month):
        return [d for d in every(date(year, 1, 1), date(year, 12, 31)) if month is None or d.month == month]

    def scope(day):
        """The days within which the n-th weekday is counted."""
        return days_of(day.year, None if freq == "YEARLY" and not bymonth else day.month)

    def matches(day):
        if bymonth and day.month not in bymonth:
            return False
        if monthdays:
            length = len(days_of(day.year, day.month))
            if day.day not in monthdays and day.day - length - 1 not in monthdays:
                return False
        if wanted:
            same = [d for d in scope(day) if d.weekday() == day.weekday()]
            numbers = (0, same.index(day) + 1, same.index(day) - len(same))
            if not any(w == day.weekday() and n in numbers for n, w in wanted):
                return False
        elif freq == "WEEKLY" and day.weekday() != start.weekday():
            return False
        elif freq in ("MONTHLY", "YEARLY") and not monthdays and day.day != start.day:
            return False
        if freq == "YEARLY" and not bymonth and not wanted and not monthdays and day.month != start.month:
            return False
        return True

    first = date(start.year, 1, 1)
    days = [d for d in every(first, date(last.year, 12, 31)) if in_step(d) and matches(d)]
    if "BYSETPOS" in rule:
        groups = {}
        for d in days:
            groups.setdefault(period(d), []).append(d)
        days = sorted({g[p - 1 if p > 0 else p] for g in groups.values() for p in rule["BYSETPOS"] if abs(p) <= len(g)})
    out = [start] + [d for d in days if d > start]
    return [d for d in out[:rule.get("COUNT")] if d <= last]


def random_rule(dice):
    rule = {"FREQ": dice.choice(["DAILY", "WEEKLY", "MONTHLY", "YEARLY"])}
    freq = rule["FREQ"]
    if dice.random() < 0.5:
        rule["INTERVAL"] = dice.randint(2, 3)
    if freq == "WEEKLY":
        rule["WKST"] = dice.choice(DAYS)
    if dice.random() < 0.6:
        chosen = dice.sample(DAYS, dice.randint(1, 3))
        if freq in ("MONTHLY", "YEARLY") and dice.random() < 0.5:
            chosen = [str(dice.choice([1, 2, 3, -1, -2, 5])) + day for day in chosen]
        rule["BYDAY"] = chosen
    if freq in ("MONTHLY", "YEARLY") and dice.random() < 0.3:
        rule["BYMONTHDAY"] = dice.sample([1, 2, 13, 28, 29, 30, 31, -1, -2, -30], 2)
    if dice.random() < 0.3:
        rule["BYMONTH"] = sorted(dice.sample(range(1, 13), dice.randint(1, 4)))
    if freq != "DAILY" and "BYDAY" in rule and dice.random() < 0.3:
        rule["BYSETPOS"] = [dice.choice([1, 2, -1, -2])]
    if dice.random() < 0.3:
        rule["COUNT"] = dice.randint(1, 20)
    return rule


def written(rule):
    return ";".join(f"{k}={','.join(map(str, v)) if isinstance(v, list) else v}" for k, v in rule.items())


class AgainstTheSlowWay(unittest.TestCase):
    def test_random_rules(self):
        dice = random.Random(20270101)
        for number in range(250):
            rule = random_rule(dice)
            start = date(2025, 1, 1) + timedelta(days=dice.randint(0, 700))
            last = start + timedelta(days=dice.choice([40, 200, 500]))
            mine = list(ics.occurrences(ics.parse_rule(written(rule)), start, last))
            self.assertEqual(mine, naive(rule, start, last), f"#{number} {written(rule)} from {start} to {last}")


if __name__ == "__main__":
    unittest.main()
