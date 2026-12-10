"""Which partner roles fit which partner type (blueprint §6.2), and who may hand them out."""

from app.core.errors import Unprocessable

PARTNER_ROLES: dict[str, frozenset[str]] = {
    "agency": frozenset({"partner_owner", "partner_admin", "branch_manager", "team_manager", "travel_agent",
                         "partner_finance_user"}),
    "corporate": frozenset({"partner_owner", "partner_admin", "corporate_travel_manager", "corporate_approver",
                            "corporate_traveller", "partner_finance_user"}),
    "wholesaler": frozenset({"partner_owner", "partner_admin", "reseller_admin", "reseller_agent", "branch_manager",
                             "team_manager", "partner_finance_user"}),
}

ACTOR_TYPE = {"agency": "partner_user", "corporate": "corporate_user", "wholesaler": "partner_user"}


def check_role_fits(partner_type: str, role_code: str) -> None:
    if role_code not in PARTNER_ROLES.get(partner_type, frozenset()):
        raise Unprocessable(f"Role '{role_code}' is not available to {partner_type} partners",
                            extra={"allowed_roles": sorted(PARTNER_ROLES.get(partner_type, ()))})
