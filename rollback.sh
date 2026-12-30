#!/bin/bash
# rollback.sh — 1-command rollback between v5.2-stable and nexus-pm-v5.3.0
# Usage:
#   bash rollback.sh              → rollback to v5.2-stable (default)
#   bash rollback.sh v5.2-stable  → rollback to v5.2-stable
#   bash rollback.sh nexus-pm-v5.3.0 → switch to v5.3.0
#
# NOTE: Yeh script sub-shell mein chalti hai, isliye parent shell ka venv
#       change nahi hota. Script ke baad manually activate karo:
#         source venv_v5_2/bin/activate
#       ya:
#         source venv_v5_3_test/bin/activate

set -e

TAG="${1:-v5.2-stable}"

case "$TAG" in
    v5.2-stable)
        VENV="venv_v5_2"
        ENTRY="nexus_core.proactive_monitor_v5_2"
        ;;
    v5.3.1)
        VENV="venv_v5_3_prod"
        ENTRY="nexus_core.proactive_monitor_v5_3"
        ;;
    nexus-pm-v5.3.0)
        VENV="venv_v5_3_test"
        ENTRY="nexus_core.proactive_monitor_v5_3"
        ;;
    *)
        echo "❌ Unknown tag: $TAG"
        echo "Available: v5.2-stable | nexus-pm-v5.3.0 | v5.3.1"
        exit 1
        ;;
esac

echo "🔄 Switching to $TAG (venv: $VENV) ..."

if ! git rev-parse "$TAG" >/dev/null 2>&1; then
    echo "❌ Tag $TAG not found. Available tags:"
    git tag -l
    exit 1
fi

# Checkout only code folders (avoid re-adding .bak files from old tags)
git checkout "$TAG" -- nexus_core/ tests/

echo "✅ Code rolled back to $TAG"
echo "🎯 Active venv: $(which python)"
echo ""
echo "⚠️  NOTE: Yeh script ne code rollback kiya hai."
echo "   Parent shell ka venv change nahi hua. Manually activate karo:"
echo "     source $VENV/bin/activate"
echo ""
echo "Phir chalao:"
echo "  python -m $ENTRY"
