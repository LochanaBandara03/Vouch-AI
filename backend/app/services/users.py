"""User administration queries. Every query is scoped by org_id."""
from uuid import UUID

from psycopg_pool import ConnectionPool

USER_COLUMNS = "id, email, role, status, requested_role, created_at"


def list_users(pool: ConnectionPool, org_id: UUID) -> list[dict]:
    with pool.connection() as conn:
        return conn.execute(
            f"select {USER_COLUMNS} from profiles where org_id = %s order by created_at",
            (org_id,)).fetchall()


def set_role(pool: ConnectionPool, org_id: UUID, user_id: UUID, role: str) -> dict | None:
    with pool.connection() as conn:
        return conn.execute(
            f"update profiles set role = %s where id = %s and org_id = %s returning {USER_COLUMNS}",
            (role, user_id, org_id)).fetchone()


def approve_user(pool: ConnectionPool, org_id: UUID, user_id: UUID) -> dict | None:
    """Activate an account. Returns None if the user is not in the organisation.

    Sign-up already stored the requested role in `role`, so approving keeps whatever
    role the profile has now. That respects an admin who changed the role while the
    account was pending. A legacy row with no role request keeps its role too.
    Approving an active user changes nothing, so the call is idempotent.
    """
    with pool.connection() as conn:
        return conn.execute(
            f"update profiles set status = 'active' where id = %s and org_id = %s returning {USER_COLUMNS}",
            (user_id, org_id)).fetchone()
