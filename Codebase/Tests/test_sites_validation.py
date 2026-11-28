"""A sites.json is a list of sites, each with a domain and a list of routes of a known
type. Checks the example Codebase/Setup/create_config.sh writes, so a new install starts
from a valid file, and the real Config/sites.json wherever there is one."""
import json
from pathlib import Path

import pytest

from Codebase.route_rules import site_problems

ROOT = Path(__file__).resolve().parents[2]
SITES_FILE = ROOT / "Config/sites.json"
EXAMPLE = ROOT / "Codebase/Setup/create_config.sh"


def check(sites):
    assert isinstance(sites, list), "sites.json must be a list"
    domains = [site.get("domain") for site in sites]
    assert len(domains) == len(set(domains)), f"a domain is listed twice: {domains}"
    for site in sites:
        assert "domain" in site, "Each site must have a 'domain'"
        assert isinstance(site.get("routes"), list), "Each site must have a list of 'routes'"
        for route in site["routes"]:
            assert "type" in route, "Each route must have a 'type'"
            assert "target" in route, "Each route must have a 'target'"
        # what build_nginx itself refuses
        assert site_problems(site) == [], site_problems(site)


def example_sites():
    text = EXAMPLE.read_text()
    return json.loads(text.split("<< 'EOF'\n", 1)[1].split("\nEOF", 1)[0])


def test_the_example_config_is_valid():
    check(example_sites())


def test_the_example_shows_every_route_type_and_both_cert_plugins():
    """The example a fresh configure writes is also the documentation people copy: it
    used to list one domain twice (two host sites), which nginx serves as one."""
    sites = example_sites()
    types = {r["type"] for s in sites for r in s["routes"]}
    assert types == {"proxy", "host", "redirect"}
    assert {s.get("cert_plugin") for s in sites if s.get("enable_ssl")} == {"dns-01", "http-01"}


def test_sites_json_valid_structure():
    if not SITES_FILE.exists():
        pytest.skip("no Config/sites.json here: it only exists on a configured box")
    check(json.loads(SITES_FILE.read_text()))
