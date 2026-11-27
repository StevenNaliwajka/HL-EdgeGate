"""Tests for build_nginx.normalize_domains()."""

from Codebase.build_nginx import normalize_domains


def test_bare_domain_returns_bare_and_www():
    # An apex/registrable domain (two labels) canonicalizes to its www. twin.
    bare, www = normalize_domains("example.com")
    assert bare == "example.com"
    assert www == "www.example.com"


def test_www_domain_returns_bare_and_www():
    bare, www = normalize_domains("www.example.com")
    assert bare == "example.com"
    assert www == "www.example.com"


def test_subdomain_gets_no_www_twin():
    # A subdomain must NOT gain a 'www.' prefix -- www == bare so the vhost
    # template skips its bare->www redirect and the host serves itself.
    bare, www = normalize_domains("api.example.com")
    assert bare == "api.example.com"
    assert www == "api.example.com"


def test_real_subdomain_gitlab():
    # Regression: git.example.com must not redirect to www.git.example.com.
    bare, www = normalize_domains("git.example.com")
    assert bare == "git.example.com"
    assert www == "git.example.com"


def test_deeply_nested_domain_gets_no_www_twin():
    bare, www = normalize_domains("a.b.example.com")
    assert bare == "a.b.example.com"
    assert www == "a.b.example.com"


def test_www_prefix_only_stripped_once():
    bare, www = normalize_domains("www.www.example.com")
    assert bare == "www.example.com"
    assert www == "www.www.example.com"
