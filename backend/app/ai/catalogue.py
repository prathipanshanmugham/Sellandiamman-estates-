"""What an AI agent can work with: ready-made jobs, record types and their actions."""
import re

# Ready-made jobs. The person still chooses which staff login the agent works as; the suggestion follows the job.
TEMPLATES = [
    {"key": "analyst", "name": "Business analyst", "access": "read", "roles": ["director", "super_admin"],
     "purpose": "Answer questions about how the business is doing: enquiries and conversion, deals and commission, rent collected and arrears, "
                "occupancy and short-stay income, branch scores, investor returns. Read only. Say which screen or report each figure comes from "
                "and the dates it covers."},
    {"key": "sales", "name": "Sales assistant", "access": "write", "roles": ["sales_agent", "branch_manager"],
     "purpose": "Keep enquiries moving: find leads waiting for a first reply or with an overdue follow-up, log calls and WhatsApp chats as activities, "
                "set the next follow-up, book site visits and find matching listings. Never change prices, offers or commission."},
    {"key": "collections", "name": "Rent & collections assistant", "access": "read", "roles": ["accountant"],
     "purpose": "Track money owed: rent arrears by lease and age, tenant bills due (EB, water, maintenance), payments tenants say they made that are "
                "waiting for a check, owner statements and payouts. Prepare calling lists; don't record payments."},
    {"key": "care", "name": "Property care desk", "access": "write", "roles": ["property_manager"],
     "purpose": "Look after tenants' and owners' service requests: log repairs and cleaning as requests, reply in the request thread, raise work orders "
                "for vendors and make sure every urgent request has someone on it. Leases ending in the next 60 days need a renewal call."},
    {"key": "stays", "name": "Short-stay desk", "access": "write", "roles": ["shortstay_ops"],
     "purpose": "Run the short-stay calendar: arrivals and departures this week, bookings missing guest details, clashes between platforms, "
                "cleaning between stays and dates to close. Prices and payouts stay with people."},
    {"key": "listings", "name": "Listings assistant", "access": "read", "roles": ["marketing", "branch_manager"],
     "purpose": "Keep the listings healthy: properties waiting for photos, verification or authorisation, listings with no enquiries, "
                "which lead sources and campaigns bring buyers and tenants. Read only; the website is published by people."},
]
TEMPLATE_KEYS = {t["key"] for t in TEMPLATES}


def _rt(label, group, module, about, list_path, get=None, create=None, update=None, actions=None, related=None, title=("name", "title")):
    return {"label": label, "group": group, "module": module, "about": about, "list": list_path, "get": get, "create": create,
            "update": update, "actions": actions or {}, "related": related or {}, "title": title}


RECORD_TYPES = {
    "leads": _rt("Leads", "Customers & sales", "leads", "Enquiries from the website, property portals, calls and walk-ins, each with a stage, "
                 "an owner (assigned_to) and a next follow-up.", "/api/leads", "/api/leads/{id}", "/api/leads", ("PATCH", "/api/leads/{id}"),
                 {"log_activity": ("POST", "/api/leads/{id}/activities", "Log a call, WhatsApp, email, visit or note (and the next follow-up)"),
                  "book_site_visit": ("POST", "/api/leads/{id}/site-visits", "Book a site visit to a property"),
                  "share_listings": ("POST", "/api/leads/{id}/share-listings", "Send the lead a set of listings"),
                  "convert": ("POST", "/api/leads/{id}/convert", "Turn the lead into a deal")},
                 {"matching_listings": "/api/leads/{id}/matches"}),
    "customers": _rt("Customers", "Customers & sales", "customers", "One record per person or business (matched by mobile), linked to their "
                     "enquiries, deals, leases, stays and investments.", "/api/customers", "/api/customers/{id}", "/api/customers",
                     ("PATCH", "/api/customers/{id}"), {"add_note": ("POST", "/api/customers/{id}/notes", "Add a note to the customer's record")}),
    "properties": _rt("Properties", "Customers & sales", "properties", "Property register: homes, plots, shops, offices, industrial sheds and "
                      "short-stay homes, third-party owned unless marked company-owned; listing status and authorisation.",
                      "/api/properties", "/api/properties/{id}", "/api/properties", ("PATCH", "/api/properties/{id}"),
                      {"change_status": ("POST", "/api/properties/{id}/transition", "Move the listing on (e.g. under offer, rented, sold, withdrawn)")},
                      title=("title",)),
    "owners": _rt("Owners", "Customers & sales", "owners", "Property owners and lessors, including NRI owners.", "/api/owners",
                  "/api/owners/{id}", "/api/owners", ("PATCH", "/api/owners/{id}"), related={"statement": "/api/owners/{id}/statement"}),
    "deals": _rt("Deals", "Customers & sales", "deals", "Sales, rentals and leases being closed: stage, agreed value, expected commission, offers.",
                 "/api/deals", "/api/deals/{id}", "/api/deals", ("PATCH", "/api/deals/{id}"),
                 {"add_offer": ("POST", "/api/deals/{id}/offers", "Record an offer from a party")}, title=("title",)),
    "site_visits": _rt("Site visits", "Customers & sales", "leads", "Visits booked for leads, with time, status and feedback.", "/api/site-visits",
                       update=("PATCH", "/api/site-visits/{id}"), title=("lead_name", "property_title")),
    "agreements": _rt("Agreements", "Customers & sales", "agreements", "Rental, lease, sale, brokerage, management and co-investment agreements "
                      "(drafts, final, signed).", "/api/agreements", "/api/agreements/{id}", "/api/agreements", ("PATCH", "/api/agreements/{id}"),
                      title=("title",)),
    "leases": _rt("Leases & rent", "Operations", "leases", "Leases with tenant, rent, deposit, end date, arrears and the rent schedule. Rent "
                  "received is owner money, held in the owner-funds ledger.", "/api/leases", "/api/leases/{id}", "/api/leases",
                  actions={"add_bill": ("POST", "/api/leases/{id}/charges", "Add a tenant bill (EB by meter reading, water, maintenance…)")},
                  title=("property_title", "tenant_name")),
    "tenant_bills": _rt("Tenant bills", "Operations", "leases", "EB, water, association maintenance and other bills on leases: amount, due date, "
                        "collected by us or paid to the provider, status.", "/api/charges", title=("label", "property_title")),
    "payment_notices": _rt("Payments tenants reported", "Operations", "leases", "\"I have paid\" notices from tenants (UPI reference), waiting "
                           "for staff to check against the bank.", "/api/payment-notices", title=("label", "tenant_name")),
    "service_requests": _rt("Service requests", "Operations", "maintenance", "Repairs, cleaning, documents and questions from tenants, owners, "
                            "buyers and investors, with a conversation, priority, reply and fix targets.", "/api/tickets", "/api/tickets/{id}",
                            "/api/tickets", ("PATCH", "/api/tickets/{id}"),
                            {"reply": ("POST", "/api/tickets/{id}/messages", "Reply in the request thread, or add an internal note"),
                             "make_work_order": ("POST", "/api/tickets/{id}/work-order", "Raise a work order for a vendor from the request")},
                            {"categories_and_targets": "/api/tickets/options", "counts": "/api/tickets/stats"}, title=("title",)),
    "work_orders": _rt("Work orders", "Operations", "maintenance", "Repair and maintenance jobs for vendors, with quote, cost and who pays.",
                       "/api/work-orders", "/api/work-orders/{id}", create="/api/work-orders", update=("PATCH", "/api/work-orders/{id}"), title=("title",)),
    "vendors": _rt("Vendors", "Operations", "maintenance", "Plumbers, electricians, cleaners and other vendors.", "/api/vendors", create="/api/vendors",
                    update=("PATCH", "/api/vendors/{id}")),
    "stay_bookings": _rt("Short-stay bookings", "Operations", "shortstay", "Bookings from Airbnb, Booking.com, MakeMyTrip, Agoda, the website "
                         "and direct, with guest, nights, gross, fees and status.", "/api/bookings", "/api/bookings/{id}", create="/api/bookings",
                         update=("PATCH", "/api/bookings/{id}"),
                         actions={"set_status": ("PATCH", "/api/bookings/{id}/status", "Check in, check out or mark no-show"),
                                  "cancel": ("POST", "/api/bookings/{id}/cancel", "Cancel the booking"),
                                  "log_issue": ("POST", "/api/bookings/{id}/issues", "Note a damage or guest issue")},
                         title=("property_title", "guest_name")),
    "stay_homes": _rt("Short-stay homes", "Operations", "shortstay", "Homes run as short stays and their platforms.", "/api/short-stay/units",
                      title=("title",)),
    "tasks": _rt("Tasks", "Work", "tasks", "Tasks for the team, with assignee, due date and priority.", "/api/tasks", "/api/tasks/{id}", create="/api/tasks",
                 update=("PATCH", "/api/tasks/{id}"), title=("title",)),
    "approvals": _rt("Approvals", "Work", "dashboard", "Requests waiting for a decision (publishing, discounts, refunds…). AI agents can read them; "
                     "people decide.", "/api/approvals", title=("summary", "kind")),
    "documents": _rt("Documents", "Operations", "documents", "Files stored against properties, leases, owners and customers, with type and expiry. "
                     "The files themselves open only in the app.", "/api/documents", title=("original_name",)),
    "invoices": _rt("Invoices", "Money", "finance", "Commission and service invoices with totals, payments and status.", "/api/invoices",
                    "/api/invoices/{id}", title=("customer_name", "number")),
    "expenses": _rt("Expenses", "Money", "finance", "Company and owner expenses by category and vendor.", "/api/expenses", title=("description",)),
    "owner_statements": _rt("Owner statements", "Money", "finance", "Monthly statements per owner: rent collected, fee, expenses, bills, net "
                            "payable and payout status.", "/api/owner-statements", title=("owner_name", "month")),
    "investors": _rt("Investors", "Money", "investors", "Co-investors with holdings, value now, payouts and returns.", "/api/investors",
                     "/api/investors/{id}", "/api/investors", ("PATCH", "/api/investors/{id}")),
    "investment_projects": _rt("Investment projects", "Money", "investors", "Co-investment projects: raised, value, payouts, return.",
                               "/api/inv-projects", "/api/inv-projects/{id}", "/api/inv-projects", ("PATCH", "/api/inv-projects/{id}"),
                               {"post_update": ("POST", "/api/inv-projects/{id}/updates", "Post a progress update for the project's investors")}),
    "campaigns": _rt("Campaigns", "Website & marketing", "cms", "Marketing campaigns with their lead codes, budgets, leads and wins.", "/api/campaigns",
                     create="/api/campaigns", update=("PATCH", "/api/campaigns/{id}")),
}
CODE_FIELDS = ("code", "number", "listing_id", "receipt_no")
SEARCHABLE = ("leads", "customers", "properties", "owners", "investors", "service_requests", "agreements", "documents")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
