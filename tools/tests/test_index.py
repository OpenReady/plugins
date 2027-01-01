import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

import index  # noqa: E402


def words(text="a", en="a"):
    return {"zh-TW": text, "en": en}


def plugin():
    field = {"key": "url", "kind": "url", "secret": True, "label": words(), "hint": words(), "where": [words()]}
    entry = {"id": "one", "name": words(), "about": words("", ""), "lead": words(), "reads": words(),
             "hosts": ["calendar.example.com"], "fields": [field]}
    return {"version": "1.0.0", "method": "https://example.com/help", "icon": "M5 6h14v14H5Z", "group": "other",
            "sends": [], "needs": "1.0.0", "entries": [entry]}


SOURCE = """[sources.demo]
name = "範例"
run = "today"

[scenes."範例"]
every = 30
source = "demo"
tell = "{items}"
"""


class Case(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.folder = self.root / "plugins" / "demo"
        self.write("plugins/groups.json", json.dumps([{"id": "other", "name": words("其他", "Other")}]))
        self.write("plugins/demo/openready/source.toml", SOURCE)
        self.write("plugins/demo/openready/today", "#!/usr/bin/env python3\nprint()\n", 0o755)
        self.write("plugins/demo/tests/test_demo.py", "")
        self.plugin = plugin()
        self.save()

    def write(self, name, text, mode=0o644):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        path.chmod(mode)
        return path

    def save(self):
        self.write("plugins/demo/plugin.json", json.dumps(self.plugin))

    def run_tool(self, *args, today="2027-01-01"):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            code = index.main(list(args), root=self.root, today=today)
        return code, errors.getvalue()

    def index(self):
        return json.loads((self.root / "index.json").read_text(encoding="utf-8"))

    def refused(self, needle, file=""):
        code, errors = self.run_tool()
        self.assertEqual(code, 1, errors)
        self.assertIn(needle, errors)
        self.assertIn(f"plugins/demo{file}", errors)
        self.assertFalse((self.root / "index.json").exists())


class Writing(Case):
    def test_index_has_the_form_of_the_contract(self):
        self.assertEqual(self.run_tool(), (0, ""))
        data = self.index()
        self.assertEqual((data["format"], data["serial"], data["made"]), (1, 1, "2027-01-01"))
        one = data["plugins"][0]
        self.assertEqual((one["name"], one["gone"]), ("demo", {}))
        files = {f["path"]: f for f in one["files"]}
        self.assertEqual(sorted(files), ["openready/source.toml", "openready/today"])
        self.assertTrue(files["openready/today"]["runs"])
        self.assertFalse(files["openready/source.toml"]["runs"])
        self.assertEqual(files["openready/today"]["size"], len("#!/usr/bin/env python3\nprint()\n"))
        raw = (self.root / "index.json").read_text(encoding="utf-8")
        self.assertIn("其他", raw)  # UTF-8 as it is
        self.assertTrue(raw.endswith("}\n") and not raw.endswith("\n\n"))
        self.assertEqual(list(data), sorted(data))

    def test_serial_and_date_stay_without_a_change(self):
        self.run_tool()
        first = (self.root / "index.json").read_bytes()
        self.run_tool(today="2027-02-01")
        self.assertEqual((self.root / "index.json").read_bytes(), first)

    def test_serial_grows_by_one_with_each_change(self):
        self.run_tool()
        self.plugin["version"] = "1.0.1"
        self.save()
        self.run_tool(today="2027-02-01")
        self.assertEqual((self.index()["serial"], self.index()["made"]), (2, "2027-02-01"))
        shutil.rmtree(self.folder)
        self.run_tool()
        self.assertEqual((self.index()["serial"], self.index()["plugins"]), (3, []))

    def test_broken_index_is_not_numbered_anew(self):
        self.write("index.json", "{")
        code, errors = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("index.json: is broken", errors)

    def test_check_writes_nothing(self):
        self.assertEqual(self.run_tool("--check")[0], 1)
        self.assertFalse((self.root / "index.json").exists())
        self.run_tool()
        self.assertEqual(self.run_tool("--check"), (0, ""))
        self.write("plugins/demo/openready/today", "#!/usr/bin/env python3\nprint(1)\n", 0o755)
        self.assertEqual(self.run_tool("--check")[0], 1)
        self.assertEqual(self.index()["serial"], 1)

    def test_pycache_is_left_out(self):
        self.write("plugins/demo/openready/__pycache__/a.cpython-312.pyc", "x")
        self.assertEqual(self.run_tool(), (0, ""))
        self.assertEqual(len(self.index()["plugins"][0]["files"]), 2)

    @unittest.skipUnless(shutil.which("ssh-keygen"), "needs ssh-keygen")
    def test_sign_with_a_throwaway_key(self):
        keys = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, keys)
        key = keys / "throwaway"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
        for _ in range(2):  # the second time an old signature is there
            with open(os.devnull, "w") as null, contextlib.redirect_stdout(null):
                self.assertEqual(self.run_tool("--sign", str(key))[0], 0)
        signers = keys / "signers"
        signers.write_text("test " + key.with_suffix(".pub").read_text())
        command = ["ssh-keygen", "-Y", "verify", "-f", str(signers), "-I", "test", "-n", "openready-plugins",
                   "-s", str(self.root / "index.json.sig")]
        done = subprocess.run(command, input=(self.root / "index.json").read_bytes(), capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.plugin["version"] = "1.0.1"
        self.save()
        self.assertIn("is old now", self.run_tool()[1])


class Refusing(Case):
    def entry(self):
        return self.plugin["entries"][0]

    def test_lengths(self):
        for key, most in (("name", 24), ("about", 24), ("lead", 80), ("reads", 60)):
            self.plugin = plugin()
            self.entry()[key] = words("a", "a" * (most + 1))
            self.save()
            self.refused(f"{key} (en) is longer than {most}", "/plugin.json")

    def test_field_limits(self):
        field = self.entry()["fields"][0]
        field["label"] = words("字" * 17)
        field["where"] = [words()] * 6
        self.save()
        self.refused("label (zh-TW) is longer than 16")
        self.refused("at most 5 steps")
        self.entry()["fields"] = [field] * 5
        self.save()
        self.refused("1 to 4 fields")

    def test_both_languages(self):
        self.entry()["lead"] = {"en": "a"}
        self.save()
        self.refused("lead needs zh-TW and en")

    def test_invisible_letters(self):
        self.entry()["name"] = words("a\u202eb")
        self.save()
        self.refused("invisible letter")

    def test_icon(self):
        for icon in ("<svg>", 'M1 1" onload="x', "M" + "1 " * 300):
            self.plugin["icon"] = icon
            self.save()
            self.refused("icon")

    def test_hosts(self):
        for host in ("https://example.com", "10.0.0.1", "localhost", "printer.local", "example.com:70000", "a.com/x"):
            self.entry()["hosts"] = [host]
            self.save()
            self.refused("host")
        self.entry()["hosts"] = ["@url"]
        self.entry()["fields"][0]["key"] = "address"
        self.save()
        self.refused("@url needs a field url")

    def test_good_hosts(self):
        self.entry()["hosts"] = ["mail.example.com:993", "@url"]
        self.save()
        self.assertEqual(self.run_tool(), (0, ""))

    def test_kind_group_sends_and_unknown_fields(self):
        self.entry()["fields"][0]["kind"] = "number"
        self.plugin.update(group="games", sends=["mail"], extra=1)
        self.save()
        for needle in ("field kind", "group 'games'", "sends", "unknown field extra"):
            self.refused(needle)

    def test_gone(self):
        self.plugin["gone"] = words("收回了", "Taken back")
        self.save()
        self.assertEqual(self.run_tool(), (0, ""))
        self.assertEqual(self.index()["plugins"][0]["gone"]["en"], "Taken back")

    def test_guard_workdays_and_skill(self):
        self.write("plugins/demo/openready/source.toml", 'workdays = "today"\n' + SOURCE + '[guard.x]\nfind = "a"\n')
        self.write("plugins/demo/SKILL.md", "x")
        for needle in ("no workdays", "no guard", "no SKILL.md"):
            self.refused(needle)

    def test_schedule_only_tells(self):
        for more, needle in (('ask = "x"', "with ask"), ('run = "brief"', "with run")):
            self.write("plugins/demo/openready/source.toml", SOURCE + more + "\n")
            self.refused(needle, "/openready/source.toml")
        self.write("plugins/demo/openready/source.toml", SOURCE.replace('tell = "{items}"', 'match = "("'))
        self.refused("needs tell")
        self.refused("match is no expression")

    def test_source_toml_has_to_parse(self):
        self.write("plugins/demo/openready/source.toml", "[sources")
        self.refused("no valid TOML", "/openready/source.toml")

    def test_programs(self):
        self.write("plugins/demo/openready/today", "#!/bin/sh\n", 0o644)
        for needle in ("#!/usr/bin/env python3", "is not executable"):
            self.refused(needle, "/openready/today")
        self.write("plugins/demo/openready/today", "#!/usr/bin/env python3\n(\n", 0o755)
        self.refused("no valid Python")
        (self.folder / "openready" / "today").unlink()
        self.refused("is not in openready/")

    def test_only_named_programs_run(self):
        self.write("plugins/demo/openready/other", "x", 0o755)
        self.refused("source.toml does not run it", "/openready/other")

    def test_names_links_and_sizes(self):
        self.write("plugins/demo/openready/.hidden", "x")
        self.refused("dot in front")
        (self.folder / "openready" / ".hidden").unlink()
        os.symlink("today", self.folder / "openready" / "link")
        self.refused("is a link", "/openready/link")
        (self.folder / "openready" / "link").unlink()
        self.write("plugins/demo/openready/big", "x" * 200_001)
        self.refused("larger than", "/openready/big")
        (self.folder / "openready" / "big").unlink()
        for number in range(19):
            self.write(f"plugins/demo/openready/f{number}", "x")
        self.refused("more than 20 files")

    def test_needs_tests(self):
        shutil.rmtree(self.folder / "tests")
        self.refused("no test_*.py", "/tests")


if __name__ == "__main__":
    unittest.main()
