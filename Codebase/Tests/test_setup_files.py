"""The install path a user runs is the one in the repo, and nothing in the repo is a
leftover nobody runs: setup.sh read a requirements.txt at the repo root that does not
exist (it is Codebase/Setup/requirements.txt, which also listed a local module as a pip
package), while deploy_configs.py, install_{nginx,docker,python,certbot}.sh and
setup_venv.sh were never called by anything."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CODEBASE = ROOT / "Codebase"


def scripts_and_sources():
    """Every file that can call another: shell scripts, Python, the Dockerfile, CI."""
    files = [p for p in ROOT.rglob("*") if p.is_file() and ".git" not in p.parts
             and "__pycache__" not in p.parts and "Tests" not in p.parts
             and (p.suffix in (".sh", ".py", ".yml") or p.name in ("Dockerfile", "edgegate-apply"))]
    return {p: p.read_text() for p in files}


class SetupFiles(unittest.TestCase):
    def test_setup_installs_the_requirements_file_that_exists(self):
        setup = (ROOT / "setup.sh").read_text()
        reqs = re.findall(r"pip install[^\n]*-r (\S+)", setup)
        self.assertTrue(reqs, "setup.sh installs no requirements file")
        for req in reqs:
            self.assertTrue((ROOT / req).is_file(), req)
        self.assertNotIn("|| true", "\n".join(l for l in setup.splitlines() if "pip install" in l),
                         "a failed install must stop setup")

    def test_requirements_are_packages_not_local_modules(self):
        names = [l.split("#")[0].strip() for l in
                 (CODEBASE / "Setup" / "requirements.txt").read_text().splitlines()]
        names = [n for n in names if n]
        self.assertIn("jinja2", names)
        local = {p.stem for p in CODEBASE.glob("*.py")}
        self.assertFalse(local & set(names), "a local module listed as a pip package")

    def test_every_setup_script_is_called_by_something(self):
        sources = scripts_and_sources()
        for script in sorted((CODEBASE / "Setup").rglob("*.sh")):
            callers = [p for p, text in sources.items() if p != script and script.name in text]
            self.assertTrue(callers, "%s is never called" % script.relative_to(ROOT))

    def test_every_module_is_used(self):
        sources = scripts_and_sources()
        for mod in sorted(CODEBASE.glob("*.py")):
            if mod.name == "__init__.py":
                continue
            used = [p for p, text in sources.items() if p != mod and mod.stem in text]
            self.assertTrue(used, "Codebase/%s is never imported or run" % mod.name)


if __name__ == "__main__":
    unittest.main()
