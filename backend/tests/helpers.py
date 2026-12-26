"""What every API test needs: the address of the running server, sign-ins, and small helpers.

The tests run against a running backend (TEST_BASE_URL, default http://localhost:8001) that was started with
SEED_DEMO=true and a VAULT_KEY. Passwords come from the environment, the same values as in backend/.env."""
import io
import os
import random
import uuid
from datetime import date, datetime, timedelta, timezone

import requests
from PIL import Image

BASE = (os.environ.get("TEST_BASE_URL") or "http://localhost:8001").rstrip("/")
API = f"{BASE}/api"
ADMIN = (os.environ.get("ADMIN_EMAIL", "admin@estates.test"), os.environ.get("ADMIN_PASSWORD", "Admin@Estates2026"))
PASSWORD = os.environ.get("DEMO_PASSWORD", "Demo@12345")
DOMAIN = "demo.sellandiamman.test"
_sessions = {}


def ip():
    """A new address for each visitor, so that the limits on one address don't get in the way."""
    return f"10.{random.randint(0, 255)}.{random.randint(0, 255)}.{random.randint(1, 254)}"


def key():
    return str(uuid.uuid4())


def tag():
    return uuid.uuid4().hex[:6]


def phone():
    return "9" + "".join(random.choice("0123456789") for _ in range(9))


def today():
    """The day in India, which is the day the app works with."""
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).date()


def day(offset=0):
    return (today() + timedelta(days=offset)).isoformat()


def month(offset=0):
    t = today()
    y, m = divmod(t.year * 12 + t.month - 1 + offset, 12)
    return f"{y:04d}-{m + 1:02d}"


def first_of(offset=0):
    return f"{month(offset)}-01"


def add_months(iso, n):
    d = date.fromisoformat(iso)
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    last = [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m]
    return date(y, m + 1, min(d.day, last)).isoformat()


def photo(size=(640, 480), color=(180, 60, 60), fmt="PNG", exif=None):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt, **({"exif": exif} if exif else {}))
    return buf.getvalue()


def new_login(email, password=PASSWORD):
    s = requests.Session()
    s.headers["X-Forwarded-For"] = ip()
    r = s.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return s


def login(name, password=PASSWORD):
    """A signed-in session, kept for the whole file. `name` is an address or the part before @ of a demo login."""
    email = name if "@" in name else f"{name}@{DOMAIN}"
    if email not in _sessions:
        _sessions[email] = new_login(email, password)
    return _sessions[email]


def admin():
    return login(*ADMIN)


def visitor():
    s = requests.Session()
    s.headers["X-Forwarded-For"] = ip()
    return s


def ok(r, status=200):
    """The reply, after checking that the call worked."""
    assert r.status_code == status, f"{r.request.method} {r.request.url} -> {r.status_code}: {r.text[:600]}"
    return r.json() if "json" in r.headers.get("content-type", "") else r


def items(s, path, **params):
    """All rows of a paged list."""
    params = {k.rstrip("_"): v for k, v in params.items()}
    out, page = [], 1
    while True:
        d = ok(s.get(f"{API}{path}", params={"limit": 200, **params, "page": page}))
        out += d["items"]
        if len(out) >= d["total"] or not d["items"]:
            return out
        page += 1


def is_pdf(r):
    return r.status_code == 200 and r.content[:4] == b"%PDF"


# ---- records most tests need ----
def make_owner(**extra):
    return ok(admin().post(f"{API}/owners", json={"name": f"TEST_Owner {tag()}", "phone": phone(), **extra}))


def make_property(transaction="rent", price=15000, branch="br-erode", **extra):
    owner_id = extra.pop("owner_id", None) or make_owner()["id"]
    unit = {"rent": "per_month", "lease": "per_month", "short_stay": "per_night"}.get(transaction, "total")
    return ok(admin().post(f"{API}/properties", json={
        "title": f"TEST_ Home {tag()}", "category": "residential", "transaction": transaction, "owner_id": owner_id, "city": "Erode",
        "locality": "Thindal", "price": price, "price_unit": unit, "branch_id": branch, "description_public": "TEST public description", **extra}))


def publish(pid, days=180):
    a = admin()
    ok(a.post(f"{API}/properties/{pid}/transition", json={"to": "verification_pending"}))
    ok(a.post(f"{API}/properties/{pid}/verify", json={"ownership_verified": True, "authorization_signed": True, "marketing_authorized": True,
                                                       "authorization_expiry": day(days)}))
    ok(a.post(f"{API}/properties/{pid}/transition", json={"to": "ready_to_market"}))
    return ok(a.post(f"{API}/properties/{pid}/transition", json={"to": "published"}))


def make_lease(prop=None, rent=15000, start=None, end=None, **extra):
    prop = prop or make_property(price=rent)
    start = start or first_of(0)
    end = end or (date.fromisoformat(add_months(start, 11)) - timedelta(days=1)).isoformat()
    return ok(admin().post(f"{API}/leases", json={"property_id": prop["id"], "tenant_name": f"TEST_Tenant {tag()}", "tenant_phone": phone(),
                                                   "start_date": start, "end_date": end, "rent": rent, "deposit": 30000, "mgmt_fee_pct": 8, **extra}))


def pay_rent(lease_id, amount, day_=None, period=None, who=None, **extra):
    return (who or admin()).post(f"{API}/leases/{lease_id}/rent", json={"amount": amount, "method": "upi", "date": day_ or day(), "idempotency_key": key(),
                                                                        **({"period": period} if period else {}), **extra})


def make_stay_home(rate=2000, **extra):
    """A short-stay home of its own, so that tests don't meet each other's bookings."""
    p = make_property("short_stay", rate, nightly_rate=rate, **extra)
    publish(p["id"])
    return p


def book(home, check_in, nights=2, who=None, **extra):
    end = (date.fromisoformat(check_in) + timedelta(days=nights)).isoformat()
    return (who or admin()).post(f"{API}/bookings", json={"property_id": home["id"], "guest_name": "TEST_Guest", "guest_phone": phone(), "guests": 1,
                                                          "check_in": check_in, "check_out": end, "nightly_rate": 2000, **extra})


def tenant_of(lease):
    """A signed-in tenant of this lease."""
    email = f"tenant-{tag()}@example.com"
    r = ok(admin().post(f"{API}/leases/{lease['id']}/tenant-login", json={"email": email}))
    ok(visitor().post(f"{API}/auth/reset-password", json={"token": r["activation_link"].split("token=")[1], "password": "Tenant@12345"}))
    return new_login(email, "Tenant@12345")
