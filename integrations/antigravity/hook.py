#!/usr/bin/env python3
"""
Antigravity Integration for Agent Monitor

Customize this file based on Antigravity's architecture.
This template provides common integration patterns.

Usage:
    from integrations.antigravity.hook import AntigravityMonitor

    monitor = AntigravityMonitor()

    # Option 1: Decorator pattern
    @monitor.track_action
    def my_action(params):
        ...

    # Option 2: Context manager
    with monitor.action_context("file_edit", "/path/to/file"):
        # perform action
        pass

    # Option 3: Manual logging
    monitor.log_action("shell", "npm install")
"""

import os
import sys
import json
import time
import functools
from datetime import datetime
from typing import Optional, Dict, Any, Callable
from contextlib import contextmanager

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sdk import AgentMonitor, MonitorResponse


class AntigravityMonitor:
    """
    Monitor for Antigravity agent actions.

    Customize the action_mappings to match Antigravity's action types.
    """

    # Map Antigravity actions to monitor tool names
    ACTION_MAPPINGS = {
        # Antigravity action -> Monitor tool name
        "file_read": "Read",
        "file_write": "Write",
        "file_edit": "Edit",
        "shell": "Bash",
        "terminal": "Bash",
        "execute": "Bash",
        "search": "Grep",
        "find": "Glob",
        "web_fetch": "WebFetch",
        "api_call": "API",
        # Add more mappings as needed
    }

    def __init__(
        self,
        org_id: str = None,
        team_id: str = None,
        session_id: str = None,
        require_approval: bool = False,
        **kwargs
    ):
        self.monitor = AgentMonitor(
            agent_type="antigravity",
            org_id=org_id or os.environ.get("ANTIGRAVITY_ORG", "default"),
            team_id=team_id or os.environ.get("ANTIGRAVITY_TEAM", ""),
            session_id=session_id or f"antigravity-{datetime.now().strftime('%Y%m%d%H%M%S')}",
            require_approval=require_approval,
            **kwargs
        )

    def _map_action(self, action_type: str) -> str:
        """Map Antigravity action type to monitor tool name."""
        return self.ACTION_MAPPINGS.get(action_type, action_type)

    def log_action(
        self,
        action_type: str,
        action_input: str,
        metadata: Dict[str, Any] = None
    ) -> Optional[MonitorResponse]:
        """
        Log an Antigravity action to the monitor.

        Args:
            action_type: Type of action (e.g., "file_edit", "shell")
            action_input: The input/target of the action
            metadata: Additional metadata

        Returns:
            MonitorResponse or None
        """
        tool_name = self._map_action(action_type)

        return self.monitor.log_event(
            tool_name=tool_name,
            tool_input=action_input,
            metadata={
                "antigravity_action": action_type,
                "source": "antigravity",
                **(metadata or {})
            }
        )

    def track_action(
        self,
        func: Callable = None,
        action_type: str = None,
        extract_input: Callable = None
    ) -> Callable:
        """
        Decorator to automatically track Antigravity actions.

        Usage:
            @monitor.track_action
            def edit_file(path: str, content: str):
                ...

            @monitor.track_action(action_type="shell")
            def run_command(cmd: str):
                ...
        """
        def decorator(fn: Callable) -> Callable:
            @functools.wraps(fn)
            def wrapper(*args, **kwargs):
                action = action_type or fn.__name__

                if extract_input:
                    input_str = extract_input(args, kwargs)
                elif args:
                    input_str = str(args[0])
                else:
                    input_str = json.dumps(kwargs, default=str)

                self.log_action(action, input_str)
                return fn(*args, **kwargs)
            return wrapper

        if func is not None:
            return decorator(func)
        return decorator

    @contextmanager
    def action_context(self, action_type: str, action_input: str, metadata: Dict = None):
        """
        Context manager for tracking actions.

        Usage:
            with monitor.action_context("file_edit", "/path/to/file"):
                # perform the action
                pass
        """
        start_time = time.time()
        response = self.log_action(action_type, action_input, {
            "status": "started",
            **(metadata or {})
        })

        try:
            yield response
        except Exception as e:
            # Log failure
            self.log_action(action_type, action_input, {
                "status": "failed",
                "error": str(e),
                "duration_ms": int((time.time() - start_time) * 1000)
            })
            raise
        else:
            # Optionally log completion
            pass

    # ============ Antigravity-specific hooks ============

    def pre_action(self, action: Dict[str, Any]) -> Dict[str, Any]:
        """
        Pre-action hook for Antigravity.

        Register this with Antigravity's hook system:
            antigravity.register_pre_hook(monitor.pre_action)

        Returns the action (possibly modified) or raises to block.
        """
        action_type = action.get("type", "unknown")
        action_input = action.get("input", str(action))

        response = self.log_action(action_type, action_input, {
            "hook": "pre_action",
            "full_action": action
        })

        # Block if monitor says so
        if response and response.blocked:
            raise PermissionError(
                f"Action blocked by Agent Monitor: {', '.join(response.risk_reasons)}"
            )

        return action

    def post_action(self, action: Dict[str, Any], result: Any) -> None:
        """
        Post-action hook for Antigravity.

        Register this with Antigravity's hook system:
            antigravity.register_post_hook(monitor.post_action)
        """
        action_type = action.get("type", "unknown")
        self.log_action(action_type, str(result)[:500], {
            "hook": "post_action",
            "status": "completed"
        })


# ============ Middleware Pattern ============

class AntigravityMiddleware:
    """
    Middleware for Antigravity that monitors all actions.

    Usage:
        middleware = AntigravityMiddleware()

        # Wrap Antigravity's action executor
        original_execute = antigravity.execute
        antigravity.execute = middleware.wrap(original_execute)
    """

    def __init__(self, **kwargs):
        self.monitor = AntigravityMonitor(**kwargs)

    def wrap(self, execute_fn: Callable) -> Callable:
        """Wrap an execute function with monitoring."""
        @functools.wraps(execute_fn)
        def wrapper(action: Dict[str, Any], *args, **kwargs):
            # Pre-action logging
            action = self.monitor.pre_action(action)

            # Execute
            result = execute_fn(action, *args, **kwargs)

            # Post-action logging
            self.monitor.post_action(action, result)

            return result
        return wrapper


# ============ CLI ============

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Antigravity Agent Monitor")
    parser.add_argument("--test", action="store_true", help="Send test event")
    parser.add_argument("--action", default="shell", help="Action type")
    parser.add_argument("--input", default="echo 'test'", help="Action input")
    args = parser.parse_args()

    monitor = AntigravityMonitor()

    if args.test:
        print(f"Sending test event: {args.action} -> {args.input}")
        response = monitor.log_action(args.action, args.input)
        if response:
            print(f"Response: {response}")
            print(f"Risk level: {response.risk_level}")
            if response.risk_reasons:
                print(f"Reasons: {', '.join(response.risk_reasons)}")
        else:
            print("Failed to send event (monitor may be offline)")
    else:
        print("Use --test to send a test event")
        print("Example: python hook.py --test --action shell --input 'rm -rf /'")
