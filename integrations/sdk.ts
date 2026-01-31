/**
 * Agent Monitor SDK - TypeScript/JavaScript
 *
 * Universal SDK for monitoring any AI agent in Node.js or browser environments.
 *
 * Usage:
 *   import { AgentMonitor } from './sdk';
 *
 *   const monitor = new AgentMonitor({
 *     agentType: 'cursor',
 *     orgId: 'my-org'
 *   });
 *
 *   await monitor.logEvent('shell', 'npm install');
 */

export interface MonitorConfig {
  serverUrl?: string;
  orgId?: string;
  teamId?: string;
  userId?: string;
  agentType?: string;
  sessionId?: string;
  requireApproval?: boolean;
  blockOnCritical?: boolean;
  metadata?: Record<string, unknown>;
}

export interface MonitorResponse {
  id: number;
  timestamp: string;
  toolName: string;
  riskLevel: 'low' | 'medium' | 'high' | 'critical';
  riskReasons: string[];
  blocked: boolean;
  approvalStatus: string;
}

export interface EventData {
  toolName: string;
  toolInput: string;
  metadata?: Record<string, unknown>;
}

export class SecurityBlockedError extends Error {
  constructor(public response: MonitorResponse) {
    super(`Action blocked: ${response.riskReasons.join(', ')}`);
    this.name = 'SecurityBlockedError';
  }
}

export class AgentMonitor {
  private config: Required<MonitorConfig>;
  private eventQueue: EventData[] = [];
  private flushInterval: NodeJS.Timer | null = null;

  constructor(config: MonitorConfig = {}) {
    this.config = {
      serverUrl: config.serverUrl || process.env.AGENT_MONITOR_URL || 'http://localhost:8080',
      orgId: config.orgId || process.env.AGENT_MONITOR_ORG || 'default',
      teamId: config.teamId || process.env.AGENT_MONITOR_TEAM || '',
      userId: config.userId || process.env.AGENT_MONITOR_USER || process.env.USER || '',
      agentType: config.agentType || 'js-agent',
      sessionId: config.sessionId || this.generateSessionId(),
      requireApproval: config.requireApproval || false,
      blockOnCritical: config.blockOnCritical || true,
      metadata: config.metadata || {},
    };

    // Start batch flush interval
    this.flushInterval = setInterval(() => this.flush(), 1000);
  }

  private generateSessionId(): string {
    return `session-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
  }

  /**
   * Log an event to the monitor
   */
  async logEvent(
    toolName: string,
    toolInput: string,
    metadata?: Record<string, unknown>
  ): Promise<MonitorResponse | null> {
    const eventData = {
      session_id: this.config.sessionId,
      tool_name: toolName,
      tool_input: toolInput,
      agent_type: this.config.agentType,
      org_id: this.config.orgId,
      team_id: this.config.teamId,
      user: this.config.userId,
      require_approval: this.config.requireApproval,
      metadata: { ...this.config.metadata, ...metadata },
    };

    try {
      const response = await fetch(`${this.config.serverUrl}/api/events`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(eventData),
      });

      if (!response.ok) {
        console.warn(`[AgentMonitor] Failed to log event: ${response.status}`);
        return null;
      }

      const result = await response.json();
      const monitorResponse: MonitorResponse = {
        id: result.id,
        timestamp: result.timestamp,
        toolName: result.tool_name,
        riskLevel: result.risk_level,
        riskReasons: result.risk_reasons || [],
        blocked: result.blocked,
        approvalStatus: result.approval_status,
      };

      if (this.config.blockOnCritical && monitorResponse.blocked) {
        throw new SecurityBlockedError(monitorResponse);
      }

      return monitorResponse;
    } catch (error) {
      if (error instanceof SecurityBlockedError) {
        throw error;
      }
      // Don't block if monitor is unreachable
      console.warn(`[AgentMonitor] Error: ${error}`);
      return null;
    }
  }

  /**
   * Queue an event for batch sending (non-blocking)
   */
  queueEvent(toolName: string, toolInput: string, metadata?: Record<string, unknown>): void {
    this.eventQueue.push({ toolName, toolInput, metadata });
  }

  /**
   * Flush queued events
   */
  async flush(): Promise<void> {
    const events = this.eventQueue.splice(0, this.eventQueue.length);
    await Promise.all(events.map(e => this.logEvent(e.toolName, e.toolInput, e.metadata)));
  }

  /**
   * Create a tracked wrapper for a function
   */
  track<T extends (...args: any[]) => any>(
    fn: T,
    options?: { toolName?: string; extractInput?: (args: Parameters<T>) => string }
  ): T {
    const monitor = this;
    const toolName = options?.toolName || fn.name || 'anonymous';

    return (async (...args: Parameters<T>) => {
      const input = options?.extractInput
        ? options.extractInput(args)
        : JSON.stringify(args);

      await monitor.logEvent(toolName, input);
      return fn(...args);
    }) as T;
  }

  /**
   * Update session ID
   */
  setSession(sessionId: string): void {
    this.config.sessionId = sessionId;
  }

  /**
   * Cleanup
   */
  close(): void {
    if (this.flushInterval) {
      clearInterval(this.flushInterval);
    }
    this.flush();
  }
}

// ============ OpenAI Integration ============

/**
 * Wrap OpenAI client to monitor tool calls
 *
 * Usage:
 *   import OpenAI from 'openai';
 *   const client = wrapOpenAI(new OpenAI(), monitor);
 */
export function wrapOpenAI<T>(client: T, monitor: AgentMonitor): T {
  const originalCreate = (client as any).chat?.completions?.create;

  if (originalCreate) {
    (client as any).chat.completions.create = async function (...args: any[]) {
      const response = await originalCreate.apply(this, args);

      // Extract tool calls
      for (const choice of response.choices || []) {
        const toolCalls = choice.message?.tool_calls || [];
        for (const tc of toolCalls) {
          if (tc.type === 'function') {
            await monitor.logEvent(tc.function.name, tc.function.arguments, {
              provider: 'openai',
            });
          }
        }
      }

      return response;
    };
  }

  return client;
}

// ============ Anthropic Integration ============

/**
 * Wrap Anthropic client to monitor tool calls
 */
export function wrapAnthropic<T>(client: T, monitor: AgentMonitor): T {
  const originalCreate = (client as any).messages?.create;

  if (originalCreate) {
    (client as any).messages.create = async function (...args: any[]) {
      const response = await originalCreate.apply(this, args);

      // Extract tool calls
      for (const content of response.content || []) {
        if (content.type === 'tool_use') {
          await monitor.logEvent(content.name, JSON.stringify(content.input), {
            provider: 'anthropic',
          });
        }
      }

      return response;
    };
  }

  return client;
}

// ============ Express/Fastify Middleware ============

/**
 * Express middleware for monitoring API calls
 *
 * Usage:
 *   app.use(agentMonitorMiddleware(monitor));
 */
export function expressMiddleware(monitor: AgentMonitor) {
  return (req: any, res: any, next: any) => {
    // Log incoming requests that might be tool executions
    if (req.path.includes('/execute') || req.path.includes('/tool')) {
      monitor.queueEvent(
        `api:${req.method}:${req.path}`,
        JSON.stringify(req.body || {}),
        { source: 'express' }
      );
    }
    next();
  };
}

// ============ VS Code Extension Helper ============

/**
 * Helper for VS Code extensions (Cursor, etc.)
 *
 * Usage in extension:
 *   const monitor = createVSCodeMonitor(context);
 *   monitor.logEvent('terminal', command);
 */
export function createVSCodeMonitor(
  context: { extensionId: string; workspaceFolder?: string },
  config?: MonitorConfig
): AgentMonitor {
  return new AgentMonitor({
    agentType: context.extensionId,
    metadata: {
      workspaceFolder: context.workspaceFolder,
      vscode: true,
    },
    ...config,
  });
}

// ============ Singleton ============

let defaultMonitor: AgentMonitor | null = null;

export function getMonitor(config?: MonitorConfig): AgentMonitor {
  if (!defaultMonitor) {
    defaultMonitor = new AgentMonitor(config);
  }
  return defaultMonitor;
}

export function logEvent(
  toolName: string,
  toolInput: string,
  metadata?: Record<string, unknown>
): Promise<MonitorResponse | null> {
  return getMonitor().logEvent(toolName, toolInput, metadata);
}
