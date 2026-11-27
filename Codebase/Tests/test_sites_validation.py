"""A sites.json is a list of sites, each with a domain and a list of routes of a known
type. Checks the example Codebase/Setup/create_config.sh writes, so a new install starts
from a valid file, and the real Config/sites.json wherever there is one."""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SITES_FILE = ROOT / "Config/sites.json"
EXAMPLE = ROOT / "Codebase/Setup/create_config.sh"


def check(sites):
    assert isinstance(sites, list), "sites.json must be a list"
    for site in sites:
        assert "domain" in site, "Each site must have a 'domain'"
        assert isinstance(site.get("routes"), list), "Each site must have a list of 'routes'"
        for route in site["routes"]:
            assert "type" in route, "Each route must have a 'type'"
            assert "target" in route, "Each route must have a 'target'"
            assert route["type"] in ("proxy", "host"), f"Invalid route type: {route['type']}"


def test_the_example_config_is_valid():
    text = EXAMPLE.read_text()
    body = text.split("<< 'EOF'\n", 1)[1].split("\nEOF", 1)[0]
    check(json.loads(body))


def test_sites_json_valid_structure():
    if not SITES_FILE.exists():
        pytest.skip("no Config/sites.json here: it only exists on a configured box")
    check(json.loads(SITES_FILE.read_text()))
