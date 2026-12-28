#!/bin/bash
# rollback.sh — 1-command rollback between v5.2-stable and nexus-pm-v5.3.0
# Usage:
#   bash rollback.sh              → rollback to v5.2-stable (default)
#   bash rollback.sh v5.2-stable  → rollback to v5.2-stable
#   bash rollback.sh nexus-pm-v5.3.0 → switch to v5.3.0

set -e

TAG="${1:-v5.2-stable}"

case "$TAG" in
    v5.2-stable)
        VENV="venv_v5_2"
        ENTRY="nexus_core/proactive_monitor_v5_2.py"
        ;;
    nexus-pm-v5.3.0)
        VENV="venv_v5_3_test"
        ENTRY="nexus_core/proactive_monitor_v5_3.py"
        ;;
    *)
        echo "❌ Unknown tag: $TAG"
        echo "Available: v5.2-stable | nexus-pm-v5.3.0"
        exit 1
        ;;
esac

echo "🔄 Switching to $TAG (venv: $VENV) ..."

# 1. Check tag exists
if ! git rev-parse "$TAG" >/dev/null 2>&1; then
    echo "❌ Tag $TAG not found. Available tags:"
    git tag -l
    exit 1
fi

# 2. Checkout code at tag (working tree only, keeps uncommitted changes safe)
git checkout "$TAG" -- .

# 3. Ensure venv exists
if [ ! -d "$VENV" ]; then
    echo "⚠️  $VENV missing. Creating from lock file..."
    python3 -m venv "$VENV"
    source "$VENV/bin/activate"
    pip install --upgrade pip
    if [ -f requirements_v5_2.lock.txt ]; then
        pip install -r requirements_v5_2.lock.txt
    fi
else
    source "$VENV/bin/activate"
fi

echo "✅ Rolled back to $TAG"
echo "🎯 Active venv: $(which python)"
echo ""
echo "Ab yeh chalao:"
if [ "$TAG" = "nexus-pm-v5.3.0" ]; then
    echo "  python -m nexus_core.proactive_monitor_v5_3"
else
    echo "  python -m nexus_core.proactive_monitor_v5_2"
fi
