"""Records what the app shows, for the hosted preview.

It starts the real server with sample data, opens the built app in a browser as every kind of person, goes through the
pages, tabs and choices, and keeps each reply those pages asked for. The preview (frontend/src/demo) answers from these
recordings, so it always looks like the real app and there is no second copy of the rules to keep in step.

    cd frontend && GENERATE_SOURCEMAP=false yarn build && cd ..      # the pages to go through
    python demo/export.py                                            # -> demo/build/data and demo/build/pdf
    cd frontend && yarn build:preview && cd ..
    python demo/package.py                                           # -> demo/build/artifact

Needs: pip install -r backend/requirements.txt mongomock-motor playwright, Google Chrome, and pdftoppm (poppler-utils).
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, deque
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "demo/build"
PAGES = Path(os.environ.get("BUILD_PATH") or ROOT / "frontend/build")
TMP = Path(tempfile.mkdtemp(prefix="estates-preview-"))
PORT = 8899
BASE = f"http://127.0.0.1:{PORT}"
PASSWORD = "Demo@12345"

os.environ.update({
    "MONGO_URL": os.environ.get("PREVIEW_MONGO_URL", "mongomock://preview"), "DB_NAME": "estates_preview", "JWT_SECRET": "preview-" + "x" * 40,
    "SEED_DEMO": "true", "DEMO_PASSWORD": PASSWORD, "ADMIN_EMAIL": "admin@demo.sellandiamman.test", "ADMIN_PASSWORD": PASSWORD, "BCRYPT_ROUNDS": "4",
    "DISABLE_AUTOMATIONS": "true", "COOKIE_SECURE": "false", "SITE_URL": BASE, "CORS_ORIGINS": BASE, "UPLOAD_DIR": str(TMP / "uploads"), "STATIC_DIR": str(ROOT / "frontend/public"),
    "VAULT_KEY": "ZGVtby1wcmV2aWV3LXZhdWx0LWtleS0zMi1ieXRlcyE=",  # a throwaway key for made-up logins
})
sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402
import uvicorn  # noqa: E402
from PIL import Image  # noqa: E402
from playwright.async_api import async_playwright  # noqa: E402
from starlette.exceptions import HTTPException  # noqa: E402
from starlette.staticfiles import StaticFiles  # noqa: E402

from app.core.clock import now_iso  # noqa: E402
from app.core.db import db  # noqa: E402
from app.jobs.reminders import run_automations  # noqa: E402
from app.main import app  # noqa: E402

STAFF = ["admin", "director", "branch.manager", "sales.agent", "property.manager", "accountant", "marketing", "shortstay.ops", "auditor"]
CUSTOMERS = ["tenant", "owner", "buyer", "investor"]
RECORD_ID = re.compile(r"/([0-9a-f]{8}-[0-9a-f-]{27}|[a-z]+-[0-9a-f]{8,}|SEL-\d+)")


class Pages(StaticFiles):
    """The built app: addresses that are no file open index.html."""

    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except HTTPException:
            return await super().get_response("index.html", scope)


visits = 0


def headers(**more):
    global visits
    visits += 1  # another address each time, so the limits per visitor are never reached
    return {"X-Forwarded-For": f"10.{visits // 65536}.{visits // 256 % 256}.{visits % 256}", "Origin": BASE, **more}


async def sign_in(who):
    c = httpx.AsyncClient(base_url=f"{BASE}/api", timeout=60)
    r = await c.post("/auth/login", json={"email": f"{who}@demo.sellandiamman.test", "password": PASSWORD}, headers=headers())
    r.raise_for_status()
    return c


def say(*words):
    print(*words, flush=True)


# ---------------- Going through the app ----------------
class Walk:
    """One person's way through the app, and every reply their pages got."""

    def __init__(self, page):
        self.page, self.kept, self.open, self.waiting, self.faults, self.pages = page, {}, 0, [], set(), 0
        page.on("request", self._asked)
        page.on("requestfinished", self._done)
        page.on("requestfailed", self._done)
        page.on("response", lambda r: self.waiting.append(asyncio.create_task(self._keep(r))))
        page.on("pageerror", lambda e: self.faults.add(f"{urlsplit(page.url).path}: {str(e)[:200]}"))

    def _asked(self, r):
        self.open += r.url.startswith(BASE)

    def _done(self, r):
        self.open -= r.url.startswith(BASE)

    async def _keep(self, r):
        path = r.url.removeprefix(f"{BASE}/api")
        if r.status >= 400:
            self.faults.add(f"{urlsplit(self.page.url).path}: {r.status} for {r.request.method} {path[:120]}")
        if not r.url.startswith(f"{BASE}/api/") or r.status != 200 or "json" not in r.headers.get("content-type", ""):
            return
        b = r.request.post_data_json if path == "/agreements/preview" else None
        if r.request.method == "GET" or b:
            try:
                self.kept[f"preview|{b['template']}|{b.get('entity_id') or ''}" if b else path] = await r.json()
            except Exception:  # noqa: BLE001 - the page moved on before the reply was read; it asks again next time
                return

    async def rest(self):
        """Until the page has nothing left to load: no calls under way for a moment, and no "Loading…" on it."""
        quiet = 0
        for _ in range(600):
            await asyncio.sleep(0.02)
            quiet = 0 if self.open > 0 else quiet + 1
            if quiet >= 7 and not await self.page.locator("[data-testid=loading]").count():
                break
        await asyncio.gather(*self.waiting)
        self.waiting.clear()

    async def choices(self):
        """Every tab and every choice of the filters on the page."""
        tabs = self.page.locator('main [role=tab]:visible')
        for i in range(min(await tabs.count(), 24)):
            try:
                await tabs.nth(i).click(timeout=1500)
                await self.rest()
            except Exception:  # noqa: BLE001 - the page changed under the click
                break
        picks = self.page.locator("main .filter-bar select:visible, main .contents > select:visible")
        for i in range(min(await picks.count(), 6)):
            values = await picks.nth(i).evaluate("e => [...e.options].map((o) => o.value)")
            if len(values) > 16:
                continue
            for v in [*values, values[0]]:
                await picks.nth(i).select_option(v, timeout=1500)
                await self.rest()

    async def _links(self):
        return await self.page.eval_on_selector_all("a[href^='/']", "all => all.map((a) => a.getAttribute('href').split('#')[0])")

    async def go(self, start, inside, deep=True, most=900):
        """Opens the page, then every page it links to that lies `inside`."""
        todo, seen, same = deque(start), set(start), Counter()
        while todo and len(seen) < most:
            path = todo.popleft()
            await self.page.goto(BASE + path, wait_until="load")
            await self.rest()
            self.pages += 1
            if os.environ.get("SHOW"):
                say(f"    {path} ({len(todo)} to go)")
            if not deep:
                continue
            links = await self._links()
            await self.choices()
            for href in [*links, *await self._links()]:
                if re.match(inside, href) and href not in seen and "login" not in href:
                    seen.add(href)
                    same[href.split("?")[0]] += 1
                    if same[href.split("?")[0]] <= 12:  # next month, and the one after, and the one after…
                        todo.append(href)
        return self.kept


async def whole_lists(c, kept, add=None):
    """Lists come page by page. The whole list is kept too: searching and turning pages in the preview work on it."""
    paths = {k.split("?")[0] for k, v in kept.items() if isinstance(v, dict) and isinstance(v.get("items"), list) and "total" in v}
    for path in sorted(paths):
        for limit in (500, 200, 30):
            r = await c.get(path, params={"limit": limit}, headers=headers(**(add or {})))
            if r.status_code == 200:
                kept[f"{path}?all"] = r.json()
                break


async def replay(c, keys, add=None):
    """What another person (or another branch) gets for the same questions."""
    out = {}
    for k in keys:
        if "|" in k or k.endswith("?all"):
            continue
        r = await c.get(k, headers=headers(**(add or {})))
        if r.status_code == 200 and "json" in r.headers.get("content-type", ""):
            out[k] = r.json()
    return out


async def secrets(c, kept):
    """The made-up passwords of the sample vault, for the people who may see them."""
    if (await c.post("/vault/unlock", json={"password": PASSWORD}, headers=headers())).status_code != 200:
        return
    for it in {i["id"]: i for k, v in kept.items() if k.startswith("/vault/items") and isinstance(v, dict) for i in v.get("items", [])}.values():
        for field in ["password", "notes", *(f"field:{x}" for x in it.get("secret_labels") or [])]:
            r = await c.post(f"/vault/items/{it['id']}/reveal", json={"field": field, "purpose": "view"}, headers=headers())
            if r.status_code == 200:
                kept[f"secret|{it['id']}|{field}"] = r.json()


# ---------------- Papers ----------------
def pictures(pdf, name):
    """A PDF as one picture per page."""
    src = TMP / f"{name}.pdf"
    src.write_bytes(pdf)
    subprocess.run(["pdftoppm", "-r", "110", "-png", str(src), str(TMP / name)], check=True)
    out = []
    for i, p in enumerate(sorted(TMP.glob(f"{name}-*.png")), 1):
        Image.open(p).convert("RGB").save(OUT / "pdf" / f"{name}-{i}.webp", "WEBP", quality=70, method=6)
        out.append(f"{name}-{i}.webp")
        p.unlink()
    return out


async def papers(people):
    """Every kind of PDF and list the app makes, a few of each (all agreements)."""
    files, admin = {}, people["admin"]

    async def grab(path, name, *also, who=admin):
        r = await who.get(path, headers=headers())
        if r.status_code == 200 and r.content.startswith(b"%PDF"):
            for p in (path, *also):
                files[p.split("?")[0]] = {"pages": pictures_of.setdefault(name, None) or pictures_of.update({name: pictures(r.content, name)}) or pictures_of[name]}
        elif r.status_code == 200:
            files[path.split("?")[0]] = {"text": r.text.lstrip("\ufeff")[:200000]}
        else:
            print("  not made:", path, r.status_code)
    pictures_of = {}

    async def rows(coll, f=None, n=4):
        return await db[coll].find(f or {}, {"_id": 0}).to_list(n)
    for i, x in enumerate(await rows("invoices")):
        await grab(f"/invoices/{x['id']}/pdf", f"invoice-{i}")
    for i, x in enumerate(await rows("payments", {"receipt_no": {"$ne": None}}, 3)):
        await grab(f"/payments/{x['id']}/receipt.pdf", f"receipt-{i}")
    for i, x in enumerate(await rows("deals", None, 3)):
        await grab(f"/deals/{x['id']}/summary.pdf", f"deal-{i}")
    for i, x in enumerate(await rows("rent_payments", {"receipt_no": {"$ne": None}}, 6)):
        await grab(f"/rent-payments/{x['id']}/receipt.pdf", f"rent-{i}", f"/portal/rent-receipts/{x['id']}/pdf", f"/tenant/rent-receipts/{x['id']}/pdf")
    for i, x in enumerate(await rows("charge_payments", {"receipt_no": {"$ne": None}}, 3)):
        await grab(f"/charge-payments/{x['id']}/receipt.pdf", f"bill-{i}", f"/tenant/bill-receipts/{x['id']}/pdf")
    owner = await db.users.find_one({"role": "owner"}, {"_id": 0})
    for s in await rows("owner_statements", {"owner_id": owner["owner_id"]}, 3):
        await grab(f"/owners/{owner['owner_id']}/statement.pdf?month={s['month']}", f"statement-{s['month']}", f"/portal/statements/{s['month']}/pdf")
    for x in await rows("properties", {"listing_id": {"$ne": None}, "status": "published"}, 6):
        await grab(f"/public/properties/{x['listing_id']}/brochure.pdf", f"brochure-{x['listing_id']}")
    for i, x in enumerate(await rows("agreements", {"deleted": {"$ne": True}}, 20)):
        await grab(f"/agreements/{x['id']}/pdf", f"agreement-{i}", f"/agreements/{x['id']}/docx")
    for i, x in enumerate(await rows("investors", {"deleted": {"$ne": True}}, 2)):
        await grab(f"/investors/{x['id']}/statement.pdf", f"investor-{i}")
    await grab("/investor/statement.pdf", "investor-mine", who=people["investor"])
    for path in ("/ceo/report.pdf", "/team/org.pdf", "/ceo/report.csv", "/leads/export.csv", "/customers/export.csv"):
        await grab(path, path.strip("/").replace("/", "-").removesuffix(".pdf"))
    for r in (await admin.get("/reports", headers=headers())).json():
        await grab(f"/reports/{r['name']}.csv", r["name"])
    c = await db.customers.find_one({}, {"_id": 0})
    await grab(f"/customers/{c['id']}/data.json", "customer-data")
    for i, d in enumerate(await rows("documents", {"content_type": "application/pdf"}, 8)):
        url = (await admin.post(f"/documents/{d['id']}/link", headers=headers())).json()["url"]
        await grab(url.removeprefix("/api"), f"doc-{i}")
        hit = files.pop(url.removeprefix("/api").split("?")[0], None)
        if hit:
            files[f"/documents/{d['id']}/link"] = files[f"/my/documents/{d['id']}/link"] = hit
    return files


# ---------------- All together ----------------
def save(name, data):
    p = OUT / "data" / f"{name}.json"
    p.write_text(json.dumps(data, ensure_ascii=False, default=str, separators=(",", ":")))
    say(f"  {name}: {len(data)} replies, {p.stat().st_size / 1024:.0f} KB")


async def main():
    for d in ("data", "pdf"):
        shutil.rmtree(OUT / d, ignore_errors=True)
        (OUT / d).mkdir(parents=True)
    await db.client.drop_database("estates_preview")
    app.mount("/", Pages(directory=PAGES, html=True))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="error"))
    running = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.1)
    await run_automations()
    people = {who: await sign_in(who) for who in [*STAFF, *CUSTOMERS]}

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel=None if os.environ.get("CHROME") else "chrome", executable_path=os.environ.get("CHROME"), args=["--no-sandbox"])

        async def walk(who, start, inside, **how):
            context = await browser.new_context(viewport={"width": 1360, "height": 900}, locale="en-IN", timezone_id="Asia/Kolkata", extra_http_headers={"X-Forwarded-For": headers()["X-Forwarded-For"]})
            if who:
                await context.add_cookies([{"name": c.name, "value": c.value, "url": BASE} for c in people[who].cookies.jar])
            w = Walk(await context.new_page())
            try:
                kept = await w.go(start, inside, **how)
                say(f"  {who or 'visitor'}: went through {w.pages} pages")
                return kept
            finally:
                await context.close()
                for f in sorted(w.faults):  # nothing here means every page, tab and filter answered
                    say(f"  ! {who or 'visitor'} {f}")

        site = await walk(None, ["/", "/properties", "/login", "/login/tenant", "/erp/login", "/shortlist"], r"^/(properties|properties-in|insights|services|legal|about|contact|faq|requirement|list-property)\b")
        site = {k: v for k, v in site.items() if k.startswith("/public/") or k == "/auth/session"}
        await whole_lists(httpx.AsyncClient(base_url=f"{BASE}/api", timeout=60), site)
        save("site", site)

        say("Going through the staff app…")
        kept = {"admin": await walk("admin", ["/erp"], r"^/erp(/|\?|$)")}
        questions = list(kept["admin"])
        for who in STAFF[1:]:
            mine = await walk(who, ["/erp"], r"^/erp/[a-z-]+$", most=40)  # the pages of their own menu: some lists start with their own work
            kept[who] = {**await replay(people[who], [k for k in questions if k not in mine]), **mine}
        for who in CUSTOMERS:
            kept[who] = await walk(who, [f"/{who}"], rf"^/{who}\b")
        await browser.close()

    branches = [b["id"] for b in kept["admin"]["/auth/session"]["user"].get("branches") or [] if b.get("id")] or [b["id"] async for b in db.branches.find({}, {"id": 1})]
    for who, data in kept.items():
        await whole_lists(people[who], data)
        await secrets(people[who], data)
        save(who, data)
        me = data["/auth/session"]["user"]
        if who not in STAFF or me.get("branch_ids"):
            continue
        for b in branches:  # the lists and figures of one branch
            add = {"X-Branch": b}
            part = await replay(people[who], [k for k in data if not RECORD_ID.search(k) and not k.startswith(("/auth", "/public"))], add)
            await whole_lists(people[who], part, add)
            save(f"{who}@{b}", {k: v for k, v in part.items() if v != data.get(k)})
    save("files", await papers(people))
    save("about", {"exported_at": now_iso()})
    server.should_exit = True
    await running
    shutil.rmtree(TMP, ignore_errors=True)
    print(f"{sum(1 for _ in (OUT / 'pdf').iterdir())} pictures of papers, {sum(f.stat().st_size for f in (OUT / 'data').iterdir()) / 1e6:.1f} MB of replies")


if __name__ == "__main__":
    if not (PAGES / "index.html").exists():
        sys.exit(f"Build the app first: {urlsplit(str(PAGES)).path} has no index.html")
    asyncio.run(main())
