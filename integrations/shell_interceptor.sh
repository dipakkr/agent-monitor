#!/bin/bash
# Agent Monitor Shell Interceptor
#
# This script intercepts shell commands and logs them to the Agent Monitor.
# Works with any terminal-based AI agent (Cursor, Windsurf, etc.)
#
# Installation:
#   1. Add to your shell profile (.bashrc, .zshrc):
#      source /path/to/shell_interceptor.sh
#
#   2. Or use as a wrapper:
#      ./shell_interceptor.sh "your command here"

AGENT_MONITOR_URL="${AGENT_MONITOR_URL:-http://localhost:8080}"
AGENT_TYPE="${AGENT_TYPE:-shell}"
SESSION_ID="${AGENT_MONITOR_SESSION:-shell-$$}"

# Function to send event to monitor
send_to_monitor() {
    local tool_name="$1"
    local tool_input="$2"

    # Get git info
    local repo_name=""
    local branch=""
    if git rev-parse --git-dir > /dev/null 2>&1; then
        repo_name=$(basename "$(git rev-parse --show-toplevel 2>/dev/null)")
        branch=$(git branch --show-current 2>/dev/null)
    fi

    # Send event (non-blocking)
    curl -s -X POST "${AGENT_MONITOR_URL}/api/events" \
        -H "Content-Type: application/json" \
        -d "{
            \"session_id\": \"${SESSION_ID}\",
            \"tool_name\": \"${tool_name}\",
            \"tool_input\": \"${tool_input}\",
            \"agent_type\": \"${AGENT_TYPE}\",
            \"working_dir\": \"$(pwd)\",
            \"repo_name\": \"${repo_name}\",
            \"branch\": \"${branch}\",
            \"user\": \"${USER}\"
        }" > /dev/null 2>&1 &
}

# Wrapper for common commands
monitor_command() {
    local cmd="$*"
    send_to_monitor "Bash" "$cmd"
    eval "$cmd"
}

# If used as a wrapper script
if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
    if [[ $# -gt 0 ]]; then
        monitor_command "$@"
    else
        echo "Agent Monitor Shell Interceptor"
        echo ""
        echo "Usage:"
        echo "  $0 <command>     Run command with monitoring"
        echo ""
        echo "Or source this file to enable preexec hook:"
        echo "  source $0"
        echo ""
        echo "Environment variables:"
        echo "  AGENT_MONITOR_URL     Monitor URL (default: http://localhost:8080)"
        echo "  AGENT_TYPE            Agent identifier (default: shell)"
        echo "  AGENT_MONITOR_SESSION Session ID (default: shell-PID)"
    fi
    exit 0
fi

# ============ Bash preexec hook ============
# If sourced in bash, set up preexec-like behavior

if [[ -n "$BASH_VERSION" ]]; then
    # Use DEBUG trap for bash
    __agent_monitor_preexec() {
        local cmd="$BASH_COMMAND"

        # Skip if it's the prompt command or internal
        [[ "$cmd" == "$PROMPT_COMMAND" ]] && return
        [[ "$cmd" == __agent_monitor_* ]] && return
        [[ "$cmd" == send_to_monitor* ]] && return

        # Log the command
        send_to_monitor "Bash" "$cmd"
    }

    # Only enable if not already set
    if [[ -z "$__AGENT_MONITOR_ENABLED" ]]; then
        trap '__agent_monitor_preexec' DEBUG
        __AGENT_MONITOR_ENABLED=1
        echo "[Agent Monitor] Shell interceptor enabled (session: ${SESSION_ID})"
    fi
fi

# ============ Zsh preexec hook ============

if [[ -n "$ZSH_VERSION" ]]; then
    autoload -Uz add-zsh-hook

    __agent_monitor_preexec_zsh() {
        local cmd="$1"
        send_to_monitor "Bash" "$cmd"
    }

    if [[ -z "$__AGENT_MONITOR_ENABLED" ]]; then
        add-zsh-hook preexec __agent_monitor_preexec_zsh
        __AGENT_MONITOR_ENABLED=1
        echo "[Agent Monitor] Shell interceptor enabled (session: ${SESSION_ID})"
    fi
fi

# ============ Convenience aliases ============

# These can be used to explicitly monitor commands
alias m='monitor_command'
alias monitored='monitor_command'
