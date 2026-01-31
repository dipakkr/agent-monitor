# Antigravity Integration

Monitor AI agent actions from Antigravity.

## Quick Start

### Option 1: Python SDK (If Antigravity is Python-based)

```python
from integrations.sdk import AgentMonitor

# Initialize monitor for Antigravity
monitor = AgentMonitor(
    agent_type="antigravity",
    org_id="your-org",
    server_url="http://localhost:8080"
)

# Wrap your tool execution
@monitor.track
def execute_action(action_type: str, params: dict):
    # Your Antigravity logic here
    pass

# Or log manually
monitor.log_event("antigravity_action", json.dumps({
    "action": "file_edit",
    "target": "/path/to/file"
}))
```

### Option 2: HTTP API (Language-agnostic)

```bash
curl -X POST http://localhost:8080/api/events \
  -H "Content-Type: application/json" \
  -d '{
    "session_id": "antigravity-session-123",
    "tool_name": "your_action_name",
    "tool_input": "action details here",
    "agent_type": "antigravity",
    "org_id": "your-org",
    "working_dir": "/path/to/workspace",
    "metadata": {
      "antigravity_version": "1.0",
      "custom_field": "value"
    }
  }'
```

### Option 3: Middleware/Hook Pattern

If Antigravity supports hooks or middleware, add this wrapper:

```python
from integrations.antigravity.hook import AntigravityMonitor

# Create monitor instance
monitor = AntigravityMonitor()

# Register with Antigravity (adjust based on Antigravity's API)
antigravity.register_pre_action_hook(monitor.pre_action)
antigravity.register_post_action_hook(monitor.post_action)
```

## Custom Integration

See `hook.py` for a customizable integration template.
