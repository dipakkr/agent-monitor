#!/usr/bin/env python3
"""
Cursor IDE Integration for Agent Monitor

This script monitors Cursor's AI agent actions by:
1. Watching terminal output
2. Intercepting file operations
3. Logging LLM-triggered actions

Usage:
    # Run in background while using Cursor
    python cursor_hook.py

    # Or import in your Cursor extension
    from cursor_hook import CursorMonitor
"""

import os
import sys
import json
import time
import subprocess
import urllib.request
import urllib.error
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict, Any
import threading

MONITOR_URL = os.environ.get("AGENT_MONITOR_URL", "http://localhost:8080")
ORG_ID = os.environ.get("AGENT_MONITOR_ORG", "default")


class CursorMonitor:
    """Monitor for Cursor IDE agent actions."""

    def __init__(
        self,
        monitor_url: str = MONITOR_URL,
        org_id: str = ORG_ID,
        workspace_path: str = None
    ):
        self.monitor_url = monitor_url
        self.org_id = org_id
        self.workspace_path = workspace_path or os.getcwd()
        self.session_id = f"cursor-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        self._get_git_info()

    def _get_git_info(self):
        """Get git repository info."""
        try:
            self.repo_name = subprocess.run(
                ["git", "config", "--get", "remote.origin.url"],
                capture_output=True, text=True, cwd=self.workspace_path, timeout=2
            ).stdout.strip().split("/")[-1].replace(".git", "")

            self.branch = subprocess.run(
                ["git", "branch", "--show-current"],
                capture_output=True, text=True, cwd=self.workspace_path, timeout=2
            ).stdout.strip()
        except:
            self.repo_name = Path(self.workspace_path).name
            self.branch = ""

    def log_event(
        self,
        tool_name: str,
        tool_input: str,
        metadata: Dict[str, Any] = None
    ) -> Optional[dict]:
        """Send event to Agent Monitor."""
        data = json.dumps({
            "session_id": self.session_id,
            "tool_name": tool_name,
            "tool_input": tool_input,
            "agent_type": "cursor",
            "org_id": self.org_id,
            "working_dir": self.workspace_path,
            "repo_name": self.repo_name,
            "branch": self.branch,
            "user": os.environ.get("USER", "unknown"),
            "metadata": metadata or {},
        }).encode("utf-8")

        req = urllib.request.Request(
            f"{self.monitor_url}/api/events",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST"
        )

        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                self._print_risk_warning(result)
                return result
        except urllib.error.URLError as e:
            return None

    def _print_risk_warning(self, result: dict):
        """Print warning for risky actions."""
        risk_level = result.get("risk_level", "low")
        if risk_level == "critical":
            print(f"\033[91m[CRITICAL] {', '.join(result.get('risk_reasons', []))}\033[0m")
        elif risk_level == "high":
            print(f"\033[93m[HIGH RISK] {', '.join(result.get('risk_reasons', []))}\033[0m")

    def log_terminal_command(self, command: str):
        """Log a terminal command."""
        return self.log_event("Bash", command, {"source": "terminal"})

    def log_file_read(self, file_path: str):
        """Log a file read operation."""
        return self.log_event("Read", file_path, {"source": "file_op"})

    def log_file_write(self, file_path: str, content_preview: str = None):
        """Log a file write operation."""
        input_str = file_path
        if content_preview:
            input_str = f"{file_path}\n---\n{content_preview[:200]}..."
        return self.log_event("Write", input_str, {"source": "file_op"})

    def log_llm_tool_call(self, tool_name: str, arguments: str):
        """Log an LLM tool/function call."""
        return self.log_event(tool_name, arguments, {"source": "llm"})


# ============ File System Watcher ============

def watch_directory(monitor: CursorMonitor, path: str):
    """Watch a directory for file changes."""
    try:
        from watchdog.observers import Observer
        from watchdog.events import FileSystemEventHandler

        class FileHandler(FileSystemEventHandler):
            def on_modified(self, event):
                if not event.is_directory:
                    monitor.log_file_write(event.src_path)

            def on_created(self, event):
                if not event.is_directory:
                    monitor.log_file_write(event.src_path)

        observer = Observer()
        observer.schedule(FileHandler(), path, recursive=True)
        observer.start()
        return observer
    except ImportError:
        print("[Agent Monitor] Install watchdog for file monitoring: pip install watchdog")
        return None


# ============ Terminal Wrapper ============

def create_terminal_wrapper():
    """Create a shell function to wrap terminal commands."""
    wrapper_script = '''
# Cursor Agent Monitor wrapper
cursor_monitor() {
    local cmd="$*"
    curl -s -X POST "''' + MONITOR_URL + '''/api/events" \
        -H "Content-Type: application/json" \
        -d "{
            \\"session_id\\": \\"cursor-$$\\",
            \\"tool_name\\": \\"Bash\\",
            \\"tool_input\\": \\"$cmd\\",
            \\"agent_type\\": \\"cursor\\",
            \\"working_dir\\": \\"$(pwd)\\"
        }" > /dev/null 2>&1 &
    eval "$cmd"
}
alias cm='cursor_monitor'
'''
    return wrapper_script


# ============ Main ============

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Cursor Agent Monitor")
    parser.add_argument("--workspace", "-w", default=os.getcwd(), help="Workspace path")
    parser.add_argument("--watch", action="store_true", help="Watch for file changes")
    parser.add_argument("--shell-wrapper", action="store_true", help="Print shell wrapper script")
    args = parser.parse_args()

    if args.shell_wrapper:
        print(create_terminal_wrapper())
        sys.exit(0)

    monitor = CursorMonitor(workspace_path=args.workspace)
    print(f"""
╔══════════════════════════════════════════════════════════════╗
║              Cursor Agent Monitor                             ║
╠══════════════════════════════════════════════════════════════╣
║  Session:    {monitor.session_id}                    ║
║  Workspace:  {args.workspace[:40]}...
║  Repo:       {monitor.repo_name or 'N/A'}
║  Monitor:    {MONITOR_URL}
╚══════════════════════════════════════════════════════════════╝
""")

    if args.watch:
        print("[Watching for file changes...]")
        observer = watch_directory(monitor, args.workspace)
        if observer:
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                observer.stop()
                observer.join()
    else:
        print("Use --watch to monitor file changes")
        print("Or add to your shell: eval \"$(python cursor_hook.py --shell-wrapper)\"")
