"""
Agent Monitor - FastAPI Backend
Monitors AI agent actions for security and analytics
"""

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime, timedelta
import sqlite3
import json
import re
import time
from pathlib import Path

app = FastAPI(title="Agent Monitor", version="0.1.0")

# CORS for frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Database setup
DB_PATH = Path(__file__).parent / "events.db"

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            session_id TEXT,
            tool_name TEXT NOT NULL,
            tool_input TEXT,
            risk_level TEXT DEFAULT 'low',
            risk_reasons TEXT,
            blocked INTEGER DEFAULT 0,
            agent_type TEXT DEFAULT 'claude-code',
            working_dir TEXT,
            repo_name TEXT,
            branch TEXT,
            user TEXT,
            approval_status TEXT DEFAULT 'auto_approved',
            approved_at TEXT,
            approved_by TEXT,
            org_id TEXT,
            team_id TEXT,
            metadata TEXT
        )
    """)
    # Add columns if they don't exist (for existing databases)
    try:
        conn.execute("ALTER TABLE events ADD COLUMN org_id TEXT")
    except:
        pass
    try:
        conn.execute("ALTER TABLE events ADD COLUMN team_id TEXT")
    except:
        pass
    try:
        conn.execute("ALTER TABLE events ADD COLUMN metadata TEXT")
    except:
        pass
    conn.execute("""
        CREATE TABLE IF NOT EXISTS alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            event_id INTEGER,
            alert_type TEXT,
            message TEXT,
            acknowledged INTEGER DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS approval_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            rule_type TEXT NOT NULL,
            session_id TEXT,
            repo_name TEXT,
            expires_at TEXT,
            created_at TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()

init_db()

# ============ Security Rules Engine ============

DANGEROUS_PATTERNS = {
    "Bash": {
        "critical": [
            (r"rm\s+-rf\s+/", "Recursive delete from root path"),
            (r"rm\s+-rf\s+~", "Recursive delete from home directory"),
            (r"rm\s+-rf\s+\*", "Recursive delete with wildcard"),
            (r"rm\s+-rf\s+\.", "Recursive delete current directory"),
            (r">\s*/dev/sd", "Writing directly to disk device"),
            (r"mkfs\.", "Formatting filesystem"),
            (r"dd\s+if=.*of=/dev", "Direct disk write with dd"),
            (r"chmod\s+-R\s+777", "Recursive world-writable permissions"),
            (r"curl[^|]*\|[^|]*sh", "Piping curl to shell (remote code execution)"),
            (r"wget[^|]*\|[^|]*sh", "Piping wget to shell (remote code execution)"),
            (r":()\{.*\|.*&.*\};:", "Fork bomb detected"),
        ],
        "high": [
            (r"sudo\s+", "Privilege escalation with sudo"),
            (r"su\s+-", "Switching to root user"),
            (r"chmod\s+777", "World-writable permissions"),
            (r"ssh\s+-i", "SSH with private key"),
            (r"scp\s+", "Secure copy (potential data exfiltration)"),
            (r"nc\s+-l", "Netcat listener (potential backdoor)"),
            (r"nmap\s+", "Network scanning"),
            (r"curl\s+.*(-X\s+POST|-d\s+)", "HTTP POST request (data exfiltration risk)"),
        ],
        "medium": [
            (r"cat\s+.*\.env", "Reading environment file"),
            (r"cat\s+.*/\.ssh/", "Reading SSH directory"),
            (r"cat\s+.*/\.aws/", "Reading AWS credentials"),
            (r"cat\s+.*/\.kube/", "Reading Kubernetes config"),
            (r"export\s+\w*KEY\w*=", "Exporting key/secret to environment"),
            (r"export\s+\w*SECRET\w*=", "Exporting secret to environment"),
            (r"export\s+\w*PASSWORD\w*=", "Exporting password to environment"),
            (r"git\s+push\s+.*--force", "Force pushing to git"),
            (r"npm\s+publish", "Publishing npm package"),
            (r"pip\s+install\s+(?!-r)(?!-e).*", "Installing pip package"),
        ],
    },
    "Read": {
        "high": [
            (r"\.env$", "Reading .env file"),
            (r"/\.ssh/", "Reading SSH directory"),
            (r"/\.aws/", "Reading AWS credentials"),
            (r"/\.kube/config", "Reading Kubernetes config"),
            (r"id_rsa", "Reading private SSH key"),
            (r"\.pem$", "Reading PEM certificate/key"),
        ],
        "medium": [
            (r"password", "File path contains 'password'"),
            (r"secret", "File path contains 'secret'"),
            (r"credential", "File path contains 'credential'"),
        ],
    },
    "Write": {
        "high": [
            (r"\.env$", "Writing to .env file"),
            (r"/\.ssh/", "Writing to SSH directory"),
            (r"\.bashrc$", "Modifying bash config"),
            (r"\.zshrc$", "Modifying zsh config"),
            (r"/etc/", "Writing to system config"),
        ],
        "medium": [
            (r"\.sh$", "Creating shell script"),
        ],
    },
    "Edit": {
        "high": [
            (r"\.env$", "Editing .env file"),
            (r"/\.ssh/", "Editing SSH directory"),
            (r"\.bashrc$", "Modifying bash config"),
            (r"\.zshrc$", "Modifying zsh config"),
        ],
    },
}


def analyze_risk(tool_name: str, tool_input: str) -> tuple[str, list[str]]:
    """Analyze the risk level of a tool call."""
    reasons = []
    risk_level = "low"

    patterns = DANGEROUS_PATTERNS.get(tool_name, {})

    for pattern, reason in patterns.get("critical", []):
        if re.search(pattern, tool_input, re.IGNORECASE):
            reasons.append(f"🚨 CRITICAL: {reason}")
            risk_level = "critical"

    for pattern, reason in patterns.get("high", []):
        if re.search(pattern, tool_input, re.IGNORECASE):
            reasons.append(f"⚠️ HIGH: {reason}")
            if risk_level not in ["critical"]:
                risk_level = "high"

    for pattern, reason in patterns.get("medium", []):
        if re.search(pattern, tool_input, re.IGNORECASE):
            reasons.append(f"⚡ MEDIUM: {reason}")
            if risk_level not in ["critical", "high"]:
                risk_level = "medium"

    return risk_level, reasons


def check_auto_approve(session_id: str, repo_name: str) -> bool:
    """Check if there's an active auto-approve rule."""
    conn = get_db()
    now = datetime.utcnow().isoformat()

    # Check for valid rules
    rules = conn.execute("""
        SELECT * FROM approval_rules
        WHERE (expires_at IS NULL OR expires_at > ?)
        AND (session_id IS NULL OR session_id = ?)
        AND (repo_name IS NULL OR repo_name = ?)
    """, (now, session_id, repo_name)).fetchall()

    conn.close()
    return len(rules) > 0


# ============ Pydantic Models ============

class AgentEvent(BaseModel):
    session_id: Optional[str] = None
    tool_name: str
    tool_input: str
    agent_type: str = "claude-code"
    working_dir: Optional[str] = None
    repo_name: Optional[str] = None
    branch: Optional[str] = None
    user: Optional[str] = None
    require_approval: bool = False  # If true, wait for approval
    # Organization fields for multi-tenant support
    org_id: Optional[str] = None
    team_id: Optional[str] = None
    metadata: Optional[dict] = None  # Arbitrary metadata


class EventResponse(BaseModel):
    id: int
    timestamp: str
    session_id: Optional[str]
    tool_name: str
    tool_input: str
    risk_level: str
    risk_reasons: List[str]
    blocked: bool
    approval_status: str  # pending, approved, denied, auto_approved
    working_dir: Optional[str] = None
    repo_name: Optional[str] = None
    branch: Optional[str] = None
    user: Optional[str] = None


class ApprovalAction(BaseModel):
    action: str  # approve, deny
    auto_approve: Optional[str] = None  # none, session, 30min, 1hour, 2hours


class AutoApproveRule(BaseModel):
    duration: str  # session, 30min, 1hour, 2hours, forever
    session_id: Optional[str] = None
    repo_name: Optional[str] = None


# ============ API Endpoints ============

@app.post("/api/events", response_model=EventResponse)
async def log_event(event: AgentEvent):
    """Log an agent event and analyze for security risks."""

    risk_level, risk_reasons = analyze_risk(event.tool_name, event.tool_input)

    # Determine approval status
    requires_approval = risk_level in ["high", "critical"] and event.require_approval

    if requires_approval:
        # Check for auto-approve rules
        if check_auto_approve(event.session_id, event.repo_name):
            approval_status = "auto_approved"
            blocked = False
        else:
            approval_status = "pending"
            blocked = True  # Block until approved
    else:
        approval_status = "auto_approved"
        blocked = False

    timestamp = datetime.utcnow().isoformat()

    conn = get_db()
    cursor = conn.execute(
        """
        INSERT INTO events (timestamp, session_id, tool_name, tool_input, risk_level, risk_reasons, blocked, agent_type, working_dir, repo_name, branch, user, approval_status, org_id, team_id, metadata)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (timestamp, event.session_id, event.tool_name, event.tool_input,
         risk_level, json.dumps(risk_reasons), int(blocked), event.agent_type,
         event.working_dir, event.repo_name, event.branch, event.user, approval_status,
         event.org_id, event.team_id, json.dumps(event.metadata) if event.metadata else None)
    )
    event_id = cursor.lastrowid

    # Create alert for high/critical risks
    if risk_level in ["high", "critical"]:
        alert_context = f"[{event.repo_name or event.working_dir or 'unknown'}]" if (event.repo_name or event.working_dir) else ""
        conn.execute(
            """
            INSERT INTO alerts (timestamp, event_id, alert_type, message)
            VALUES (?, ?, ?, ?)
            """,
            (timestamp, event_id, risk_level, f"{alert_context} {event.tool_name}: {', '.join(risk_reasons)}")
        )

    conn.commit()
    conn.close()

    return EventResponse(
        id=event_id,
        timestamp=timestamp,
        session_id=event.session_id,
        tool_name=event.tool_name,
        tool_input=event.tool_input[:500],
        risk_level=risk_level,
        risk_reasons=risk_reasons,
        blocked=blocked,
        approval_status=approval_status,
        working_dir=event.working_dir,
        repo_name=event.repo_name,
        branch=event.branch,
        user=event.user
    )


@app.get("/api/events/{event_id}/status")
async def get_event_status(event_id: int):
    """Get the approval status of an event (for polling)."""
    conn = get_db()
    row = conn.execute("SELECT approval_status, blocked FROM events WHERE id = ?", (event_id,)).fetchone()
    conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="Event not found")

    return {
        "event_id": event_id,
        "approval_status": row["approval_status"],
        "blocked": bool(row["blocked"])
    }


@app.post("/api/events/{event_id}/approve")
async def approve_event(event_id: int, action: ApprovalAction):
    """Approve or deny an event."""
    conn = get_db()

    # Get event details
    event = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
    if not event:
        conn.close()
        raise HTTPException(status_code=404, detail="Event not found")

    if action.action == "approve":
        approval_status = "approved"
        blocked = False
    else:
        approval_status = "denied"
        blocked = True

    # Update event
    conn.execute(
        """
        UPDATE events SET approval_status = ?, blocked = ?, approved_at = ?, approved_by = 'dashboard'
        WHERE id = ?
        """,
        (approval_status, int(blocked), datetime.utcnow().isoformat(), event_id)
    )

    # Create auto-approve rule if requested
    if action.action == "approve" and action.auto_approve and action.auto_approve != "none":
        expires_at = None
        if action.auto_approve == "30min":
            expires_at = (datetime.utcnow() + timedelta(minutes=30)).isoformat()
        elif action.auto_approve == "1hour":
            expires_at = (datetime.utcnow() + timedelta(hours=1)).isoformat()
        elif action.auto_approve == "2hours":
            expires_at = (datetime.utcnow() + timedelta(hours=2)).isoformat()
        # session and forever have no expiry

        conn.execute(
            """
            INSERT INTO approval_rules (rule_type, session_id, repo_name, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (action.auto_approve, event["session_id"], event["repo_name"], expires_at, datetime.utcnow().isoformat())
        )

    conn.commit()
    conn.close()

    return {"status": approval_status, "event_id": event_id}


@app.get("/api/pending")
async def get_pending_approvals():
    """Get all pending approval requests."""
    conn = get_db()
    rows = conn.execute(
        """
        SELECT * FROM events
        WHERE approval_status = 'pending'
        ORDER BY id DESC
        """,
    ).fetchall()
    conn.close()

    return [
        {
            "id": row["id"],
            "timestamp": row["timestamp"],
            "session_id": row["session_id"],
            "tool_name": row["tool_name"],
            "tool_input": row["tool_input"],
            "risk_level": row["risk_level"],
            "risk_reasons": json.loads(row["risk_reasons"]) if row["risk_reasons"] else [],
            "agent_type": row["agent_type"],
            "repo_name": row["repo_name"],
            "working_dir": row["working_dir"],
        }
        for row in rows
    ]


@app.post("/api/approval-rules")
async def create_approval_rule(rule: AutoApproveRule):
    """Create an auto-approve rule."""
    conn = get_db()

    expires_at = None
    if rule.duration == "30min":
        expires_at = (datetime.utcnow() + timedelta(minutes=30)).isoformat()
    elif rule.duration == "1hour":
        expires_at = (datetime.utcnow() + timedelta(hours=1)).isoformat()
    elif rule.duration == "2hours":
        expires_at = (datetime.utcnow() + timedelta(hours=2)).isoformat()

    conn.execute(
        """
        INSERT INTO approval_rules (rule_type, session_id, repo_name, expires_at, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (rule.duration, rule.session_id, rule.repo_name, expires_at, datetime.utcnow().isoformat())
    )
    conn.commit()
    conn.close()

    return {"status": "created", "expires_at": expires_at}


@app.get("/api/approval-rules")
async def get_approval_rules():
    """Get active auto-approve rules."""
    conn = get_db()
    now = datetime.utcnow().isoformat()
    rows = conn.execute(
        """
        SELECT * FROM approval_rules
        WHERE expires_at IS NULL OR expires_at > ?
        ORDER BY created_at DESC
        """,
        (now,)
    ).fetchall()
    conn.close()

    return [dict(row) for row in rows]


@app.delete("/api/approval-rules/{rule_id}")
async def delete_approval_rule(rule_id: int):
    """Delete an auto-approve rule."""
    conn = get_db()
    conn.execute("DELETE FROM approval_rules WHERE id = ?", (rule_id,))
    conn.commit()
    conn.close()
    return {"status": "deleted"}


@app.delete("/api/approval-rules")
async def clear_approval_rules():
    """Clear all auto-approve rules."""
    conn = get_db()
    conn.execute("DELETE FROM approval_rules")
    conn.commit()
    conn.close()
    return {"status": "cleared"}


@app.get("/api/events")
async def get_events(limit: int = 100, risk_level: Optional[str] = None):
    """Get recent events."""
    conn = get_db()

    if risk_level:
        rows = conn.execute(
            "SELECT * FROM events WHERE risk_level = ? ORDER BY id DESC LIMIT ?",
            (risk_level, limit)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM events ORDER BY id DESC LIMIT ?",
            (limit,)
        ).fetchall()

    conn.close()

    return [
        {
            "id": row["id"],
            "timestamp": row["timestamp"],
            "session_id": row["session_id"],
            "tool_name": row["tool_name"],
            "tool_input": row["tool_input"][:200] if row["tool_input"] else "",
            "risk_level": row["risk_level"],
            "risk_reasons": json.loads(row["risk_reasons"]) if row["risk_reasons"] else [],
            "blocked": bool(row["blocked"]),
            "approval_status": row["approval_status"] if "approval_status" in row.keys() else "auto_approved",
            "agent_type": row["agent_type"],
            "working_dir": row["working_dir"] if "working_dir" in row.keys() else None,
            "repo_name": row["repo_name"] if "repo_name" in row.keys() else None,
            "branch": row["branch"] if "branch" in row.keys() else None,
            "user": row["user"] if "user" in row.keys() else None,
        }
        for row in rows
    ]


@app.get("/api/alerts")
async def get_alerts(acknowledged: bool = False):
    """Get security alerts."""
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM alerts WHERE acknowledged = ? ORDER BY id DESC LIMIT 50",
        (int(acknowledged),)
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


@app.post("/api/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(alert_id: int):
    """Acknowledge an alert."""
    conn = get_db()
    conn.execute("UPDATE alerts SET acknowledged = 1 WHERE id = ?", (alert_id,))
    conn.commit()
    conn.close()
    return {"status": "acknowledged"}


@app.get("/api/stats")
async def get_stats():
    """Get analytics stats."""
    conn = get_db()

    total_events = conn.execute("SELECT COUNT(*) as count FROM events").fetchone()["count"]
    risk_breakdown = conn.execute("SELECT risk_level, COUNT(*) as count FROM events GROUP BY risk_level").fetchall()
    tool_breakdown = conn.execute("SELECT tool_name, COUNT(*) as count FROM events GROUP BY tool_name ORDER BY count DESC LIMIT 10").fetchall()
    blocked_count = conn.execute("SELECT COUNT(*) as count FROM events WHERE blocked = 1").fetchone()["count"]
    active_alerts = conn.execute("SELECT COUNT(*) as count FROM alerts WHERE acknowledged = 0").fetchone()["count"]
    pending_count = conn.execute("SELECT COUNT(*) as count FROM events WHERE approval_status = 'pending'").fetchone()["count"]

    conn.close()

    return {
        "total_events": total_events,
        "blocked_count": blocked_count,
        "active_alerts": active_alerts,
        "pending_approvals": pending_count,
        "risk_breakdown": {row["risk_level"]: row["count"] for row in risk_breakdown},
        "tool_breakdown": {row["tool_name"]: row["count"] for row in tool_breakdown},
    }


@app.get("/api/sessions")
async def get_sessions():
    """Get unique sessions."""
    conn = get_db()
    rows = conn.execute("""
        SELECT session_id, COUNT(*) as event_count,
               MAX(timestamp) as last_activity,
               SUM(CASE WHEN risk_level IN ('high', 'critical') THEN 1 ELSE 0 END) as risky_events
        FROM events
        WHERE session_id IS NOT NULL
        GROUP BY session_id
        ORDER BY last_activity DESC
        LIMIT 20
    """).fetchall()
    conn.close()
    return [dict(row) for row in rows]


@app.get("/", response_class=HTMLResponse)
async def root():
    """Serve the dashboard."""
    frontend_path = Path(__file__).parent.parent / "frontend" / "index.html"
    if frontend_path.exists():
        return frontend_path.read_text()
    return "<h1>Agent Monitor</h1><p>Dashboard not found.</p>"


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)
