"""Who can do what: roles, permissions per area, and which records each role sees."""

ROLES = {
    "super_admin": "Super Administrator",
    "director": "Owner / Director",
    "branch_manager": "Branch / Operations Manager",
    "sales_agent": "Sales / Brokerage Agent",
    "property_manager": "Property Manager",
    "accountant": "Finance / Accountant",
    "marketing": "Marketing Staff",
    "shortstay_ops": "Short-Stay Operations",
    "auditor": "Read-Only Auditor",
    "owner": "Owner / Lessor (portal)",
    "investor": "Investor (portal)",
    "tenant": "Tenant (portal)",
    "buyer": "Buyer / Client (portal)",
}
# Customer sign-ins. Each sees only their own records in their own portal: owner/lessor (/owner), investor (/investor),
# tenant (/tenant) and buyer (/buyer). Tenant and buyer accounts are tied to a customer record (customer_id).
PORTAL_ROLES = ["owner", "investor", "tenant", "buyer"]
STAFF_ROLES = [r for r in ROLES if r not in PORTAL_ROLES]
MODULES = ["dashboard", "ceo", "leads", "customers", "properties", "owners", "deals", "finance", "leases",
           "maintenance", "shortstay", "documents", "agreements", "investors", "tasks", "reports", "cms", "users",
           "settings", "audit", "vault", "ai"]
# r=read w=write a=approve e=export p=publish
PERMS = {
    "super_admin": {m: "rwaep" for m in MODULES},
    "director": {**{m: "rwae" for m in MODULES}, "users": "r", "settings": "r", "properties": "rwaep", "cms": "rwp",
                 "vault": "rwa"},
    "branch_manager": {"dashboard": "r", "ceo": "re", "leads": "rwe", "customers": "rwae", "properties": "rwaep",
                       "owners": "rw", "deals": "rwe", "finance": "r", "leases": "rw", "maintenance": "rw",
                       "shortstay": "rw", "documents": "rw", "agreements": "rw", "tasks": "rw", "reports": "re",
                       "cms": "rwp", "users": "r", "vault": "rw"},
    "sales_agent": {"dashboard": "r", "leads": "rw", "customers": "rw", "properties": "rw", "owners": "rw",
                    "deals": "rw", "tasks": "rw", "documents": "rw", "agreements": "rw", "vault": "r"},
    "property_manager": {"dashboard": "r", "properties": "r", "owners": "r", "customers": "r", "leases": "rw",
                         "maintenance": "rw", "documents": "rw", "agreements": "rw", "tasks": "rw", "vault": "r"},
    "accountant": {"dashboard": "r", "ceo": "re", "finance": "rwe", "deals": "r", "leases": "r", "shortstay": "r",
                   "owners": "r", "customers": "r", "investors": "rwe", "agreements": "r", "reports": "re",
                   "tasks": "rw", "maintenance": "r", "vault": "rw"},
    "marketing": {"dashboard": "r", "properties": "rp", "cms": "rwp", "leads": "r", "tasks": "rw", "vault": "rw"},
    "shortstay_ops": {"dashboard": "r", "shortstay": "rw", "maintenance": "rw", "properties": "r", "tasks": "rw",
                      "documents": "r", "vault": "rw"},
    "auditor": {"dashboard": "r", "ceo": "re", "leads": "r", "customers": "r", "properties": "r", "owners": "r",
                "deals": "r", "finance": "r", "leases": "r", "maintenance": "r", "shortstay": "r", "investors": "r",
                "agreements": "r", "reports": "re", "audit": "r", "ai": "r"},
    # Customers use their own portals (/api/portal/*, /api/investor/*, /api/tenant/*, /api/buyer/*, /api/my/*),
    # scoped to their own records. The auditor never sees the password vault.
    "owner": {},
    "investor": {},
    "tenant": {},
    "buyer": {},
}
# Record scope: these roles only see records where field == their user id
OWN_SCOPE = {
    "sales_agent": {"leads": "assigned_to", "deals": "assigned_to", "properties": "assigned_agent", "customers": "rm_id"},
    "property_manager": {"properties": "assigned_manager", "leases": "manager_id"},
}
# Modules whose records carry a branch_id. People with branches set on their account see only those branches;
# super admins and directors see every branch. The branch picker in the staff app narrows any view to one branch.
BRANCH_SCOPED = ("leads", "customers", "properties", "deals", "leases", "shortstay", "maintenance", "finance",
                 "agreements", "ceo")
ALL_BRANCH_ROLES = ("super_admin", "director")
