# Cursor Integration

Monitor AI agent actions from Cursor IDE.

## Integration Options

### Option 1: Shell Interceptor (Easiest)

Add to your shell profile (`~/.zshrc` or `~/.bashrc`):

```bash
# Agent Monitor for Cursor
export AGENT_MONITOR_URL="http://localhost:8080"
export AGENT_TYPE="cursor"
source /path/to/agent-monitor/integrations/shell_interceptor.sh
```

This will automatically log all terminal commands Cursor executes.

### Option 2: VS Code Extension

Install the Agent Monitor extension in Cursor (coming soon).

### Option 3: LLM Proxy (Most Comprehensive)

Route Cursor's API calls through the proxy:

1. Start the proxy:
   ```bash
   python integrations/llm_proxy.py
   ```

2. Configure Cursor to use the proxy:
   - Go to Cursor Settings > Models
   - Set custom API endpoint to `http://localhost:8081/anthropic` (for Claude)
   - Or `http://localhost:8081/openai` (for GPT models)

## What Gets Monitored

| Action | Tool Name | Example |
|--------|-----------|---------|
| Terminal commands | `Bash` | `npm install axios` |
| File reads | `Read` | `/src/index.ts` |
| File writes | `Write` | `/src/utils.ts` |
| API calls (via proxy) | `function_name` | Tool calls from LLM |

## Viewing Events

1. Start the monitor: `cd backend && python main.py`
2. Open dashboard: http://localhost:8080
3. Filter by agent type: "cursor"
