#!/usr/bin/env bash
# test.sh: run the test suite in the repo's own venv (made on first use, with pytest
# and jinja2), plus a check that Config/sites.json is valid JSON if you have one.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "> making .venv (pytest, jinja2)"
  python3 -m venv .venv
  .venv/bin/pip install --quiet pytest jinja2
fi
if [ -f Config/sites.json ]; then
  .venv/bin/python -c 'import json, sys; n = len(json.load(open("Config/sites.json"))); print("> Config/sites.json: %d site(s)" % n)'
fi
exec bash ci-test.sh
