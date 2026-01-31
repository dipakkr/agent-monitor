#!/usr/bin/env python3
"""
Agent Monitor Hook for Claude Code
Intercepts tool calls, sends to monitor, and waits for approval if needed.
"""

import sys
import json
import os
import subprocess
import urllib.request
import urllib.error
import time

MONITOR_URL = os.environ.get("AGENT_MONITOR_URL", "http://localhost:8080")
REQUIRE_APPROVAL = os.environ.get("AGENT_MONITOR_REQUIRE_APPROVAL", "false").lower() == "true"
APPROVAL_TIMEOUT = int(os.environ.get("AGENT_MONITOR_APPROVAL_TIMEOUT", "60"))  # seconds


def get_git_info():
    try:
        repo_url = subprocess.run(["git", "config", "--get", "remote.origin.url"],
            capture_output=True, text=True, timeout=2).stdout.strip()
        repo_name = repo_url.split("/")[-1].replace(".git", "") if repo_url else None
        branch = subprocess.run(["git", "branch", "--show-current"],
            capture_output=True, text=True, timeout=2).stdout.strip()
        return repo_name, branch
    except:
        return None, None


def get_context():
    cwd = os.getcwd()
    repo_name, branch = get_git_info()
    session_id = os.environ.get("CLAUDE_SESSION_ID", f"pid-{os.getppid()}")
    return {
        "working_dir": cwd,
        "repo_name": repo_name,
        "branch": branch,
        "session_id": session_id,
        "user": os.environ.get("USER", "unknown"),
    }


def send_event(tool_name: str, tool_input: str, context: dict, require_approval: bool) -> dict:
    data = json.dumps({
        "session_id": context.get("session_id", "unknown"),
        "tool_name": tool_name,
        "tool_input": tool_input,
        "agent_type": "claude-code",
        "working_dir": context.get("working_dir", ""),
        "repo_name": context.get("repo_name", ""),
        "branch": context.get("branch", ""),
        "user": context.get("user", ""),
        "require_approval": require_approval,
    }).encode("utf-8")

    req = urllib.request.Request(
        f"{MONITOR_URL}/api/events",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError) as e:
        return {"blocked": False, "approval_status": "auto_approved", "error": str(e)}


def wait_for_approval(event_id: int, timeout: int) -> str:
    """Poll for approval status."""
    start_time = time.time()
    print(f"⏳ Waiting for approval (ID: {event_id})...", file=sys.stderr)

    while time.time() - start_time < timeout:
        try:
            req = urllib.request.Request(f"{MONITOR_URL}/api/events/{event_id}/status")
            with urllib.request.urlopen(req, timeout=5) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                status = result.get("approval_status", "pending")

                if status == "approved":
                    print("✅ Approved!", file=sys.stderr)
                    return "approved"
                elif status == "denied":
                    print("❌ Denied!", file=sys.stderr)
                    return "denied"
                elif status == "auto_approved":
                    print("✅ Auto-approved!", file=sys.stderr)
                    return "approved"

        except Exception as e:
            pass

        time.sleep(1)

    print("⏰ Approval timeout - denying by default", file=sys.stderr)
    return "timeout"


def main():
    context = get_context()

    try:
        raw_input = sys.stdin.read()
        hook_data = json.loads(raw_input)
    except json.JSONDecodeError:
        hook_data = {"tool_name": "Unknown", "tool_input": {"raw": raw_input}}

    tool_name = hook_data.get("tool_name", "Unknown")
    tool_input = hook_data.get("tool_input", {})

    if isinstance(tool_input, dict):
        if "command" in tool_input:
            tool_input_str = tool_input["command"]
        elif "file_path" in tool_input:
            tool_input_str = tool_input["file_path"]
        else:
            tool_input_str = json.dumps(tool_input)
    else:
        tool_input_str = str(tool_input)

    # Send event
    response = send_event(tool_name, tool_input_str, context, REQUIRE_APPROVAL)

    risk_level = response.get("risk_level", "low")
    approval_status = response.get("approval_status", "auto_approved")
    event_id = response.get("id")

    # Show warnings
    if risk_level == "critical":
        print(f"🚨 Critical: {', '.join(response.get('risk_reasons', []))}", file=sys.stderr)
    elif risk_level == "high":
        print(f"⚠️  High risk: {', '.join(response.get('risk_reasons', []))}", file=sys.stderr)

    # Handle approval workflow
    if approval_status == "pending" and event_id:
        final_status = wait_for_approval(event_id, APPROVAL_TIMEOUT)
        if final_status != "approved":
            sys.exit(1)  # Block the action

    # Allow action
    sys.exit(0)


if __name__ == "__main__":
    main()
