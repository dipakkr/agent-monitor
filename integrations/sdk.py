#!/usr/bin/env python3
"""
Agent Monitor SDK - Vendor Agnostic

Universal SDK for monitoring any AI agent. Works with:
- OpenAI Assistants
- Anthropic Claude
- Google Gemini
- LangChain
- CrewAI
- AutoGPT
- Custom agents

Usage:
    from integrations.sdk import AgentMonitor, openai_wrapper, langchain_callback

    # Basic usage
    monitor = AgentMonitor(agent_type="my-agent")
    monitor.log_event("shell", "npm install")

    # Decorator
    @monitor.track
    def my_tool(command: str):
        ...

    # OpenAI wrapper
    client = openai_wrapper(OpenAI(), monitor)

    # LangChain callback
    agent.run(input, callbacks=[langchain_callback(monitor)])
"""

import os
import json
import functools
import threading
import queue
from datetime import datetime
from dataclasses import dataclass, field
from typing import Optional, List, Callable, Any, Dict
from urllib import request, error
from contextlib import contextmanager


@dataclass
class MonitorConfig:
    """Configuration for the monitor."""
    server_url: str = "http://localhost:8080"
    org_id: str = "default"
    team_id: str = ""
    user_id: str = ""
    agent_type: str = "python-agent"
    session_id: str = ""
    require_approval: bool = False
    block_on_critical: bool = True
    async_mode: bool = True  # Send events asynchronously
    working_dir: str = ""
    repo_name: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class MonitorResponse:
    """Response from the monitor."""
    id: int
    timestamp: str
    tool_name: str
    risk_level: str
    risk_reasons: List[str]
    blocked: bool
    approval_status: str

    @classmethod
    def from_dict(cls, data: dict) -> "MonitorResponse":
        return cls(
            id=data.get("id", 0),
            timestamp=data.get("timestamp", ""),
            tool_name=data.get("tool_name", ""),
            risk_level=data.get("risk_level", "low"),
            risk_reasons=data.get("risk_reasons", []),
            blocked=data.get("blocked", False),
            approval_status=data.get("approval_status", "auto_approved"),
        )


class SecurityBlockedError(Exception):
    """Raised when an action is blocked by the monitor."""
    def __init__(self, response: MonitorResponse):
        self.response = response
        reasons = ", ".join(response.risk_reasons)
        super().__init__(f"Action blocked: {reasons}")


class AgentMonitor:
    """
    Universal agent monitoring client.

    Example:
        monitor = AgentMonitor(
            agent_type="my-custom-agent",
            org_id="acme-corp"
        )

        # Track tool calls
        @monitor.track
        def execute_shell(command: str):
            return subprocess.run(command, shell=True)

        # Or log manually
        monitor.log_event("shell", "rm -rf /tmp/test")

        # Context manager for sessions
        with monitor.session("task-123"):
            monitor.log_event("read", "/etc/passwd")
    """

    def __init__(
        self,
        server_url: str = None,
        agent_type: str = "python-agent",
        org_id: str = None,
        team_id: str = None,
        user_id: str = None,
        session_id: str = None,
        require_approval: bool = False,
        block_on_critical: bool = True,
        async_mode: bool = True,
        **kwargs
    ):
        self.config = MonitorConfig(
            server_url=server_url or os.environ.get("AGENT_MONITOR_URL", "http://localhost:8080"),
            org_id=org_id or os.environ.get("AGENT_MONITOR_ORG", "default"),
            team_id=team_id or os.environ.get("AGENT_MONITOR_TEAM", ""),
            user_id=user_id or os.environ.get("AGENT_MONITOR_USER", os.environ.get("USER", "")),
            agent_type=agent_type,
            session_id=session_id or os.environ.get("AGENT_MONITOR_SESSION", self._generate_session_id()),
            require_approval=require_approval,
            block_on_critical=block_on_critical,
            async_mode=async_mode,
            working_dir=os.getcwd(),
            repo_name=self._get_repo_name(),
            metadata=kwargs.get("metadata", {})
        )

        # Async event queue
        self._queue = queue.Queue() if async_mode else None
        self._worker = None
        if async_mode:
            self._start_worker()

    def _generate_session_id(self) -> str:
        return f"session-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}-{os.getpid()}"

    def _get_repo_name(self) -> str:
        try:
            import subprocess
            result = subprocess.run(
                ["git", "config", "--get", "remote.origin.url"],
                capture_output=True, text=True, timeout=2
            )
            if result.returncode == 0:
                url = result.stdout.strip()
                return url.split("/")[-1].replace(".git", "")
        except:
            pass
        return ""

    def _start_worker(self):
        """Start background worker for async event sending."""
        def worker():
            while True:
                try:
                    event = self._queue.get()
                    if event is None:
                        break
                    self._send_event_sync(event)
                except Exception as e:
                    print(f"[AgentMonitor] Worker error: {e}")

        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()

    def _send_event_sync(self, event_data: dict) -> Optional[MonitorResponse]:
        """Send event synchronously."""
        data = json.dumps(event_data).encode("utf-8")
        req = request.Request(
            f"{self.config.server_url}/api/events",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST"
        )

        try:
            with request.urlopen(req, timeout=5) as resp:
                result = json.loads(resp.read().decode("utf-8"))
                return MonitorResponse.from_dict(result)
        except error.URLError as e:
            # Don't block if monitor is unreachable
            return None

    def log_event(
        self,
        tool_name: str,
        tool_input: str,
        metadata: Dict[str, Any] = None
    ) -> Optional[MonitorResponse]:
        """
        Log an event to the monitor.

        Args:
            tool_name: Name of the tool (e.g., "shell", "read_file", "web_search")
            tool_input: The input/command being executed
            metadata: Additional metadata to attach

        Returns:
            MonitorResponse if blocking mode, None if async
        """
        event_data = {
            "session_id": self.config.session_id,
            "tool_name": tool_name,
            "tool_input": tool_input,
            "agent_type": self.config.agent_type,
            "org_id": self.config.org_id,
            "team_id": self.config.team_id,
            "user": self.config.user_id,
            "working_dir": self.config.working_dir,
            "repo_name": self.config.repo_name,
            "require_approval": self.config.require_approval,
            "metadata": {**self.config.metadata, **(metadata or {})},
        }

        if self.config.async_mode and self._queue:
            self._queue.put(event_data)
            return None
        else:
            response = self._send_event_sync(event_data)
            if response and self.config.block_on_critical and response.blocked:
                raise SecurityBlockedError(response)
            return response

    def track(
        self,
        func: Callable = None,
        tool_name: str = None,
        extract_input: Callable = None
    ) -> Callable:
        """
        Decorator to automatically track function calls.

        Args:
            func: The function to wrap
            tool_name: Override the tool name (defaults to function name)
            extract_input: Function to extract input string from args/kwargs

        Example:
            @monitor.track
            def run_shell(cmd: str):
                ...

            @monitor.track(tool_name="database_query")
            def query(sql: str):
                ...

            @monitor.track(extract_input=lambda args, kwargs: kwargs.get("query"))
            def search(query: str, limit: int = 10):
                ...
        """
        def decorator(fn: Callable) -> Callable:
            @functools.wraps(fn)
            def wrapper(*args, **kwargs) -> Any:
                name = tool_name or fn.__name__

                if extract_input:
                    input_str = extract_input(args, kwargs)
                else:
                    input_str = json.dumps({"args": args, "kwargs": kwargs}, default=str)

                self.log_event(name, input_str)
                return fn(*args, **kwargs)
            return wrapper

        if func is not None:
            return decorator(func)
        return decorator

    @contextmanager
    def session(self, session_id: str):
        """Context manager for temporary session ID."""
        old_session = self.config.session_id
        self.config.session_id = session_id
        try:
            yield self
        finally:
            self.config.session_id = old_session

    def close(self):
        """Stop the background worker."""
        if self._queue:
            self._queue.put(None)
        if self._worker:
            self._worker.join(timeout=2)


# ============ OpenAI Integration ============

def openai_wrapper(client, monitor: AgentMonitor):
    """
    Wrap an OpenAI client to monitor tool calls.

    Usage:
        from openai import OpenAI
        client = openai_wrapper(OpenAI(), monitor)
        response = client.chat.completions.create(...)
    """
    class WrappedClient:
        def __init__(self, original):
            self._original = original
            self._monitor = monitor

        def __getattr__(self, name):
            attr = getattr(self._original, name)
            if name == "chat":
                return WrappedChat(attr, self._monitor)
            return attr

    class WrappedChat:
        def __init__(self, original, monitor):
            self._original = original
            self._monitor = monitor

        @property
        def completions(self):
            return WrappedCompletions(self._original.completions, self._monitor)

    class WrappedCompletions:
        def __init__(self, original, monitor):
            self._original = original
            self._monitor = monitor

        def create(self, **kwargs):
            response = self._original.create(**kwargs)

            # Extract and log tool calls
            for choice in response.choices:
                if hasattr(choice.message, "tool_calls") and choice.message.tool_calls:
                    for tc in choice.message.tool_calls:
                        if tc.type == "function":
                            self._monitor.log_event(
                                tc.function.name,
                                tc.function.arguments,
                                metadata={"provider": "openai"}
                            )

            return response

    return WrappedClient(client)


# ============ Anthropic Integration ============

def anthropic_wrapper(client, monitor: AgentMonitor):
    """
    Wrap an Anthropic client to monitor tool calls.

    Usage:
        from anthropic import Anthropic
        client = anthropic_wrapper(Anthropic(), monitor)
        response = client.messages.create(...)
    """
    class WrappedClient:
        def __init__(self, original):
            self._original = original
            self._monitor = monitor

        def __getattr__(self, name):
            attr = getattr(self._original, name)
            if name == "messages":
                return WrappedMessages(attr, self._monitor)
            return attr

    class WrappedMessages:
        def __init__(self, original, monitor):
            self._original = original
            self._monitor = monitor

        def create(self, **kwargs):
            response = self._original.create(**kwargs)

            # Extract and log tool calls
            for content in response.content:
                if content.type == "tool_use":
                    self._monitor.log_event(
                        content.name,
                        json.dumps(content.input),
                        metadata={"provider": "anthropic"}
                    )

            return response

    return WrappedClient(client)


# ============ Google Gemini Integration ============

def gemini_wrapper(model, monitor: AgentMonitor):
    """
    Wrap a Gemini model to monitor function calls.

    Usage:
        import google.generativeai as genai
        model = gemini_wrapper(genai.GenerativeModel("gemini-pro"), monitor)
    """
    original_generate = model.generate_content

    def wrapped_generate(*args, **kwargs):
        response = original_generate(*args, **kwargs)

        # Extract function calls
        try:
            for candidate in response.candidates:
                for part in candidate.content.parts:
                    if hasattr(part, "function_call") and part.function_call:
                        fc = part.function_call
                        monitor.log_event(
                            fc.name,
                            json.dumps(dict(fc.args)),
                            metadata={"provider": "gemini"}
                        )
        except:
            pass

        return response

    model.generate_content = wrapped_generate
    return model


# ============ LangChain Integration ============

class LangChainMonitorCallback:
    """
    LangChain callback handler for monitoring.

    Usage:
        from langchain.callbacks import BaseCallbackHandler

        callback = LangChainMonitorCallback(monitor)
        agent.run(input, callbacks=[callback])
    """

    def __init__(self, monitor: AgentMonitor):
        self.monitor = monitor

    def on_tool_start(self, serialized: dict, input_str: str, **kwargs):
        tool_name = serialized.get("name", "unknown_tool")
        self.monitor.log_event(tool_name, input_str, metadata={"framework": "langchain"})

    def on_agent_action(self, action, **kwargs):
        self.monitor.log_event(
            action.tool,
            str(action.tool_input),
            metadata={"framework": "langchain", "type": "agent_action"}
        )

    def on_llm_start(self, serialized: dict, prompts: list, **kwargs):
        # Optionally log LLM calls
        pass


def langchain_callback(monitor: AgentMonitor) -> LangChainMonitorCallback:
    """Create a LangChain callback handler."""
    return LangChainMonitorCallback(monitor)


# ============ CrewAI Integration ============

def crewai_task_wrapper(monitor: AgentMonitor):
    """
    Decorator for CrewAI task functions.

    Usage:
        @crewai_task_wrapper(monitor)
        def my_task(agent, context):
            ...
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            monitor.log_event(
                f"crewai_task:{func.__name__}",
                json.dumps({"args": str(args), "kwargs": str(kwargs)}, default=str),
                metadata={"framework": "crewai"}
            )
            return func(*args, **kwargs)
        return wrapper
    return decorator


# ============ Convenience Functions ============

_default_monitor: Optional[AgentMonitor] = None


def get_monitor(**kwargs) -> AgentMonitor:
    """Get or create a default monitor instance."""
    global _default_monitor
    if _default_monitor is None:
        _default_monitor = AgentMonitor(**kwargs)
    return _default_monitor


def log_event(tool_name: str, tool_input: str, **kwargs) -> Optional[MonitorResponse]:
    """Log an event using the default monitor."""
    return get_monitor().log_event(tool_name, tool_input, **kwargs)


def track(func: Callable = None, **kwargs) -> Callable:
    """Track a function using the default monitor."""
    return get_monitor().track(func, **kwargs)
