"""Who may do what in a corporate account (blueprint §6, §8.3).

* corporate.book_self  - book own trips (corporate_traveller)
* bookings.create      - book for any employee (travel manager, owner)
* corporate.approve    - decide any approval in the company (approver, travel manager, owner)
* corporate.policies_manage - cost centres, departments, policies, approval rules, employees
A line manager or department approver named on a request may decide it without corporate.approve.
"""

from app.core.db import UnitOfWork
from app.core.errors import Forbidden
from app.modules.agency.access import Agent, holds_anywhere_in_partner, load_agent


async def require_corporate(uow: UnitOfWork, permission: str | None = None) -> Agent:
    agent = await load_agent(uow)
    if agent.partner_type != "corporate":
        raise Forbidden("This is only available to corporate accounts", extra={"code": "not_corporate"})
    if permission is not None and not await holds_anywhere_in_partner(uow, agent, permission):
        raise Forbidden(f"Missing permission '{permission}'")
    return agent


async def can(uow: UnitOfWork, agent: Agent, permission: str) -> bool:
    return await uow.has_permission(permission, "partner", agent.partner_id)


async def require_manage(uow: UnitOfWork) -> Agent:
    agent = await require_corporate(uow)
    if not await can(uow, agent, "corporate.policies_manage"):
        raise Forbidden("Missing permission 'corporate.policies_manage'")
    return agent
