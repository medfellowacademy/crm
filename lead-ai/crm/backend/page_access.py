"""Which pages a user may open, enforced on the server.

Mirrors frontend/src/config/departments.js (test_page_access.py fails if the two drift). The menu and
the screens hide pages a user has no access to; this makes the page's own API refuse them as well.
Only APIs that belong to one page are gated: shared ones (leads, courses, users) stay open and are
limited by the usual role and lead-visibility rules.
"""

from fastapi import Depends, HTTPException

from rbac import current_user

DEPARTMENT_PAGES = {
    "sales": ["/leads", "/pipeline", "/followups", "/funnel", "/people", "/lead-recovery"],
    "marketing": ["/meta-leads", "/website-leads", "/analytics"],
    "finance": ["/payments", "/payroll", "/analytics"],
    "operations": ["/clinical-training", "/hospitals", "/courses", "/attendance", "/calls", "/activity"],
    "administration": ["/users", "/audit-logs"],
}
GENERAL_PAGES = ["/dashboard", "/departments", "/ai-chat", "/reports", "/vacancy", "/targets", "/brochures", "/settings"]
COUNSELOR_PAGES = ["/attendance", "/calls", "/followups", "/leads", "/pipeline", "/payments", "/lead-update-activity"]
ADMIN_ONLY_PAGES = ["/payroll", "/users", "/audit-logs"]
# Team-wide pages: their data is for team leaders and above, so a counselor's department never opens them.
COUNSELOR_HIDDEN_PAGES = ["/funnel", "/people", "/lead-recovery", "/activity", "/clinical-training", "/analytics", "/meta-leads"]
DEFAULT_ROLE_DEPARTMENTS = {
    "Super Admin": ["sales", "marketing", "finance", "operations", "administration"],
    "Manager": ["sales", "marketing", "finance", "operations"],
    "Team Leader": ["sales", "marketing", "finance", "operations"],
    "Finance": ["finance"],
    "Marketing": ["marketing"],
    "Counselor": [],
}
# Reports that used to be their own page and are now tabs; saved grants may still name them.
OLD_PAGES = {
    "/lead-analysis": "/funnel", "/conversion-time": "/funnel", "/cohort-analysis": "/funnel",
    "/team-performance": "/people", "/employee-performance": "/people",
    "/user-activity": "/activity",
}


def user_departments(user: dict) -> list:
    role = (user.get("role") or "").strip()
    if role == "Super Admin":
        return list(DEPARTMENT_PAGES)
    explicit = [d for d in (user.get("departments") or []) if d in DEPARTMENT_PAGES]
    return explicit or DEFAULT_ROLE_DEPARTMENTS.get(role, [])


def accessible_pages(user: dict) -> set:
    role = (user.get("role") or "").strip()
    pages = set(GENERAL_PAGES)
    if role == "Counselor":
        pages.update(COUNSELOR_PAGES)
    grants = set() if role == "Super Admin" else {OLD_PAGES.get(p, p) for p in (user.get("page_grants") or [])}
    for dept in user_departments(user):
        for page in DEPARTMENT_PAGES[dept]:
            if page in ADMIN_ONLY_PAGES and role != "Super Admin":
                continue
            if role == "Counselor" and page in COUNSELOR_HIDDEN_PAGES:
                continue
            if grants and page not in grants:
                continue
            pages.add(page)
    return pages


def require_page(*pages: str):
    """Dependency: the caller must be able to open at least one of `pages`."""
    async def _dep(user: dict = Depends(current_user)) -> dict:
        if not accessible_pages(user).intersection(pages):
            raise HTTPException(status_code=403, detail="You don't have access to this page. Ask an admin to turn it on in Team.")
        return user
    return _dep
