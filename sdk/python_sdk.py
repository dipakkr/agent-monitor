"""
Agent Monitor Python SDK
Use this to integrate monitoring with any Python-based AI agent.

Example usage with LangChain:
    from agent_monitor import AgentMonitor

    monitor = AgentMonitor()

    # Wrap your tool calls
    @monitor.track
    def my_tool(input):
        return do_something(input)

    # Or manually log
    response = monitor.log_event("MyTool", "tool input here")
    if response.blocked:
        raise SecurityException("Action blocked")
"""

import urllib.request
import urllib.error
import json
import os
import functools
from dataclasses import dataclass
from typing import Optional, List, Callable, Any


@dataclass
class MonitorResponse:
    id: int
    timestamp: str
    tool_name: str
    risk_level: str
    risk_reasons: List[str]
    blocked: bool

    @classmethod
    def from_dict(cls, data: dict) -> "MonitorResponse":
        return cls(
            id=data.get("id", 0),
            timestamp=data.get("timestamp", ""),
            tool_name=data.get("tool_name", ""),
            risk_level=data.get("risk_level", "low"),
            risk_reasons=data.get("risk_reasons", []),
            blocked=data.get("blocked", False),
        )


class SecurityBlockedError(Exception):
    """Raised when an action is blocked by the monitor."""
    def __init__(self, response: MonitorResponse):
        self.response = response
        reasons = ", ".join(response.risk_reasons)
        super().__init__(f"Action blocked: {reasons}")


class AgentMonitor:
    """Client for the Agent Monitor service."""

    def __init__(
        self,
        server_url: str = None,
        session_id: str = None,
        agent_type: str = "python-agent",
        block_on_critical: bool = True,
    ):
        self.server_url = server_url or os.environ.get("AGENT_MONITOR_URL", "http://localhost:8080")
        self.session_id = session_id or os.environ.get("AGENT_MONITOR_SESSION", "python-default")
        self.agent_type = agent_type
        self.block_on_critical = block_on_critical

    def log_event(self, tool_name: str, tool_input: str) -> Optional[MonitorResponse]:
        """Log an event to the monitor and check for security issues."""
        data = json.dumps({
            "session_id": self.session_id,
            "tool_name": tool_name,
            "tool_input": tool_input,
            "agent_type": self.agent_type,
        }).encode("utf-8")

        req = urllib.request.Request(
            f"{self.server_url}/api/events",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST"
        )

        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                response = MonitorResponse.from_dict(result)

                if self.block_on_critical and response.blocked:
                    raise SecurityBlockedError(response)

                return response
        except urllib.error.URLError:
            # Don't block if monitor is unreachable
            return None

    def track(self, func: Callable = None, tool_name: str = None) -> Callable:
        """
        Decorator to automatically track function calls.

        Usage:
            @monitor.track
            def my_function(input):
                ...

            @monitor.track(tool_name="CustomName")
            def another_function(input):
                ...
        """
        def decorator(fn: Callable) -> Callable:
            @functools.wraps(fn)
            def wrapper(*args, **kwargs) -> Any:
                # Get tool name
                name = tool_name or fn.__name__

                # Get input representation
                input_str = json.dumps({"args": args, "kwargs": kwargs}, default=str)

                # Log the event
                self.log_event(name, input_str)

                # Execute the function
                return fn(*args, **kwargs)
            return wrapper

        if func is not None:
            return decorator(func)
        return decorator


# Convenience instance
_default_monitor = None


def get_monitor(**kwargs) -> AgentMonitor:
    """Get or create a default monitor instance."""
    global _default_monitor
    if _default_monitor is None:
        _default_monitor = AgentMonitor(**kwargs)
    return _default_monitor


# LangChain integration
class MonitorCallbackHandler:
    """
    LangChain callback handler for monitoring.

    Usage:
        from langchain.callbacks import BaseCallbackHandler
        from agent_monitor import MonitorCallbackHandler

        handler = MonitorCallbackHandler()
        agent.run(input, callbacks=[handler])
    """

    def __init__(self, monitor: AgentMonitor = None):
        self.monitor = monitor or get_monitor(agent_type="langchain")

    def on_tool_start(self, serialized: dict, input_str: str, **kwargs):
        """Called when a tool starts running."""
        tool_name = serialized.get("name", "unknown_tool")
        self.monitor.log_event(tool_name, input_str)

    def on_llm_start(self, serialized: dict, prompts: list, **kwargs):
        """Called when LLM starts."""
        self.monitor.log_event("LLM", json.dumps(prompts))
