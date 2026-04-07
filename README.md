# Planner

A personal productivity MCP server for managing tasks, goals, work sessions, contacts, and daily/weekly plans. Designed to run locally alongside an AI assistant (like Claude) that calls its tools via the [Model Context Protocol](https://modelcontextprotocol.io/).

All data stays on your machine in a local SQLite database. No accounts, no cloud sync, no telemetry.

## What it does

- **Tasks** with priority, due dates, tags, dependencies, and blocked/waiting-on tracking
- **Goals** with progress computed from linked tasks
- **Work sessions** with timestamped notes tied to specific tasks
- **Contacts** linked to tasks and goals with roles (stakeholder, action-needed)
- **Tickets** for structured end-to-end issue tracking with an 8-step workflow and append-only audit log
- **Daily and weekly plans** built from your task list
- **Smart suggestions** (`whats_next`) that score tasks by urgency, priority, continuity, dependency unlocks, and people waiting -- with optional LLM re-ranking
- **Proactive nudges** for stale tasks, forgotten work, idle goals, overdue items, and end-of-day reviews
- **Meeting prep** briefings per contact
- **Weekly reports** and **time allocation snapshots** for status updates

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) (for running and dependency management)
- An MCP-compatible client (Claude Desktop, Claude Code, Cursor, etc.)

## Installation

Clone the repo and let `uv` handle dependencies:

```bash
git clone https://github.com/ePaint/planner.git
cd planner
uv sync
```

That's it. No `pip install`, no virtual environment setup. `uv` takes care of everything.

## Configuration

### Add to your MCP client

The server runs as a stdio-based MCP server. Add it to your client's MCP configuration:

**Claude Desktop** (`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS):

```json
{
  "mcpServers": {
    "planner": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/planner", "planner"]
    }
  }
}
```

**Claude Code** -- per-project (`.mcp.json` in your project root):

```json
{
  "mcpServers": {
    "planner": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/planner", "planner"]
    }
  }
}
```

**Claude Code** -- global, available to all agents (`~/.claude/settings.json`):

```json
{
  "mcpServers": {
    "planner": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/planner", "planner"]
    }
  }
}
```

Replace `/path/to/planner` with the absolute path to where you cloned this repo.

### Data storage

On first run, the server creates:

- `~/.planner/planner.db` -- SQLite database (WAL mode, foreign keys enabled)
- `~/.planner/` directory if it doesn't exist

The database schema is created automatically. No migrations to run.

### Optional: LLM re-ranking

The `whats_next` tool can optionally use Claude to re-rank task suggestions beyond the heuristic scoring. To enable this:

1. Create `~/.planner/config.json`:

```json
{
  "anthropic_api_key": "sk-ant-..."
}
```

2. That's it. The server will use Claude Haiku for a lightweight re-ranking pass. If the key is missing or the API call fails, it falls back to heuristic ordering silently.

This is entirely optional. The heuristic scoring works well on its own.

## Tools

The server exposes 33 tools across 7 modules:

### Tasks (7 tools)

| Tool | Description |
|------|-------------|
| `create_task` | Create a task with title, priority, due date, tags, dependencies |
| `update_task` | Update any task field (status, priority, tags, blockers, waiting_on) |
| `get_task` | Get full task details including tags and dependencies |
| `list_tasks` | List tasks with filters (status, priority, goal, tag, due date) |
| `complete_task` | Mark a task as done with timestamp |
| `delete_task` | Permanently remove a task |
| `merge_tasks` | Merge multiple tasks into one, inheriting the best of each |

### Tickets (8 tools)

Tickets track structured, multi-step work with an audit log. Steps: Gather Context, Codebase Analysis, Create Plan, Implement, Verify, Update Documentation, Commit, Jira Update.

| Tool | Description |
|------|-------------|
| `create_ticket` | Create a work ticket with optional Jira key and project path |
| `get_ticket` | Get full ticket state, tags, contacts, and audit log |
| `update_ticket` | Update ticket fields (completed items, remaining items, decisions, files) |
| `list_tickets` | List tickets with filters |
| `advance_ticket` | Move to the next workflow step (snapshots state for revert) |
| `revert_ticket` | Roll back to a previous step using audit log snapshots |
| `pause_ticket` | Pause a ticket and snapshot its state |
| `complete_ticket` | Mark a ticket done with optional commit hash |

### Goals (3 tools)

| Tool | Description |
|------|-------------|
| `create_goal` | Create a goal with optional target date and Jira key |
| `list_goals` | List goals with computed progress (task count, % done) |
| `update_goal` | Update goal fields or mark completed/abandoned |

### Contacts (5 tools)

| Tool | Description |
|------|-------------|
| `create_contact` | Create a contact with name, email, role |
| `list_contacts` | List contacts with optional name filter |
| `update_contact` | Update contact fields |
| `link_contact` | Link a contact to a task or goal with a role |
| `unlink_contact` | Remove a contact link |
| `delete_contact` | Permanently remove a contact |

### Sessions (3 tools)

| Tool | Description |
|------|-------------|
| `start_session` | Begin a work session (auto-closes stale ones) |
| `add_session_note` | Log what happened, optionally linked to a task |
| `end_session` | Close the session with a summary |

### Plans (2 tools)

| Tool | Description |
|------|-------------|
| `create_plan` | Create a daily or weekly plan from task IDs |
| `get_plan` | Retrieve a plan for a given date |

### Intelligence (5 tools)

| Tool | Description |
|------|-------------|
| `whats_next` | Smart task suggestions scored by urgency, priority, continuity, and more |
| `get_context` | Session pickup overview (last session, open work, overdue items, goal progress) |
| `meeting_prep` | Contact-aware briefing for meetings |
| `time_allocation_snapshot` | Per-goal activity metrics for a week (for Jira time tracking) |
| `weekly_report` | Status report with bullets grouped by goal |

## Architecture

```
src/planner/
  server.py       -- MCP server entry point, all tool definitions
  db.py           -- SQLite singleton, schema, migrations
  models/         -- Pydantic models (Task, Goal, Session, Contact, Ticket, etc.)
  tools/          -- Tool implementations (one file per module)
```

- **Database**: SQLite with WAL mode for concurrent reads. Schema uses `CREATE TABLE IF NOT EXISTS` for safe initialization, with `ALTER TABLE` migrations that silently skip if columns already exist.
- **Startup healing**: On every connection, tasks that were blocked by dependencies where all blockers are now done get automatically unblocked.
- **Scoring engine**: `whats_next` scores tasks on a 0-120 scale across five dimensions (priority, due date urgency, people waiting, session continuity, dependency unlocks) then mixes in nudges scored 30-85. Optional LLM re-ranking as a final pass.
- **Audit log**: Tickets maintain an append-only log with state snapshots at each step transition, enabling revert to any previous step.

## Development

```bash
# Run the server directly
uv run planner

# Run with MCP inspector for debugging
npx @modelcontextprotocol/inspector uv run planner
```

## License

[MIT](LICENSE)