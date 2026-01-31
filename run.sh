#!/bin/bash
# Quick start script for Agent Monitor

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "🛡️  Agent Monitor - AI Security Dashboard"
echo "=========================================="

# Check for Python
if ! command -v python3 &> /dev/null; then
    echo "❌ Python 3 is required but not installed."
    exit 1
fi

# Install dependencies
echo "📦 Installing dependencies..."
pip3 install -q -r requirements.txt

# Start the server
echo "🚀 Starting server on http://localhost:8080"
echo ""
echo "📊 Dashboard: http://localhost:8080"
echo ""
echo "To configure Claude Code hooks, add to ~/.claude/settings.json:"
echo '  "hooks": {'
echo '    "PreToolCall": ["python3 '"$SCRIPT_DIR"'/hooks/monitor_hook.py"]'
echo '  }'
echo ""
echo "Press Ctrl+C to stop"
echo "=========================================="

cd backend
python3 -m uvicorn main:app --host 0.0.0.0 --port 8080 --reload
