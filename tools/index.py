#!/usr/bin/env python3
"""Check every plugin and write index.json.

python3 tools/index.py                  check everything and write index.json
python3 tools/index.py --sign <key>     the same, and write index.json.sig
python3 tools/index.py --check          only check: exit 1 when index.json is not what it would write
"""

import argparse
import datetime
import hashlib
import ipaddress
import json
import os
import re
import stat
import subprocess
import sys
import unicodedata
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python 3.10
    tomllib = None

FORMAT = 1
SHEBANG = b"#!/usr/bin/env python3\n"
LANGUAGES = ("zh-TW", "en")
FILE_BYTES = 200 * 1000
PLUGIN_BYTES = 1000 * 1000
PLUGIN_FILES = 20
INDEX_BYTES = 1000 * 1000

PLUGIN_NAME = re.compile(r"[a-z][a-z0-9-]{0,23}")
ID = re.compile(r"[a-z][a-z0-9-]{0,23}")
KEY = re.compile(r"[a-z][a-z0-9_]{0,23}")
VERSION = re.compile(r"\d+\.\d+\.\d+")
ICON = re.compile(r"[MmZzLlHhVvCcSsQqTtAaEe0-9 .,+-]+")
HOST = re.compile(r"(?=.{1,253}(:|$))([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9](:[0-9]{1,5})?")
FILE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")

PLUGIN_KEYS = ("version", "method", "icon", "group", "sends", "needs", "entries")
ENTRY_KEYS = ("id", "name", "about", "lead", "reads", "hosts", "fields")
FIELD_KEYS = ("key", "kind", "secret", "label", "hint", "where")
KINDS = ("text", "url", "mail", "password")
SOURCE_KEYS = ("name", "channel", "kind", "only", "run", "check", "bell")
RUNS = ("run", "check", "bell")
SCENE_KEYS = ("on", "day", "at", "every", "stream", "source", "match", "after", "tell", "topic", "item", "urgent")
DAYS = ("workday", "first workday", "last workday", "any")


class Problems:
    def __init__(self):
        self.found = []

    def add(self, place, what):
        self.found.append(f"{place}: {what}")


def read_json(path, place, problems):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        problems.add(place, "missing")
    except (OSError, ValueError) as error:
        problems.add(place, f"cannot be read as JSON: {error}")
    return None


def check_text(value, most, what, place, problems, empty=False):
    """One text for the page, in one language."""
    if not isinstance(value, str):
        problems.add(place, f"{what} is not a text")
        return
    if not value.strip() and not empty:
        problems.add(place, f"{what} is empty")
    if len(value) > most:
        problems.add(place, f"{what} is longer than {most} letters ({len(value)})")
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in value):
        problems.add(place, f"{what} has a control letter or an invisible letter")


def check_words(value, most, what, place, problems, empty=False):
    """One text in both languages."""
    if not isinstance(value, dict) or sorted(value) != sorted(LANGUAGES):
        problems.add(place, f"{what} needs zh-TW and en, and nothing else")
        return
    for language in LANGUAGES:
        check_text(value[language], most, f"{what} ({language})", place, problems, empty)


def check_keys(value, needed, allowed, what, place, problems):
    if not isinstance(value, dict):
        problems.add(place, f"{what} is not an object")
        return False
    for key in needed:
        if key not in value:
            problems.add(place, f"{what} has no {key}")
    for key in value:
        if key not in allowed:
            problems.add(place, f"{what} has an unknown field {key}")
    return all(key in value for key in needed)


def check_host(host, place, problems):
    if host == "@url":
        return
    if not isinstance(host, str) or not HOST.fullmatch(host):
        problems.add(place, f"host {host!r} is not a host name, name:port or @url")
        return
    name, _, port = host.partition(":")
    if port and not 0 < int(port) < 65536:
        problems.add(place, f"host {host!r} has no valid port")
    if name.endswith((".local", ".localhost", ".internal", ".lan", ".home.arpa")):
        problems.add(place, f"host {host!r} is a name of a private network")
    try:
        ipaddress.ip_address(name)
        problems.add(place, f"host {host!r} is an address, not a name")
    except ValueError:
        pass


def check_field(field, place, problems):
    if not check_keys(field, FIELD_KEYS, FIELD_KEYS, "a field", place, problems):
        return
    if not isinstance(field["key"], str) or not KEY.fullmatch(field["key"]):
        problems.add(place, f"field key {field['key']!r} is not a name")
    if field["kind"] not in KINDS:
        problems.add(place, f"field kind {field['kind']!r} is not one of {', '.join(KINDS)}")
    if not isinstance(field["secret"], bool):
        problems.add(place, "field secret is not true or false")
    elif field["kind"] == "password" and not field["secret"]:
        problems.add(place, "a password field has to be secret")
    check_words(field["label"], 16, "label", place, problems)
    check_words(field["hint"], 60, "hint", place, problems, empty=True)
    steps = field["where"]
    if not isinstance(steps, list) or len(steps) > 5:
        problems.add(place, "where is not a list of at most 5 steps")
        return
    for number, step in enumerate(steps, 1):
        check_words(step, 60, f"step {number}", place, problems)


def check_entry(entry, place, problems):
    if not check_keys(entry, ENTRY_KEYS, ENTRY_KEYS, "an entry", place, problems):
        return
    if not isinstance(entry["id"], str) or not ID.fullmatch(entry["id"]):
        problems.add(place, f"entry id {entry['id']!r} is not a name")
    check_words(entry["name"], 24, "name", place, problems)
    check_words(entry["about"], 24, "about", place, problems, empty=True)
    check_words(entry["lead"], 80, "lead", place, problems)
    check_words(entry["reads"], 60, "reads", place, problems)
    fields = entry["fields"]
    if not isinstance(fields, list) or not 1 <= len(fields) <= 4:
        problems.add(place, "fields is not a list of 1 to 4 fields")
        fields = []
    for field in fields:
        check_field(field, place, problems)
    keys = [field.get("key") for field in fields if isinstance(field, dict)]
    if len(set(map(str, keys))) != len(keys):
        problems.add(place, "two fields have the same key")
    hosts = entry["hosts"]
    if not isinstance(hosts, list) or not hosts:
        problems.add(place, "hosts is not a list with at least one host")
        return
    for host in hosts:
        check_host(host, place, problems)
    if "@url" in hosts and not any(
        isinstance(field, dict) and field.get("key") == "url" and field.get("kind") == "url" for field in fields
    ):
        problems.add(place, "@url needs a field url of kind url")


def check_plugin_json(data, groups, place, problems):
    allowed = PLUGIN_KEYS + ("gone",)
    if not check_keys(data, PLUGIN_KEYS, allowed, "plugin.json", place, problems):
        return
    for key in ("version", "needs"):
        if not isinstance(data[key], str) or not VERSION.fullmatch(data[key]):
            problems.add(place, f"{key} is not a version such as 1.0.0")
    if not isinstance(data["method"], str) or not re.fullmatch(r"https://\S{1,300}", data["method"]):
        problems.add(place, "method is not an https address")
    icon = data["icon"]
    if not isinstance(icon, str) or not ICON.fullmatch(icon) or not icon.lstrip().startswith(("M", "m")):
        problems.add(place, "icon is not the data of one SVG path")
    elif len(icon) > 600:
        problems.add(place, f"icon is longer than 600 letters ({len(icon)})")
    if data["group"] not in groups:
        problems.add(place, f"group {data['group']!r} is not in plugins/groups.json")
    if data["sends"] != []:
        problems.add(place, "sends has to be [] : a plugin of this version only reads")
    if data.get("gone"):
        check_words(data["gone"], 80, "gone", place, problems)
    elif data.get("gone", {}) != {}:
        problems.add(place, "gone is {} or a sentence in zh-TW and en")
    entries = data["entries"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= 8:
        problems.add(place, "entries is not a list of 1 to 8 entries")
        return
    for entry in entries:
        check_entry(entry, place, problems)
    ids = [str(entry.get("id")) for entry in entries if isinstance(entry, dict)]
    if len(set(ids)) != len(ids):
        problems.add(place, "two entries have the same id")


def check_groups(data, place, problems):
    ids = []
    if not isinstance(data, list):
        problems.add(place, "is not a list")
        return ids
    for group in data:
        if check_keys(group, ("id", "name"), ("id", "name"), "a group", place, problems):
            if not isinstance(group["id"], str) or not ID.fullmatch(group["id"]):
                problems.add(place, f"group id {group['id']!r} is not a name")
            else:
                ids.append(group["id"])
            check_words(group["name"], 24, "name", place, problems)
    if len(set(ids)) != len(ids):
        problems.add(place, "two groups have the same id")
    return ids


def walk(folder, plugin, place, problems):
    """All regular files below a plugin, as paths from its folder. Links and hidden names are problems."""
    files = []
    for entry in sorted(os.scandir(folder), key=lambda one: one.name):
        path = Path(entry.path)
        name = path.relative_to(plugin).as_posix()
        where = f"{place}/{name}"
        if entry.is_symlink():
            problems.add(where, "is a link")
        elif entry.name == "__pycache__":
            continue
        elif not FILE_NAME.fullmatch(entry.name):
            problems.add(where, "has a name with a dot in front or with a letter that is not allowed")
        elif entry.is_dir():
            files += walk(path, plugin, place, problems)
        elif not entry.is_file():
            problems.add(where, "is no regular file")
        else:
            if entry.name == "SKILL.md":
                problems.add(where, "a plugin has no SKILL.md")
            files.append(name)
    return files


def named_programs(text):
    """The run, check and bell programs, for a Python without tomllib."""
    return re.findall(r"""(?m)^\s*(?:run|check|bell)\s*=\s*["']([^"']*)["']""", text)


def check_source_toml(text, place, problems):
    """Check source.toml and give the names of the programs that it runs."""
    if tomllib is None:
        print(f"{place}: this Python has no tomllib, so only the program names are read", file=sys.stderr)
        return named_programs(text)
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        problems.add(place, f"is no valid TOML: {error}")
        return []
    for key in data:
        if key in ("guard", "workdays"):
            problems.add(place, f"a plugin has no {key}")
        elif key not in ("sources", "scenes"):
            problems.add(place, f"has an unknown part {key}")
    sources, scenes = data.get("sources", {}), data.get("scenes", {})
    if not isinstance(sources, dict) or not isinstance(scenes, dict):
        problems.add(place, "sources and scenes have to be tables")
        return []
    if not sources:
        problems.add(place, "has no source")
    programs = []
    for name, source in sources.items():
        what = f"source {name}"
        if not PLUGIN_NAME.fullmatch(name):
            problems.add(place, f"{what}: the name has to be small letters, digits and -, at most 24")
        if not check_keys(source, ("name", "run"), SOURCE_KEYS, what, place, problems):
            continue
        if source.get("kind", "facts") not in ("facts", "inbox"):
            problems.add(place, f"{what}: kind is facts or inbox")
        if source.get("only", "brief") != "brief":
            problems.add(place, f"{what}: only is brief")
        programs += [source[key] for key in RUNS if key in source]
    for name, scene in scenes.items():
        check_scene(name, scene, sources, place, problems)
    return programs


def check_scene(name, scene, sources, place, problems):
    what = f"scene {name}"
    if not isinstance(scene, dict):
        problems.add(place, f"{what} is not a table")
        return
    for key in scene:
        if key in ("ask", "run"):
            problems.add(place, f"{what}: a plugin has no schedule with {key}")
        elif key not in SCENE_KEYS:
            problems.add(place, f"{what} has an unknown field {key}")
    if not isinstance(scene.get("tell"), str) or not scene["tell"]:
        problems.add(place, f"{what} needs tell")
    if scene.get("source") not in sources:
        problems.add(place, f"{what}: source has to be a source of this file")
    if ("at" in scene) == ("every" in scene):
        problems.add(place, f"{what} needs either at or every")
    if "at" in scene and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(scene["at"])):
        problems.add(place, f"{what}: at is not a time")
    if "every" in scene and (type(scene["every"]) is not int or scene["every"] < 1):
        problems.add(place, f"{what}: every is a number of minutes")
    if scene.get("day", "workday") not in DAYS:
        problems.add(place, f"{what}: day is one of {', '.join(DAYS)}")
    try:
        re.compile(scene.get("match", ""))
    except (re.error, TypeError) as error:
        problems.add(place, f"{what}: match is no expression: {error}")


def check_program(data, mode, place, problems):
    if not data.startswith(SHEBANG):
        problems.add(place, "the first line has to be #!/usr/bin/env python3")
    if not mode & stat.S_IXUSR:
        problems.add(place, "is not executable")


def check_plugin(folder, groups, problems):
    """Check one plugin and give its part of the index, or None."""
    name = folder.name
    place = f"plugins/{name}"
    before = len(problems.found)
    if folder.is_symlink():
        problems.add(place, "is a link")
        return None
    if not PLUGIN_NAME.fullmatch(name):
        problems.add(place, "the name has to be small letters, digits and -, at most 24")
    files = walk(folder, folder, place, problems)
    data = None
    if "plugin.json" in files:
        data = read_json(folder / "plugin.json", f"{place}/plugin.json", problems)
    else:
        problems.add(f"{place}/plugin.json", "missing")
    if data is not None:
        check_plugin_json(data, groups, f"{place}/plugin.json", problems)
    if not any(one.startswith("tests/test_") and one.endswith(".py") for one in files):
        problems.add(f"{place}/tests", "has no test_*.py")

    installed = [one for one in files if one.startswith("openready/")]
    runs = set()
    if "openready/source.toml" in installed:
        text = (folder / "openready" / "source.toml").read_text(encoding="utf-8", errors="replace")
        for program in check_source_toml(text, f"{place}/openready/source.toml", problems):
            if f"openready/{program}" in installed:
                runs.add(f"openready/{program}")
            else:
                problems.add(f"{place}/openready/source.toml", f"the program {program!r} is not in openready/")
    else:
        problems.add(f"{place}/openready/source.toml", "missing")

    listed, total = [], 0
    for one in installed:
        path = folder / one
        where = f"{place}/{one}"
        size, mode = path.stat().st_size, path.stat().st_mode
        total += size
        if size > FILE_BYTES:
            problems.add(where, f"is larger than {FILE_BYTES} bytes")
            continue
        content = path.read_bytes()
        if one in runs:
            check_program(content, mode, where, problems)
        elif mode & 0o111:
            problems.add(where, "is executable, but source.toml does not run it")
        if one in runs or one.endswith(".py"):
            try:
                compile(content, where, "exec")
            except (SyntaxError, ValueError) as error:
                problems.add(where, f"is no valid Python: {error}")
        listed.append({"path": one, "sha256": hashlib.sha256(content).hexdigest(), "size": size, "runs": one in runs})
    if len(installed) > PLUGIN_FILES:
        problems.add(place, f"has more than {PLUGIN_FILES} files to install")
    if total > PLUGIN_BYTES:
        problems.add(place, f"has more than {PLUGIN_BYTES} bytes to install")

    if len(problems.found) > before:
        return None
    return {**data, "name": name, "gone": data.get("gone", {}), "files": sorted(listed, key=lambda f: f["path"])}


def collect(root, problems):
    """Everything of the index except serial and made."""
    folder = root / "plugins"
    data = read_json(folder / "groups.json", "plugins/groups.json", problems)
    ids = check_groups(data, "plugins/groups.json", problems) if data is not None else []
    plugins = []
    for one in sorted(folder.iterdir()):
        if one.is_dir():
            entry = check_plugin(one, ids, problems)
            if entry:
                plugins.append(entry)
        elif one.name != "groups.json":
            problems.add(f"plugins/{one.name}", "is not a plugin folder")
    return {"format": FORMAT, "groups": data, "plugins": plugins}


def render(index):
    return (json.dumps(index, ensure_ascii=False, sort_keys=True, indent=1) + "\n").encode("utf-8")


def numbered(content, old, today):
    """Add serial and made. Both stay when nothing else changed."""
    if old is None:
        return {**content, "serial": 1, "made": today}
    rest = {key: value for key, value in old.items() if key not in ("serial", "made")}
    if rest == content:
        return {**content, "serial": old["serial"], "made": old["made"]}
    return {**content, "serial": old["serial"] + 1, "made": today}


def sign(path, key):
    signature = path.with_name(path.name + ".sig")
    signature.unlink(missing_ok=True)
    command = ["ssh-keygen", "-q", "-Y", "sign", "-n", "openready-plugins", "-f", str(key), str(path)]
    return subprocess.run(command).returncode == 0 and signature.exists()


def main(argv=None, root=None, today=None):
    parser = argparse.ArgumentParser(description="Check the plugins and write index.json.")
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--check", action="store_true", help="write nothing")
    how.add_argument("--sign", metavar="KEY", help="sign index.json with this ssh key")
    options = parser.parse_args(argv)
    root = Path(root) if root else Path(__file__).resolve().parent.parent
    today = today or datetime.date.today().isoformat()

    problems = Problems()
    content = collect(root, problems)
    path = root / "index.json"
    old, written = None, None
    if path.exists():
        written = path.read_bytes()
        try:
            old = json.loads(written)
            if type(old["serial"]) is not int or not isinstance(old["made"], str):
                raise ValueError("no serial")
        except (ValueError, KeyError, TypeError):
            # A new serial from 1 would be refused by everybody who has seen a higher one.
            problems.add("index.json", "is broken: get the last good one back with git")
            old = None
    if problems.found:
        print("\n".join(problems.found), file=sys.stderr)
        return 1
    new = render(numbered(content, old, today))
    if len(new) > INDEX_BYTES:
        print(f"index.json: is larger than {INDEX_BYTES} bytes", file=sys.stderr)
        return 1
    if options.check:
        if new != written:
            print("index.json: is not up to date, run python3 tools/index.py", file=sys.stderr)
            return 1
        return 0
    path.write_bytes(new)
    if options.sign:
        if not sign(path, options.sign):
            print("index.json.sig: ssh-keygen did not sign", file=sys.stderr)
            return 1
    elif new != written and (root / "index.json.sig").exists():
        print("index.json.sig: is old now, sign again with --sign", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
