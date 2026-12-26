"""Service requests: types, who sees them, the steps they go through and the reply targets."""

# key: (label, group). Groups decide which customers see the category and whether the owner sees the ticket.
TICKET_TYPES = {
    "plumbing": ("Plumbing or water leak", "repair"),
    "electrical": ("Electrical or power", "repair"),
    "appliance": ("Appliance (AC, geyser, fan, motor)", "repair"),
    "carpentry": ("Doors, windows, locks, carpentry", "repair"),
    "painting": ("Painting, cracks or seepage", "repair"),
    "water_supply": ("Water supply, tank or motor", "repair"),
    "pest_control": ("Pest control", "repair"),
    "cleaning": ("Cleaning", "cleaning"),
    "deep_cleaning": ("Deep cleaning", "cleaning"),
    "tank_cleaning": ("Water tank or sump cleaning", "cleaning"),
    "garden": ("Garden or common area", "cleaning"),
    "security": ("Keys, access or security", "service"),
    "internet": ("Internet, DTH or cable", "service"),
    "parking": ("Parking", "service"),
    "complaint": ("Complaint (neighbours, noise, society)", "service"),
    "documents": ("Documents (receipt, agreement copy, address letter)", "account"),
    "billing": ("Rent or bill query", "account"),
    "renewal": ("Lease renewal", "account"),
    "move_out": ("Move-out notice", "account"),
    "payout": ("Statement or payout query", "account"),
    "listing": ("Listing, tenant search or rent revision", "owner"),
    "property_tax": ("Property tax, EB or water name transfer", "owner"),
    "home_loan": ("Home-loan help", "buying"),
    "registration": ("Registration and legal help", "buying"),
    "site_visit": ("Site visit", "buying"),
    "other": ("Something else", "service"),
}
ROLE_CATS = {
    "tenant": [k for k, (_, g) in TICKET_TYPES.items() if g in ("repair", "cleaning", "service")] + ["documents", "billing", "renewal", "move_out"],
    "owner": [k for k, (_, g) in TICKET_TYPES.items() if g in ("repair", "cleaning", "service", "owner")] + ["documents", "billing", "payout"],
    "buyer": ["site_visit", "home_loan", "registration", "documents", "billing", "complaint", "other"],
    "investor": ["payout", "documents", "other"],
}
STATUSES = ["open", "acknowledged", "in_progress", "on_hold", "resolved", "closed", "cancelled"]
FLOW = {"open": ["acknowledged", "in_progress", "on_hold", "resolved", "cancelled"],
        "acknowledged": ["in_progress", "on_hold", "resolved", "cancelled"],
        "in_progress": ["on_hold", "resolved", "cancelled"],
        "on_hold": ["in_progress", "resolved", "cancelled"],
        "resolved": ["closed", "in_progress"], "closed": ["in_progress"], "cancelled": []}
# hours to first reply, hours to resolve
SLA = {"urgent": (4, 24), "high": (24, 72), "medium": (48, 168), "low": (72, 336)}
PORTAL_HOME = {"tenant": "/tenant/requests", "owner": "/owner/requests", "buyer": "/buyer/requests", "investor": "/investor/requests"}
ACTIVE = ["open", "acknowledged", "in_progress", "on_hold"]
# The same words as on the screens, for the conversation and for messages.
STATUS_WORDS = {"open": "received", "acknowledged": "seen by our team", "in_progress": "being worked on", "on_hold": "on hold", "resolved": "done",
                "closed": "closed", "cancelled": "cancelled"}
SOON = {"low": "it can wait", "medium": "normal", "high": "soon", "urgent": "urgent"}
KEEP_RESOLVED_DAYS = 7  # a resolved request closes by itself after this, unless the customer reopens it


def cat_label(k):
    return TICKET_TYPES.get(k, (k.replace("_", " ").title(), "service"))[0]
