"""Password vault: categories and ready-made entries for the sites the company uses."""

from app.core.roles import PERMS, PORTAL_ROLES, ROLES

VAULT_CATEGORIES = {"short_stay": "Short-stay channels", "listing_portal": "Property portals", "government": "Government & registration",
              "tax": "Tax & compliance", "utilities": "Utilities (EB, water)", "banking": "Banking", "payments": "Payments",
              "marketing": "Marketing & social", "email": "Email & accounts", "web": "Website, domain & hosting",
              "property": "Property access (Wi-Fi, locks)", "other": "Other"}
# Starting points so staff don't type URLs; the hint says what the login name usually is on that site.
PRESETS = [
    {"key": "airbnb", "name": "Airbnb (host account)", "url": "https://www.airbnb.co.in/hosting", "category": "short_stay", "hint": "Email or mobile", "rotate_days": 180},
    {"key": "booking_com", "name": "Booking.com extranet", "url": "https://admin.booking.com", "category": "short_stay", "hint": "Login name", "fields": ["Property ID"], "rotate_days": 180},
    {"key": "agoda", "name": "Agoda YCS", "url": "https://ycs.agoda.com", "category": "short_stay", "hint": "Email", "fields": ["Property ID"], "rotate_days": 180},
    {"key": "mmt", "name": "MakeMyTrip / Goibibo (InGo-MMT)", "url": "https://in.goibibo.com/extranet/", "category": "short_stay", "hint": "Email or mobile", "fields": ["Hotel code"], "rotate_days": 180},
    {"key": "vrbo", "name": "Vrbo", "url": "https://www.vrbo.com", "category": "short_stay", "hint": "Email", "rotate_days": 180},
    {"key": "expedia", "name": "Expedia Partner Central", "url": "https://apps.expediapartnercentral.com", "category": "short_stay", "hint": "Username", "fields": ["Property ID"], "rotate_days": 180},
    {"key": "99acres", "name": "99acres", "url": "https://www.99acres.com", "category": "listing_portal", "hint": "Email or mobile"},
    {"key": "magicbricks", "name": "MagicBricks", "url": "https://www.magicbricks.com", "category": "listing_portal", "hint": "Email or mobile"},
    {"key": "housing", "name": "Housing.com", "url": "https://housing.com", "category": "listing_portal", "hint": "Mobile"},
    {"key": "nobroker", "name": "NoBroker", "url": "https://www.nobroker.in", "category": "listing_portal", "hint": "Mobile"},
    {"key": "olx", "name": "OLX", "url": "https://www.olx.in", "category": "listing_portal", "hint": "Mobile"},
    {"key": "tnreginet", "name": "TNREGINET (registration)", "url": "https://tnreginet.gov.in", "category": "government", "hint": "User ID"},
    {"key": "tnrera", "name": "TNRERA", "url": "https://rera.tn.gov.in", "category": "government", "hint": "User ID", "fields": ["Registration no."]},
    {"key": "tangedco", "name": "TNPDCL / TANGEDCO (EB)", "url": "https://www.tnebltd.gov.in", "category": "utilities", "hint": "User ID", "fields": ["Service connection no."]},
    {"key": "gst", "name": "GST portal", "url": "https://services.gst.gov.in", "category": "tax", "hint": "Username", "fields": ["GSTIN"], "rotate_days": 90},
    {"key": "income_tax", "name": "Income Tax e-filing", "url": "https://eportal.incometax.gov.in", "category": "tax", "hint": "PAN", "rotate_days": 90},
    {"key": "traces", "name": "TRACES (TDS)", "url": "https://www.tdscpc.gov.in", "category": "tax", "hint": "User ID", "fields": ["TAN"], "rotate_days": 90},
    {"key": "mca", "name": "MCA21", "url": "https://www.mca.gov.in", "category": "government", "hint": "User ID"},
    {"key": "google_business", "name": "Google Business Profile", "url": "https://business.google.com", "category": "marketing", "hint": "Google account"},
    {"key": "google", "name": "Google account / Gmail", "url": "https://accounts.google.com", "category": "email", "hint": "Email", "rotate_days": 180},
    {"key": "meta", "name": "Facebook / Instagram (Meta Business)", "url": "https://business.facebook.com", "category": "marketing", "hint": "Email"},
    {"key": "whatsapp_business", "name": "WhatsApp Business", "url": "https://business.whatsapp.com", "category": "marketing", "hint": "Phone number"},
    {"key": "youtube", "name": "YouTube", "url": "https://studio.youtube.com", "category": "marketing", "hint": "Google account"},
    {"key": "linkedin", "name": "LinkedIn", "url": "https://www.linkedin.com", "category": "marketing", "hint": "Email"},
    {"key": "godaddy", "name": "GoDaddy (domain)", "url": "https://sso.godaddy.com", "category": "web", "hint": "Customer number or email", "rotate_days": 180},
    {"key": "hostinger", "name": "Hostinger (server)", "url": "https://hpanel.hostinger.com", "category": "web", "hint": "Email", "rotate_days": 180},
    {"key": "razorpay", "name": "Razorpay", "url": "https://dashboard.razorpay.com", "category": "payments", "hint": "Email", "rotate_days": 90},
    {"key": "phonepe_business", "name": "PhonePe Business", "url": "https://business.phonepe.com", "category": "payments", "hint": "Mobile"},
    {"key": "paytm_business", "name": "Paytm for Business", "url": "https://dashboard.paytm.com", "category": "payments", "hint": "Mobile"},
    {"key": "bank", "name": "Net banking", "url": "", "category": "banking", "hint": "User ID", "fields": ["Corporate ID"], "rotate_days": 90},
    {"key": "wifi", "name": "Wi-Fi network", "url": "", "category": "property", "hint": "Network name (SSID)"},
    {"key": "door_code", "name": "Smart lock or key-safe code", "url": "", "category": "property", "hint": "Lock name"},
    {"key": "other", "name": "Other", "url": "", "category": "other", "hint": "Username"},
]
PRESET = {p["key"]: p for p in PRESETS}
# roles a login can be shared with: staff roles that may open the vault at all (never the auditor or customers)
STAFF_ROLE_KEYS = [r for r in ROLES if r not in PORTAL_ROLES and "r" in PERMS.get(r, {}).get("vault", "")]
