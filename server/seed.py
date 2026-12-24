"""Demo data for two fictional companies.  python -m server.seed"""

from __future__ import annotations

from sqlalchemy import text

from server.db import database_url, engine


def _id(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


DEMO_USER = {"id": _id(1), "email": "alex@example.com", "name": "Alex Morgan"}
PEOPLE = [DEMO_USER, {"id": _id(2), "email": "maya@example.com", "name": "Maya Chen"}, {"id": _id(3), "email": "sam@example.com", "name": "Sam Roy"},
          {"id": _id(4), "email": "isha@example.com", "name": "Isha Rao"}]
COMPANIES = [
    (_id(101), "Acme Technologies", "acme", ["owner", "engineer", "it_manager", "employee"], [
        ("VPN connection failed", "Unable to connect since the last update.", "high", "in_progress"),
        ("Design tools access", "Please review the access request.", "medium", "open"),
        ("Office network outage", "The connection drops every few minutes.", "critical", "in_progress"),
        ("Printer on floor 4", "The printer is jamming again.", "medium", "resolved"),
        ("Laptop enrollment", "Please confirm enrollment.", "medium", "resolved")]),
    (_id(102), "Northstar Labs", "northstar", ["engineer", "owner", "it_manager", "employee"], [
        ("Email sync issue", "Mail stops syncing on mobile.", "medium", "open"),
        ("Repository access", "Need read access to the data repository.", "high", "in_progress")]),
]


def seed() -> None:
    with engine(database_url()).begin() as c:
        def run(sql: str, **p: object) -> None:
            c.execute(text(sql), p)

        for u in PEOPLE:
            run("insert into profiles (id, email, full_name) values (:id, :email, :name) on conflict (id) do nothing", **u)
        for cid, name, slug, roles, tickets in COMPANIES:
            run("delete from companies where id = :c", c=cid)
            run("insert into companies (id, name, slug) values (:c, :n, :s)", c=cid, n=name, s=slug)
            run("insert into company_settings (company_id) values (:c)", c=cid)
            for p, h in (("critical", 4), ("high", 8), ("medium", 24), ("low", 72)):
                run("insert into sla_policies (company_id, priority, hours) values (:c, :p, :h)", c=cid, p=p, h=h)
            for d in ("IT support", "Network", "Hardware", "Access"):
                run("insert into departments (company_id, name) values (:c, :d)", c=cid, d=d)
            for name, kind, owner, days in (("Staff portal", "product", "Maya Chen", 200), ("Admin console", "console", "", 200),
                                            ("Office firewall", "network", "Sam Roy", 12), ("File server", "server", "Maya Chen", None)):
                run("""insert into assets (company_id, name, kind, owner, expires_on, reviewed_on)
                       values (:c, :n, :k, :o, current_date + cast(:d as int), current_date)""", c=cid, n=name, k=kind, o=owner, d=days)
            members = []
            for n, (u, role) in enumerate(zip(PEOPLE, roles, strict=True), 1):
                mid = _id(int(cid[-3:]) * 1000 + n)
                members.append(mid)
                run("insert into company_members (id, company_id, user_id, role, engineer_no) values (:i, :c, :u, :r, :e)",
                    i=mid, c=cid, u=u["id"], r=role, e=None if role in ("employee", "auditor") else n)
            for n, (title, body, priority, status) in enumerate(tickets, 1):
                run("""insert into tickets (company_id, number, title, description, priority, status, requester, requester_id, assignee_id, sla_due_at)
                       values (:c, :n, :t, :b, :p, :s, :r, :ri, :a, now() + interval '1 day')""",
                    c=cid, n=n, t=title, b=body, p=priority, s=status, r=PEOPLE[3]["name"], ri=PEOPLE[3]["id"],
                    a=members[1] if status != "open" else None)


if __name__ == "__main__":
    seed()
    print("seeded two demo companies")
