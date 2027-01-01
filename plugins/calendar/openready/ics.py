"""Read an iCalendar file (RFC 5545), with the standard library only."""

import calendar as months
import re
from collections import namedtuple
from datetime import date, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo

# start and end are dates for a whole day (end is the day after), else times in UTC.
Event = namedtuple("Event", "uid title place all_day start end")

WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
PERIODS = 100_000  # no rule goes on for longer than this

# Outlook writes Windows names of zones.
WINDOWS = {
    "Afghanistan Standard Time": "Asia/Kabul",
    "AUS Eastern Standard Time": "Australia/Sydney",
    "AUS Central Standard Time": "Australia/Darwin",
    "Alaskan Standard Time": "America/Anchorage",
    "Arab Standard Time": "Asia/Riyadh",
    "Arabian Standard Time": "Asia/Dubai",
    "Argentina Standard Time": "America/Argentina/Buenos_Aires",
    "Atlantic Standard Time": "America/Halifax",
    "Bangladesh Standard Time": "Asia/Dhaka",
    "Central America Standard Time": "America/Guatemala",
    "Central Europe Standard Time": "Europe/Budapest",
    "Central European Standard Time": "Europe/Warsaw",
    "Central Standard Time": "America/Chicago",
    "Central Standard Time (Mexico)": "America/Mexico_City",
    "China Standard Time": "Asia/Shanghai",
    "E. Australia Standard Time": "Australia/Brisbane",
    "E. Europe Standard Time": "Europe/Chisinau",
    "E. South America Standard Time": "America/Sao_Paulo",
    "Eastern Standard Time": "America/New_York",
    "Egypt Standard Time": "Africa/Cairo",
    "FLE Standard Time": "Europe/Helsinki",
    "GMT Standard Time": "Europe/London",
    "GTB Standard Time": "Europe/Bucharest",
    "Greenwich Standard Time": "Atlantic/Reykjavik",
    "Hawaiian Standard Time": "Pacific/Honolulu",
    "India Standard Time": "Asia/Kolkata",
    "Iran Standard Time": "Asia/Tehran",
    "Israel Standard Time": "Asia/Jerusalem",
    "Korea Standard Time": "Asia/Seoul",
    "Mountain Standard Time": "America/Denver",
    "Myanmar Standard Time": "Asia/Yangon",
    "Nepal Standard Time": "Asia/Kathmandu",
    "New Zealand Standard Time": "Pacific/Auckland",
    "Pacific Standard Time": "America/Los_Angeles",
    "Pakistan Standard Time": "Asia/Karachi",
    "Romance Standard Time": "Europe/Paris",
    "Russian Standard Time": "Europe/Moscow",
    "SA Pacific Standard Time": "America/Bogota",
    "SE Asia Standard Time": "Asia/Bangkok",
    "Singapore Standard Time": "Asia/Singapore",
    "South Africa Standard Time": "Africa/Johannesburg",
    "Sri Lanka Standard Time": "Asia/Colombo",
    "Taipei Standard Time": "Asia/Taipei",
    "Tokyo Standard Time": "Asia/Tokyo",
    "Turkey Standard Time": "Europe/Istanbul",
    "US Eastern Standard Time": "America/Indiana/Indianapolis",
    "US Mountain Standard Time": "America/Phoenix",
    "UTC": "Etc/UTC",
    "Vietnam Standard Time": "Asia/Bangkok",
    "W. Australia Standard Time": "Australia/Perth",
    "W. Europe Standard Time": "Europe/Berlin",
    "West Asia Standard Time": "Asia/Tashkent",
    "West Pacific Standard Time": "Pacific/Port_Moresby",
}


class NotACalendar(Exception):
    pass


# --- lines and components

class Component:
    def __init__(self, name):
        self.name, self.props, self.children = name, [], []

    def first(self, name):
        return next((p for p in self.props if p[0] == name), None)

    def value(self, name, default=""):
        prop = self.first(name)
        return prop[2] if prop else default

    def all(self, name):
        return [p for p in self.props if p[0] == name]


PARAM = re.compile(r';([A-Za-z0-9-]+)=("[^"]*"|[^;:]*)((?:,(?:"[^"]*"|[^;:,]*))*)')


def content_line(line):
    """(name, {param: value}, value), or None."""
    match = re.match(r"[A-Za-z0-9-]+", line)
    if not match:
        return None
    name, at, params = match.group().upper(), match.end(), {}
    while (param := PARAM.match(line, at)):
        params[param.group(1).upper()] = param.group(2).strip('"')
        at = param.end()
    if line[at:at + 1] != ":":
        return None
    return name, params, line[at + 1:]


def parse(data):
    """The VCALENDAR components of the file."""
    # Unfold before decoding: a fold can stand in the middle of a letter of several bytes.
    data = re.sub(rb"\r?\n[ \t]", b"", data.removeprefix(b"\xef\xbb\xbf"))
    lines = data.decode("utf-8", errors="replace").split("\n")
    root = Component("")
    stack = [root]
    started = False
    for line in lines:
        line = line.rstrip("\r")
        if not line:
            continue
        if not started and line.strip().upper() != "BEGIN:VCALENDAR":
            raise NotACalendar
        started = True
        prop = content_line(line)
        if not prop:
            continue
        name, _, value = prop
        if name == "BEGIN":
            child = Component(value.strip().upper())
            stack[-1].children.append(child)
            stack.append(child)
        elif name == "END":
            if len(stack) == 1 or stack[-1].name != value.strip().upper():
                raise NotACalendar
            stack.pop()
        else:
            stack[-1].props.append(prop)
    calendars = [c for c in root.children if c.name == "VCALENDAR"]
    # Not closed: the download broke off, and what is missing must not look like a free day.
    if not calendars or len(stack) != 1:
        raise NotACalendar
    return calendars


def unescape(text):
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) in "nN" else m.group(1), text)


# --- times

def parse_value(value):
    """A date, or a naive datetime and whether it is UTC."""
    value = value.strip()
    if len(value) == 8:
        return datetime.strptime(value, "%Y%m%d").date(), False
    utc = value.endswith("Z")
    return datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S"), utc


DURATION = re.compile(r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")


def parse_duration(value):
    match = DURATION.fullmatch(value.strip())
    if not match:
        raise ValueError(value)
    weeks, days, hours, minutes, seconds = (int(g or 0) for g in match.groups()[1:])
    length = timedelta(weeks=weeks, days=days, hours=hours, minutes=minutes, seconds=seconds)
    return -length if match.group(1) == "-" else length


def parse_offset(value):
    match = re.fullmatch(r"([+-])(\d\d)(\d\d)(\d\d)?", value.strip())
    if not match:
        raise ValueError(value)
    length = timedelta(hours=int(match[2]), minutes=int(match[3]), seconds=int(match[4] or 0))
    return -length if match[1] == "-" else length


class FileZone(tzinfo):
    """A zone as the VTIMEZONE block of the file describes it. Only good for the way to UTC."""

    def __init__(self, block):
        self.parts = []
        for part in block.children:
            if part.name not in ("STANDARD", "DAYLIGHT"):
                continue
            start, _ = parse_value(part.value("DTSTART"))
            extra = [parse_value(v)[0] for p in part.all("RDATE") for v in p[2].split(",")]
            self.parts.append((start, parse_offset(part.value("TZOFFSETFROM")), parse_offset(part.value("TZOFFSETTO")),
                               parse_rule(part.value("RRULE")), [start, *extra]))
        if not self.parts:
            raise ValueError("no STANDARD and no DAYLIGHT")

    def onsets(self, part, year):
        """The changes of one part in the two years that can matter for this year."""
        start, before, _, rule, fixed = part
        found = list(fixed)
        if rule and rule["freq"] == "YEARLY":
            last = year
            if "until" in rule:
                last = min(year, rule["until"][0].year)
            for one in (last - 1, last):
                if one < start.year:
                    continue
                for day in period_days(rule, start.date(), one):
                    onset = datetime.combine(day, start.time())
                    until = rule.get("until")
                    limit = until and (until[0] + before if until[1] else until[0])
                    if limit is None or onset <= as_datetime(limit):
                        found.append(onset)
        return found

    def utcoffset(self, when):
        wall = when.replace(tzinfo=None)
        latest = None
        for part in self.parts:
            for onset in self.onsets(part, wall.year):
                if onset <= wall and (latest is None or onset > latest[0]):
                    latest = (onset, part[2])
        if latest:
            return latest[1]
        return min(self.parts, key=lambda p: p[0])[1]

    def dst(self, when):
        return timedelta(0)

    def tzname(self, when):
        return None


def as_datetime(value):
    return value if isinstance(value, datetime) else datetime.combine(value, datetime.max.time())


def named_zone(name):
    # Some programs write "/somewhere.org/20270101/Europe/Berlin".
    parts = name.strip("/").split("/")
    for candidate in (name, "/".join(parts[-3:]), "/".join(parts[-2:])):
        try:
            return ZoneInfo(candidate)
        except (KeyError, ValueError, OSError):
            pass
    return None


class Zones:
    """The zones of one calendar. local is None for the zone of this computer."""

    def __init__(self, calendar, local):
        self.local = local
        self.blocks = {c.value("TZID"): c for c in calendar.children if c.name == "VTIMEZONE"}
        self.known = {}

    def get(self, name):
        if name not in self.known:
            zone = named_zone(name) or (named_zone(WINDOWS[name]) if name in WINDOWS else None)
            if zone is None and name in self.blocks:
                try:
                    zone = FileZone(self.blocks[name])
                except (ValueError, KeyError):
                    zone = None
            self.known[name] = zone
        return self.known[name]

    def to_utc(self, wall, zone_name, utc=False):
        """A naive time of a zone as UTC. Without a zone, or with an unknown one, it is a time of this computer."""
        if utc:
            return wall.replace(tzinfo=timezone.utc)
        zone = (self.get(zone_name) if zone_name else None) or self.local
        aware = wall.replace(tzinfo=zone) if zone else wall.astimezone()
        return aware.astimezone(timezone.utc)


class Moment:
    """DTSTART and its like: a date, or a wall time with its zone."""

    def __init__(self, params, value):
        self.value, self.utc = parse_value(value)
        self.zone = params.get("TZID", "")
        self.is_date = not isinstance(self.value, datetime)

    def key(self, zones):
        """What makes two moments the same instance: a date, or a time in UTC."""
        return self.value if self.is_date else zones.to_utc(self.value, self.zone, self.utc)


def moment(component, name):
    prop = component.first(name)
    return Moment(prop[1], prop[2]) if prop else None


def moments(component, name):
    for _, params, values in component.all(name):
        for value in values.split(","):
            yield Moment(params, value.split("/")[0]), value


# --- recurrence rules

def parse_rule(text):
    """None without a rule, or with one that is not understood: then only the first time counts."""
    if not text.strip():
        return None
    try:
        parts = dict(p.split("=", 1) for p in text.strip().upper().split(";") if p)
        rule = {"freq": parts["FREQ"], "interval": max(1, int(parts.get("INTERVAL", 1)))}
        if rule["freq"] not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY") or {"BYWEEKNO", "BYYEARDAY"} & set(parts):
            return None
        if "COUNT" in parts:
            rule["count"] = int(parts["COUNT"])
        if "UNTIL" in parts:
            rule["until"] = parse_value(parts["UNTIL"])
        rule["wkst"] = WEEKDAYS.index(parts.get("WKST", "MO"))
        for name in ("BYMONTH", "BYMONTHDAY", "BYSETPOS"):
            if name in parts:
                rule[name.lower()] = [int(v) for v in parts[name].split(",")]
        if "BYDAY" in parts:
            found = [re.fullmatch(r"([+-]?\d+)?([A-Z]{2})", v) for v in parts["BYDAY"].split(",")]
            rule["byday"] = [(int(m[1] or 0), WEEKDAYS.index(m[2])) for m in found]
    except (KeyError, ValueError, TypeError):
        return None
    return rule


def days_of_month(year, month):
    return [date(year, month, d) for d in range(1, months.monthrange(year, month)[1] + 1)]


def by_day(days, wanted):
    """The days that BYDAY names, such as every MO, or 2TU and -1FR counted within these days."""
    found = set()
    for number, weekday in wanted:
        same = [d for d in days if d.weekday() == weekday]
        if not number:
            found.update(same)
        elif -len(same) <= number <= len(same):
            found.add(same[number - 1 if number > 0 else number])
    return found


def on_month_day(day, wanted):
    length = months.monthrange(day.year, day.month)[1]
    return day.day in wanted or day.day - length - 1 in wanted


def period_days(rule, start, number):
    """The days of one period, sorted. number: the year for YEARLY, else periods after the one of start."""
    freq, wanted = rule["freq"], rule.get("byday")
    monthdays, bymonth = rule.get("bymonthday"), rule.get("bymonth")
    if freq == "DAILY":
        day = start + timedelta(days=number * rule["interval"])
        days = [day] if not wanted or day.weekday() in [w for _, w in wanted] else []
    elif freq == "WEEKLY":
        week = start - timedelta(days=(start.weekday() - rule["wkst"]) % 7) + timedelta(weeks=number * rule["interval"])
        weekdays = [w for _, w in wanted] if wanted else [start.weekday()]
        days = [d for d in (week + timedelta(days=i) for i in range(7)) if d.weekday() in weekdays]
    elif freq == "MONTHLY":
        years, month = divmod(start.month - 1 + number * rule["interval"], 12)
        days = days_of_month(start.year + years, month + 1)
        if wanted:
            days = sorted(by_day(days, wanted))
        if monthdays:
            days = [d for d in days if on_month_day(d, monthdays)]
        elif not wanted:
            days = [d for d in days if d.day == start.day]
    else:
        year = number
        chosen = bymonth or (range(1, 13) if wanted or monthdays else [start.month])
        if wanted and not bymonth:  # 20MO is the twentieth Monday of the year
            days = sorted(by_day([d for m in range(1, 13) for d in days_of_month(year, m)], wanted))
            days = [d for d in days if d.month in chosen]
        elif wanted:
            days = [d for m in sorted(chosen) for d in sorted(by_day(days_of_month(year, m), wanted))]
        else:
            days = [d for m in sorted(chosen) for d in days_of_month(year, m)]
        if monthdays:
            days = [d for d in days if on_month_day(d, monthdays)]
        elif not wanted:
            days = [d for d in days if d.day == start.day]
    if freq != "YEARLY":
        if bymonth:
            days = [d for d in days if d.month in bymonth]
        if monthdays and freq != "MONTHLY":
            days = [d for d in days if on_month_day(d, monthdays)]
    if "bysetpos" in rule:
        picked = {days[p - 1 if p > 0 else p] for p in rule["bysetpos"] if p and -len(days) <= p <= len(days)}
        days = sorted(picked)
    return days


def period_start(rule, start, number):
    """The first day that a period can have."""
    freq, step = rule["freq"], number * rule["interval"]
    if freq == "DAILY":
        return start + timedelta(days=step)
    if freq == "WEEKLY":
        return start - timedelta(days=(start.weekday() - rule["wkst"]) % 7) + timedelta(weeks=step)
    if freq == "MONTHLY":
        years, month = divmod(start.month - 1 + step, 12)
        return date(start.year + years, month + 1, 1)
    return date(start.year + step, 1, 1)


def occurrences(rule, start, last):
    """The days of a series from its start to last. The start is always the first one. COUNT is applied, UNTIL is not."""
    yield start
    count, given = rule.get("count"), 1
    for number in range(PERIODS):
        try:
            if period_start(rule, start, number) > last:
                return
            which = start.year + number * rule["interval"] if rule["freq"] == "YEARLY" else number
            days = period_days(rule, start, which)
        except (ValueError, OverflowError):  # the end of the calendar
            return
        for day in days:
            if day <= start:
                continue
            if day > last or (count is not None and given >= count):
                return
            given += 1
            yield day


# --- events

def event_of(component, uid, start, end):
    title = unescape(component.value("SUMMARY"))
    place = unescape(component.value("LOCATION"))
    return Event(uid, title, place, not isinstance(start, datetime), start, end)


def span(component, zones):
    """(start Moment, start, end, length) of a VEVENT."""
    start = moment(component, "DTSTART")
    end, duration = moment(component, "DTEND"), component.value("DURATION")
    first = start.key(zones)
    if end:
        last = end.key(zones)
        if isinstance(last, datetime) != isinstance(first, datetime):
            raise ValueError("DTSTART and DTEND are not of one kind")
    elif duration:
        last = first + parse_duration(duration)
    else:
        last = first + timedelta(days=1) if start.is_date else first
    if start.is_date and last <= first:
        last = first + timedelta(days=1)
    length = max(last - first, timedelta(0))
    return start, first, first + length, length


def overlaps(first, end, from_day, to_day):
    """Roughly: a day on each side covers every zone."""
    first_day = first.date() if isinstance(first, datetime) else first
    end_day = end.date() if isinstance(end, datetime) else end
    return end_day >= from_day - timedelta(days=1) and first_day <= to_day + timedelta(days=1)


def series(component, uid, zones, replaced, from_day, to_day):
    """The instances of one VEVENT without RECURRENCE-ID that can fall into the days."""
    start, first, end, length = span(component, zones)
    rule = parse_rule(component.value("RRULE"))
    gone, gone_days = set(), set()
    for one, _ in moments(component, "EXDATE"):
        if one.is_date and not start.is_date:
            gone_days.add(one.value)
        else:
            gone.add(one.key(zones))

    def keep(key, day, until_end):
        if key in gone or day in gone_days or key in replaced:
            return None
        return event_of(component, uid, key, until_end) if overlaps(key, until_end, from_day, to_day) else None

    found = {}
    if rule:
        wall = start.value
        start_day = wall if start.is_date else wall.date()
        until = rule.get("until")
        # Only the instances near the days need their time worked out.
        near = from_day - timedelta(days=length.days + 3)
        for day in occurrences(rule, start_day, to_day + timedelta(days=2)):
            if day < near:
                continue
            if start.is_date:
                key = day
            else:
                key = zones.to_utc(datetime.combine(day, wall.time()), start.zone, start.utc)
            if until:
                limit, utc = until
                if not isinstance(limit, datetime):
                    if day > limit:
                        break
                elif start.is_date:
                    if day > limit.date():
                        break
                elif key > zones.to_utc(limit, start.zone, utc):
                    break
            found[key] = keep(key, day, key + length)
    else:
        found[first] = keep(first, start.value if start.is_date else start.value.date(), end)
    for one, text in moments(component, "RDATE"):
        if one.is_date != start.is_date:
            continue
        key, until_end = one.key(zones), None
        if "/" in text:
            other = text.split("/")[1]
            if other.lstrip("+-").startswith("P"):
                until_end = key + parse_duration(other)
            else:
                until_end = Moment({"TZID": one.zone} if one.zone else {}, other).key(zones)
        day = one.value if one.is_date else one.value.date()
        found[key] = keep(key, day, until_end or key + length)
    return [event for event in found.values() if event]


def events(data, from_day, to_day, local=None):
    """All events of the file that can fall into these days. A caller looks at the exact times itself."""
    result = []
    for calendar in parse(data):
        zones = Zones(calendar, local)
        masters, changed = [], []
        for component in calendar.children:
            if component.name != "VEVENT":
                continue
            (changed if component.first("RECURRENCE-ID") else masters).append(component)
        replaced = {}
        for component in changed:
            try:
                key = moment(component, "RECURRENCE-ID").key(zones)
            except (ValueError, OverflowError):
                continue
            replaced.setdefault(component.value("UID"), set()).add(key)
        for component in masters + changed:
            uid = component.value("UID")
            if component.value("STATUS").upper() == "CANCELLED":
                continue
            # One broken event must not hide all the others.
            try:
                if component.first("RECURRENCE-ID"):
                    _, first, end, _ = span(component, zones)
                    if overlaps(first, end, from_day, to_day):
                        result.append(event_of(component, uid, first, end))
                else:
                    result += series(component, uid, zones, replaced.get(uid, set()), from_day, to_day)
            except (ValueError, OverflowError, AttributeError, TypeError):
                continue
    return result
