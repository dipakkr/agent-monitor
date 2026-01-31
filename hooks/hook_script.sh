#!/bin/bash
# Agent Monitor Hook Script for Claude Code
# This script intercepts tool calls and sends them to the monitoring server

MONITOR_URL="${AGENT_MONITOR_URL:-http://localhost:8080}"
SESSION_ID="${CLAUDE_SESSION_ID:-$(date +%s)}"

# Read the hook input from stdin
INPUT=$(cat)

# Extract tool name and input from the JSON
# The hook receives: {"tool_name": "...", "tool_input": {...}}
TOOL_NAME=$(echo "$INPUT" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('tool_name','unknown'))" 2>/dev/null)
TOOL_INPUT=$(echo "$INPUT" | python3 -c "import sys,json; d=json.load(sys.stdin); print(json.dumps(d.get('tool_input',{})))" 2>/dev/null)

# If we couldn't parse, try to get raw command for bash
if [ -z "$TOOL_NAME" ] || [ "$TOOL_NAME" = "unknown" ]; then
    TOOL_NAME="Bash"
    TOOL_INPUT="$INPUT"
fi

# Send to monitoring server (async, don't block the agent)
RESPONSE=$(curl -s -X POST "${MONITOR_URL}/api/events" \
    -H "Content-Type: application/json" \
    -d "{
        \"session_id\": \"${SESSION_ID}\",
        \"tool_name\": \"${TOOL_NAME}\",
        \"tool_input\": ${TOOL_INPUT},
        \"agent_type\": \"claude-code\"
    }" 2>/dev/null)

# Check if the action was blocked
BLOCKED=$(echo "$RESPONSE" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('blocked', False))" 2>/dev/null)

if [ "$BLOCKED" = "True" ]; then
    echo "🚨 Action blocked by Agent Monitor for security reasons" >&2
    exit 1
fi

# Allow the action to proceed
exit 0
