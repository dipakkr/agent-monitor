# Agent Monitor Integrations

Vendor-agnostic integrations for monitoring AI agents across your organization.

## Quick Start

### 1. LLM API Proxy (Recommended for org-wide monitoring)

Intercepts all LLM API calls before they reach the provider. Works with OpenAI, Anthropic, Google, and any OpenAI-compatible API.

```bash
# Start the proxy
python integrations/llm_proxy.py

# Configure your apps to use the proxy
export OPENAI_BASE_URL=http://localhost:8081/openai
export ANTHROPIC_BASE_URL=http://localhost:8081/anthropic
export GEMINI_BASE_URL=http://localhost:8081/gemini
```

### 2. Python SDK

For custom agents and LangChain:

```python
from integrations.sdk import AgentMonitor

monitor = AgentMonitor(
    server_url="http://localhost:8080",
    agent_type="my-custom-agent",
    org_id="my-org"
)

@monitor.track
def execute_shell(command: str):
    # Your code here
    pass
```

### 3. JavaScript/TypeScript SDK

```typescript
import { AgentMonitor } from './integrations/sdk-js';

const monitor = new AgentMonitor({
  serverUrl: 'http://localhost:8080',
  agentType: 'cursor',
  orgId: 'my-org'
});

await monitor.logEvent('shell', 'npm install axios');
```

### 4. IDE Integrations

- **Claude Code**: Use the hook in `hooks/monitor_hook.py`
- **Cursor**: Install the VS Code extension (coming soon)
- **Windsurf**: Use the shell wrapper

## Architecture

```
Your App → LLM Proxy → Agent Monitor → OpenAI/Claude/Gemini
              ↓
         Dashboard
```

## Supported Agents

| Agent | Integration Method |
|-------|-------------------|
| Claude Code | Hook (PreToolCall) |
| Cursor | VS Code Extension / Shell Wrapper |
| OpenAI Assistants | SDK / LLM Proxy |
| Gemini | SDK / LLM Proxy |
| LangChain | Python SDK Callback |
| CrewAI | Python SDK |
| AutoGPT | Python SDK |
| Custom Agents | SDK (Python/JS) |
