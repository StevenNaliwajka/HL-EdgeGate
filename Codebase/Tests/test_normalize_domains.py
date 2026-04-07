"""Tests for build_nginx.normalize_domains()."""

from Codebase.build_nginx import normalize_domains


def test_bare_domain_returns_bare_and_www():
    bare, www = normalize_domains("example.com")
    assert bare == "example.com"
    assert www == "www.example.com"


def test_www_domain_returns_bare_and_www():
    bare, www = normalize_domains("www.example.com")
    assert bare == "example.com"
    assert www == "www.example.com"


def test_subdomain_not_treated_as_www():
    bare, www = normalize_domains("api.example.com")
    assert bare == "api.example.com"
    assert www == "www.api.example.com"


def test_deeply_nested_domain():
    bare, www = normalize_domains("a.b.example.com")
    assert bare == "a.b.example.com"
    assert www == "www.a.b.example.com"


def test_www_prefix_only_stripped_once():
    bare, www = normalize_domains("www.www.example.com")
    assert bare == "www.example.com"
    assert www == "www.www.example.com"
