"""The one permission matrix. The API enforces it, row level security (schema.sql) backs
it up, and the frontend only reads it to decide what to show."""

from __future__ import annotations

ROLES = ("owner", "admin", "it_manager", "engineer", "employee", "auditor")
_ALL = set(ROLES)
_STAFF = {"owner", "admin", "it_manager", "engineer"}
_MANAGERS = {"owner", "admin", "it_manager"}
_ADMINS = {"owner", "admin"}

MATRIX: dict[str, set[str]] = {
    "company.manage": _ADMINS,
    "policies.manage": {"owner"},
    "members.read": _ALL,
    "members.manage": _ADMINS,
    "tickets.read_all": _STAFF | {"auditor"},
    "tickets.create": _ALL - {"auditor"},
    "tickets.assign": _MANAGERS,
    "tickets.update": _STAFF,
    "tickets.reopen": _ALL - {"auditor"},
    "comments.add": _ALL - {"auditor"},
    "comments.internal": _STAFF,
    "ai.execute": _STAFF,
    "approvals.read": _STAFF | {"auditor"},
    "approvals.decide": _MANAGERS,
    "ledger.read": _MANAGERS | {"auditor"},
    "analytics.read": _MANAGERS | {"auditor"},
    "assets.manage": _MANAGERS,
    "aegis.read": _MANAGERS | {"auditor"},
    "aegis.manage": _ADMINS,
}

# which mutating tools the agent may use on behalf of each permission holder
TOOL_PERMISSION = {
    "create_ticket": "tickets.create",
    "update_ticket_status": "tickets.update",
    "assign_ticket": "tickets.assign",
    "add_comment": "comments.add",
    "book_oncall_slot": "approvals.decide",
}


def can(role: str, permission: str) -> bool:
    return role in MATRIX[permission]


def permissions(role: str) -> list[str]:
    return sorted(p for p, roles in MATRIX.items() if role in roles)
