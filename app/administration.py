"""Local account administration. Never expose session hashes or user content."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, StrictBool

from app.accounts import current_user
from app.services import audit, database

router = APIRouter(prefix="/admin", tags=["Administration"])


class AccountChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role_name: str
    is_active: StrictBool
    previous_role: str
    previous_active: StrictBool
    departments: set[UUID] | None = None
    previous_departments: set[UUID] | None = None


class DepartmentName(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, str_min_length=1, str_max_length=64)
    name: str


@router.post("/departments", status_code=201)
def create_department(data: DepartmentName, user=Depends(current_user)):
    with database.pool.connection() as db, db.transaction():
        database.require_permission(db, user, "users.manage")
        name = " ".join(data.name.split())
        row = db.execute("""INSERT INTO departments(name) VALUES (%s)
                          ON CONFLICT DO NOTHING RETURNING id,name""", (name,)).fetchone()
        if not row:
            raise HTTPException(409, "That department already exists.")
        audit.annotate(resource=row["id"])
        return row


@router.get("/users")
def directory(user=Depends(current_user)):
    with database.pool.connection() as db:
        database.require_permission(db, user, "users.manage")
        roles = db.execute("""SELECT name, ARRAY(SELECT permission FROM role_permissions
                            WHERE role_name=roles.name ORDER BY permission) AS permissions
                            FROM roles ORDER BY name""").fetchall()
        departments = db.execute("SELECT id,name FROM departments ORDER BY name").fetchall()
        accounts = db.execute("""SELECT u.id,u.username,u.role_name,u.is_active,u.created_at,
            ARRAY(SELECT department_id FROM department_members WHERE user_id=u.id ORDER BY department_id) AS departments,
            (SELECT count(*) FROM sessions WHERE user_id=u.id AND expires_at>now()) AS session_count
            FROM users u ORDER BY u.username""").fetchall()
    return {"self_id": user, "accounts": accounts, "roles": roles, "departments": departments}


def check_target(db, actor, target):
    # Serialize admin edits before rechecking the actor's current permissions.
    # Two admins cannot simultaneously disable or demote each other.
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended('account-management',0))")
    database.require_permission(db, actor, "users.manage")
    if actor == target:
        raise HTTPException(403, "You cannot change your own access here.")
    row = db.execute("SELECT role_name,is_active FROM users WHERE id=%s FOR UPDATE", (target,)).fetchone()
    if not row:
        raise HTTPException(404, "Account not found.")
    return row


@router.put("/users/{target}")
def update_account(target: UUID, change: AccountChange, user=Depends(current_user)):
    with database.pool.connection() as db, db.transaction():
        previous = check_target(db, user, target)
        if (previous["role_name"], previous["is_active"]) != (change.previous_role, change.previous_active):
            raise HTTPException(409, "Another administrator changed this account. Refresh before editing.")
        if not db.execute("SELECT 1 FROM roles WHERE name=%s", (change.role_name,)).fetchone():
            raise HTTPException(422, "Unknown role.")
        audit.annotate(old_role=previous["role_name"], new_role=change.role_name,
                       active=change.is_active, previously_active=previous["is_active"])
        membership_changed = False
        if change.departments is not None:
            current = {r["department_id"] for r in db.execute(
                "SELECT department_id FROM department_members WHERE user_id=%s", (target,))}
            if current != change.previous_departments:
                raise HTTPException(409, "Membership changed. Refresh before editing.")
            membership_changed = current != change.departments
            if membership_changed:
                ids = list(change.departments)
                count = db.execute("SELECT count(*) AS n FROM departments WHERE id=ANY(%s::uuid[])",
                                   (ids,)).fetchone()["n"]
                if count != len(ids):
                    raise HTTPException(422, "Unknown department.")
                audit.annotate(added_departments=sorted(map(str, change.departments-current)),
                               removed_departments=sorted(map(str, current-change.departments)))
                db.execute("DELETE FROM department_members WHERE user_id=%s", (target,))
                db.execute("""INSERT INTO department_members(user_id,department_id)
                              SELECT %s,unnest(%s::uuid[])""", (target, ids))
        if not membership_changed and (change.role_name, change.is_active) == (change.previous_role, change.previous_active):
            return {"updated": False, "revoked": 0}
        db.execute("UPDATE users SET role_name=%s,is_active=%s WHERE id=%s",
                   (change.role_name, change.is_active, target))
        # A previously issued session must not inherit elevated privileges.
        revoked = db.execute("DELETE FROM sessions WHERE user_id=%s", (target,)).rowcount
    return {"updated": True, "revoked": revoked}


@router.get("/users/{target}/sessions")
def active_sessions(target: UUID, user=Depends(current_user)):
    with database.pool.connection() as db:
        database.require_permission(db, user, "users.manage")
        return db.execute("""SELECT session_id,expires_at FROM sessions
                            WHERE user_id=%s AND expires_at>now() ORDER BY expires_at""", (target,)).fetchall()


@router.delete("/users/{target}/sessions")
def revoke_sessions(target: UUID, session_id: UUID | None = None, user=Depends(current_user)):
    with database.pool.connection() as db, db.transaction():
        check_target(db, user, target)
        count = db.execute("""DELETE FROM sessions WHERE user_id=%s
                           AND (%s::uuid IS NULL OR session_id=%s)""", (target, session_id, session_id)).rowcount
    audit.annotate(revoked=count)
    return {"revoked": count}
