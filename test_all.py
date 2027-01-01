"""`python3 -m unittest` in this folder runs the tests of the tool and of each plugin.

The folders of the plugins are no packages, so each test folder gets a loader of its own.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.dont_write_bytecode = True


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    for folder in [ROOT / "tools" / "tests", *sorted(ROOT.glob("plugins/*/tests"))]:
        suite.addTests(unittest.TestLoader().discover(str(folder), top_level_dir=str(folder)))
    return suite
