#!/usr/bin/env bash
# The test suite, at whatever depth this box allows, and it SAYS which depth that was:
#   * the full pytest suite where pytest exists (./test.sh makes a .venv with it + jinja2);
#   * otherwise the stdlib-only tests with unittest (the rule tests and the shipped pages),
#     so a bare box with only python3 still checks something.
set -euo pipefail
cd "$(dirname "$0")"

if [ -x .venv/bin/python ] && .venv/bin/python -c "import pytest" 2>/dev/null; then
  echo "> pytest (full suite, repo venv)"
  .venv/bin/python -m pytest Codebase/Tests -q
elif python3 -c "import pytest" 2>/dev/null; then
  echo "> pytest (full suite, system python)"
  python3 -m pytest Codebase/Tests -q
else
  echo "> no pytest here: running the stdlib-only tests with unittest"
  ( cd Codebase/Tests && python3 -m unittest -v test_403_page_choice test_host_tuning test_container_health test_request_log test_upgrade_map test_site_problems test_acme_http01 test_setup_files test_readme_documents )
fi

echo "OK"
