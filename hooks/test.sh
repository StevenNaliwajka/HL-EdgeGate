#!/bin/bash
# ─────────────────────────────────────────────────────────────────────
# hooks/test.sh — EdgeGate test hook.
#
# Runs pytest suite and validates config files.
# ─────────────────────────────────────────────────────────────────────

TESTS_DIR="$PROJECT_DIR/Codebase/Tests"
VENV_PATH="$PROJECT_DIR/.venv"

# ── Prerequisites ────────────────────────────────────────────────────
echo "  Checking prerequisites..."
if [ ! -d "$VENV_PATH" ]; then
    echo "    Creating virtual environment..."
    python3 -m venv "$VENV_PATH"
    source "$VENV_PATH/bin/activate"
    pip install --quiet pytest jinja2
else
    source "$VENV_PATH/bin/activate"
fi
step_pass "Python venv active"
echo ""

# ── Config Validation ────────────────────────────────────────────────
echo "  Config Validation"
CONFIG_FILE="$PROJECT_DIR/Config/sites.json"
if [ -f "$CONFIG_FILE" ]; then
    if python3 -c "import json; json.load(open('$CONFIG_FILE'))" 2>/dev/null; then
        SITE_COUNT=$(python3 -c "import json; print(len(json.load(open('$CONFIG_FILE'))))")
        step_pass "sites.json valid ($SITE_COUNT sites)"
    else
        step_fail "sites.json invalid JSON"
    fi
else
    step_pass "No sites.json (not configured yet)"
fi
echo ""

# ── Template Validation ──────────────────────────────────────────────
echo "  Template Validation"
TEMPLATE_DIR="$PROJECT_DIR/Codebase/Templates"
if [ -d "$TEMPLATE_DIR" ]; then
    TMPL_COUNT=$(ls "$TEMPLATE_DIR"/*.j2 2>/dev/null | wc -l)
    TMPL_VALID=0
    TMPL_INVALID=0
    for tmpl in "$TEMPLATE_DIR"/*.j2; do
        [ -f "$tmpl" ] || continue
        if python3 -c "
from jinja2 import Environment, FileSystemLoader
env = Environment(loader=FileSystemLoader('$TEMPLATE_DIR'))
env.get_template('$(basename "$tmpl")')
" 2>/dev/null; then
            TMPL_VALID=$((TMPL_VALID + 1))
        else
            step_fail "$(basename "$tmpl"): template parse error"
            TMPL_INVALID=$((TMPL_INVALID + 1))
        fi
    done
    [ $TMPL_INVALID -eq 0 ] && step_pass "$TMPL_VALID templates valid"
else
    step_pass "No templates directory"
fi
echo ""

# ── Unit Tests ───────────────────────────────────────────────────────
echo "  Unit Tests (pytest)"
if [ -d "$TESTS_DIR" ]; then
    TEST_OUTPUT=$(cd "$PROJECT_DIR" && python3 -m pytest "$TESTS_DIR" --quiet --tb=short 2>&1)
    TEST_EXIT=$?
    TEST_SUMMARY=$(echo "$TEST_OUTPUT" | tail -1)

    if [ $TEST_EXIT -eq 0 ]; then
        step_pass "pytest: $TEST_SUMMARY"
    else
        step_fail "pytest: $TEST_SUMMARY"
        if $VERBOSE; then echo "$TEST_OUTPUT"; fi
    fi
else
    step_fail "No Codebase/Tests/ directory"
fi

deactivate 2>/dev/null || true
