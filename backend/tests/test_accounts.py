"""Signing in, 2-step sign-in, users, and the four customer portals' doors."""
import os
import uuid

import pyotp
import requests
from helpers import ADMIN, API, DOMAIN, PASSWORD, admin, day, items, key, login, make_lease, make_owner, new_login, ok, phone, tag, visitor

NEW_PASSWORD = "Passw0rd!x"


class TestSessions:
    def test_cookie_is_http_only_and_logout_ends_it_on_the_server(self):
        s = visitor()
        r = s.post(f"{API}/auth/login", json={"email": f"auditor@{DOMAIN}", "password": PASSWORD})
        cookie = r.headers.get("set-cookie", "").lower()
        assert r.status_code == 200 and "access_token=" in cookie and "httponly" in cookie
        if os.environ.get("COOKIE_SECURE", "true").lower() != "false":
            assert "secure" in cookie
        assert ok(s.get(f"{API}/auth/me"))["role"] == "auditor"
        token = s.cookies.get("access_token")
        assert s.post(f"{API}/auth/logout").status_code == 200
        assert requests.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401

    def test_strangers_get_401_403_404(self):
        for p in ("documents", "leads", "properties", "customers", "today"):
            assert requests.get(f"{API}/{p}").status_code == 401, p
        assert requests.get(f"{API}/files/garbage-token").status_code == 403
        assert requests.get(f"{API}/public/media/{uuid.uuid4()}").status_code == 404

    def test_session_answers_without_an_error(self):
        assert ok(requests.get(f"{API}/auth/session")) == {"user": None}
        u = ok(login("auditor").get(f"{API}/auth/session"))["user"]
        assert u["role"] == "auditor" and "password_hash" not in u

    def test_wrong_password_and_wrong_shapes(self):
        assert visitor().post(f"{API}/auth/login", json={"email": f"auditor@{DOMAIN}", "password": "nope"}).status_code == 401
        assert visitor().post(f"{API}/auth/login", json={"email": {"$ne": None}, "password": "x"}).status_code == 422


class TestTwoStepSignIn:
    def test_enable_sign_in_recovery_and_reset(self):
        email = f"test_mfa_{tag()}@example.com"
        u = ok(admin().post(f"{API}/users", json={"email": email, "name": "TEST MFA", "role": "auditor", "password": NEW_PASSWORD}))
        s = new_login(email, NEW_PASSWORD)
        setup = ok(s.post(f"{API}/auth/mfa/setup"))
        assert "<svg" in setup["qr_svg"]
        assert s.post(f"{API}/auth/mfa/enable", json={"code": "000000"}).status_code == 422
        codes = ok(s.post(f"{API}/auth/mfa/enable", json={"code": pyotp.TOTP(setup["secret"]).now()}))["recovery_codes"]
        assert len(codes) == 8 and ok(s.get(f"{API}/auth/me"))["mfa_enabled"] is True
        # the password alone no longer signs in
        s2 = visitor()
        r = ok(s2.post(f"{API}/auth/login", json={"email": email, "password": NEW_PASSWORD}))
        assert r["mfa_required"] is True and "access_token" not in s2.cookies and s2.get(f"{API}/auth/me").status_code == 401
        assert s2.post(f"{API}/auth/mfa/login", json={"mfa_token": r["mfa_token"], "code": "123456"}).status_code == 401
        ok(s2.post(f"{API}/auth/mfa/login", json={"mfa_token": r["mfa_token"], "code": codes[0]}))
        # a recovery code works once only
        s3 = visitor()
        r3 = ok(s3.post(f"{API}/auth/login", json={"email": email, "password": NEW_PASSWORD}))
        assert s3.post(f"{API}/auth/mfa/login", json={"mfa_token": r3["mfa_token"], "code": codes[0]}).status_code == 401
        ok(s3.post(f"{API}/auth/mfa/login", json={"mfa_token": r3["mfa_token"], "code": pyotp.TOTP(setup["secret"]).now()}))
        # an administrator resets a lost phone, which also ends the sessions
        ok(admin().post(f"{API}/users/{u['id']}/mfa-reset"))
        assert s3.get(f"{API}/auth/me").status_code == 401
        row = next(x for x in items(admin(), "/users", q=email) if x["id"] == u["id"])
        assert not row.get("mfa_enabled") and "mfa_secret" not in row and "password_hash" not in row

    def test_required_roles_must_set_it_up_first(self):
        email = f"test_req_{tag()}@example.com"
        ok(admin().post(f"{API}/users", json={"email": email, "name": "TEST Req", "role": "marketing", "password": NEW_PASSWORD}))
        ok(admin().put(f"{API}/settings", json={"mfa_required_roles": ["marketing"]}))
        try:
            s = visitor()
            assert ok(s.post(f"{API}/auth/login", json={"email": email, "password": NEW_PASSWORD}))["mfa_setup_required"] is True
            blocked = s.get(f"{API}/properties")
            assert blocked.status_code == 403 and blocked.json()["detail"] == "mfa_setup_required"
            assert s.post(f"{API}/auth/mfa/setup").status_code == 200
        finally:
            ok(admin().put(f"{API}/settings", json={"mfa_required_roles": []}))


class TestUsers:
    def test_switching_a_person_off_ends_their_sessions_at_once(self):
        email = f"test_off_{tag()}@example.com"
        u = ok(admin().post(f"{API}/users", json={"email": email, "name": "TEST Leaver", "role": "sales_agent", "password": NEW_PASSWORD, "branch_ids": ["br-erode"]}))
        s = new_login(email, NEW_PASSWORD)
        assert s.get(f"{API}/leads").status_code == 200
        ok(admin().patch(f"{API}/users/{u['id']}", json={"active": False}))
        assert s.get(f"{API}/leads").status_code == 401
        assert visitor().post(f"{API}/auth/login", json={"email": email, "password": NEW_PASSWORD}).status_code in (401, 403)

    def test_role_change_works_at_once(self):
        email = f"test_role_{tag()}@example.com"
        u = ok(admin().post(f"{API}/users", json={"email": email, "name": "TEST Mover", "role": "sales_agent", "password": NEW_PASSWORD}))
        s = new_login(email, NEW_PASSWORD)
        assert s.get(f"{API}/invoices").status_code == 403
        ok(admin().patch(f"{API}/users/{u['id']}", json={"role": "accountant"}))
        r = s.get(f"{API}/invoices")
        assert r.status_code in (200, 401), "either the new rights apply, or the person signs in again; never the old rights"

    def test_only_administrators_manage_users(self):
        for who in ("director", "branch.manager", "auditor"):
            r = login(who).post(f"{API}/users", json={"email": f"x{tag()}@example.com", "name": "No", "role": "auditor", "password": NEW_PASSWORD})
            assert r.status_code == 403, who

    def test_nobody_locks_themselves_out(self):
        me = ok(admin().get(f"{API}/auth/me"))
        assert admin().patch(f"{API}/users/{me['id']}", json={"active": False}).status_code in (403, 409, 422)
        assert admin().patch(f"{API}/users/{me['id']}", json={"role": "auditor"}).status_code in (403, 409, 422)


class TestCustomerDoors:
    def test_each_customer_lands_in_their_own_portal(self):
        for who, ok_path, blocked in (("tenant", "/tenant/overview", "/portal/overview"), ("buyer", "/buyer/overview", "/tenant/overview"),
                                      ("owner", "/portal/overview", "/buyer/overview"), ("investor", "/investor/overview", "/portal/overview")):
            s = login(who)
            assert ok(s.get(f"{API}/auth/me"))["role"] == who
            assert s.get(f"{API}{ok_path}").status_code == 200, who
            assert s.get(f"{API}{blocked}").status_code == 403, who
            for staff_only in ("leads", "tickets", "properties", "invoices", "users/lite", "dashboard", "today", "customers", "investors",
                               "calendar?frm=2026-01-01&to=2026-01-31"):
                assert s.get(f"{API}/{staff_only}").status_code == 403, (who, staff_only)

    def test_staff_create_a_tenant_login_from_the_customer(self):
        a = admin()
        ls = next(x for x in items(a, "/leases") if x.get("customer_id") and x["tenant_name"] == "Sri Murugan Traders")
        c = ok(a.get(f"{API}/customers/{ls['customer_id']}"))
        kinds = {t["type"]: t["ok"] for t in c["login_types"]}
        assert kinds["tenant"] is True and kinds["buyer"] is True
        email = f"tenant-{tag()}@example.com"
        r = ok(a.post(f"{API}/customers/{c['id']}/logins", json={"type": "tenant", "email": email}))
        assert r["role"] == "tenant" and "/erp/reset-password?token=" in r["activation_link"]
        assert a.post(f"{API}/customers/{c['id']}/logins", json={"type": "tenant", "email": email}).status_code == 409
        assert any(u["email"] == email and u["role"] == "tenant" for u in ok(a.get(f"{API}/customers/{c['id']}"))["logins"])
        # setting the password from the link signs them into the tenant portal
        token = r["activation_link"].split("token=")[1]
        done = ok(visitor().post(f"{API}/auth/reset-password", json={"token": token, "password": "Tenant@12345"}))
        assert done["portal"] == "tenant"
        assert visitor().post(f"{API}/auth/reset-password", json={"token": token, "password": "Tenant@99999"}).status_code in (400, 403, 410, 422)
        t = new_login(email, "Tenant@12345")
        assert ls["code"] in {x["code"] for x in ok(t.get(f"{API}/tenant/overview"))["leases"]}

    def test_a_tenant_login_needs_a_lease(self):
        a = admin()
        c = ok(a.post(f"{API}/customers", json={"name": "TEST_No Lease", "phone": phone(), "types": ["buyer"]}))
        r = a.post(f"{API}/customers/{c['id']}/logins", json={"type": "tenant", "email": f"x{tag()}@example.com"})
        assert r.status_code == 422 and "lease" in r.json()["detail"].lower()

    def test_who_may_create_customer_logins(self):
        a = admin()
        c = ok(a.post(f"{API}/customers", json={"name": "TEST_Login Rights", "phone": phone(), "types": ["buyer"]}))
        assert login("sales.agent").post(f"{API}/customers/{c['id']}/logins", json={"type": "buyer", "email": f"b{tag()}@example.com"}).status_code in (403, 404)
        assert login("auditor").post(f"{API}/customers/{c['id']}/logins", json={"type": "buyer", "email": f"b{tag()}@example.com"}).status_code == 403
        assert login("director").post(f"{API}/customers/{c['id']}/logins", json={"type": "buyer", "email": f"b{tag()}@example.com"}).status_code == 200

    def test_one_address_two_portals(self):
        """A person who owns a flat and also buys through us uses one address and switches between the two portals."""
        a, email = admin(), f"two-{tag()}@example.com"
        ow = make_owner()
        first = ok(a.post(f"{API}/owners/{ow['id']}/portal-invite", json={"email": email}))
        assert first["role"] == "owner" and first["activation_link"]
        ok(visitor().post(f"{API}/auth/reset-password", json={"token": first["activation_link"].split("token=")[1], "password": "Both@12345"}))
        c = ok(a.post(f"{API}/customers", json={"name": "TEST_Two Hats", "phone": phone(), "types": ["buyer"]}))
        ok(a.post(f"{API}/customers/{c['id']}/logins", json={"type": "buyer", "email": email}))
        s = new_login(email, "Both@12345")
        me = ok(s.get(f"{API}/auth/me"))
        other = set(me.get("other_portals", []))
        assert {me["role"]} | other == {"owner", "buyer"}, me
        ok(s.post(f"{API}/auth/switch", json={"role": next(iter(other))}))
        now = ok(s.get(f"{API}/auth/me"))
        assert now["role"] in other
        assert s.post(f"{API}/auth/switch", json={"role": "director"}).status_code in (403, 404, 422)

    def test_an_invitation_can_be_taken_back(self):
        """Sent to a wrong address: the link stops working and the login is gone."""
        a, ls, email = admin(), make_lease(), f"wrong-{tag()}@example.com"
        sent = ok(a.post(f"{API}/leases/{ls['id']}/tenant-login", json={"email": email}))
        seen = ok(a.get(f"{API}/leases/{ls['id']}"))
        assert [(u["email"], u["invited"]) for u in seen["tenant_logins"]] == [(email, True)]
        ok(a.delete(f"{API}/customers/{seen['customer_id']}/logins/{sent['id']}"))
        assert not ok(a.get(f"{API}/leases/{ls['id']}"))["tenant_logins"]
        token = sent["activation_link"].split("token=")[1]
        assert visitor().post(f"{API}/auth/reset-password", json={"token": token, "password": "Wrong@12345"}).status_code == 400

    def test_links_sent_earlier_stop_working(self):
        a, email = admin(), f"links-{tag()}@example.com"
        c = ok(a.post(f"{API}/customers", json={"name": "TEST_Links", "phone": phone(), "types": ["buyer"]}))
        made = ok(a.post(f"{API}/customers/{c['id']}/logins", json={"type": "buyer", "email": email}))
        mine = f"{API}/customers/{c['id']}/logins/{made['id']}"
        links = [made["activation_link"], ok(a.post(f"{mine}/link"))["activation_link"]]
        used = [visitor().post(f"{API}/auth/reset-password", json={"token": x.split("token=")[1], "password": "Links@12345"}).status_code for x in reversed(links)]
        assert used == [200, 400], "the older link opened the login a second time"
        assert a.delete(mine).status_code == 409, "a login that is in use is switched off, not removed"
        ok(a.patch(mine, json={"active": False}))
        assert a.post(f"{mine}/link").status_code == a.post(f"{API}/users/{made['id']}/reset-link").status_code == 422, "no link for a login that is switched off"

    def test_owner_invite_and_staff_role_are_kept_apart(self):
        a, ow = admin(), make_owner()
        r = ok(a.post(f"{API}/owners/{ow['id']}/portal-invite", json={"email": f"owner_{tag()}@example.com"}))
        assert ok(a.get(f"{API}/owners/{ow['id']}"))["portal_users"]
        assert a.patch(f"{API}/users/{r['id']}", json={"role": "auditor"}).status_code == 422
        assert a.post(f"{API}/owners/{ow['id']}/portal-invite", json={"email": ADMIN[0]}).status_code in (409, 422), "a staff address can't become a customer login"


class TestMisuse:
    def test_operators_in_queries_are_only_text(self):
        a = admin()
        assert a.get(f"{API}/leads", params={"q": "(((("}).status_code == 200
        assert a.get(f"{API}/customers", params={"q": ".*"}).status_code == 200
        assert a.get(f"{API}/leads?q[$ne]=x").status_code == 200

    def test_a_form_sent_twice_is_saved_once(self):
        acc, once = login("accountant"), {"X-Once": key()}
        body = {"date": "2026-06-01", "category": "misc", "description": "TEST_ once", "amount": 10}
        assert acc.post(f"{API}/expenses", json={**body, "amount": -1}, headers=once).status_code == 422
        assert acc.post(f"{API}/expenses", json={**body, "date": day(3)}, headers=once).status_code == 422, "a refused form can be corrected and sent again"
        assert [acc.post(f"{API}/expenses", json=body, headers=once).status_code for _ in range(2)] == [200, 409]
