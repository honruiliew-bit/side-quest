"""The admin side: fees, the money each quest makes, reports decided by an admin, PayPal disputes, audit.

Runs with the default launch fees (6% + $0.50 booking fee, no host fee), unlike the other suites.
"""

import os
import sys
from pathlib import Path

DB = Path(__file__).parent / "test_admin.db"
if DB.exists():
    DB.unlink()
os.environ.update({
    "DATABASE_URL": f"sqlite:///{DB}",
    "PAYPAL_MODE": "mock",
    "DEMO_RESET_HOUR": "-1",  # never reset mid-test; test_admin covers the reset itself
    "ANTHROPIC_API_KEY": "",
    "DEMO_MODE": "1",
    "SEED_ON_START": "1",
    "SCHEDULER_SECONDS": "3600",
})
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        # Persona switching and demo controls need admin mode; these tests run with it on.
        c.headers["X-Admin-Key"] = c.post("/auth/admin").json()["admin_key"]
        yield c


def login(client, persona):
    return {"Authorization": f"Bearer {client.post('/auth/demo', json={'persona': persona}).json()['token']}"}


def locked_tour(client):
    qid = client.post("/demo/tour").json()["id"]
    hon = login(client, "hon")
    client.post(f"/demo/quests/{qid}/crowd", json={"count": 1}, headers=hon)
    d = client.post(f"/quests/{qid}/lock", headers=hon).json()
    assert d["status"] == "locked"
    return qid, hon, d


def test_booking_fee_is_inside_the_hold(client):
    hv = next(q for q in client.get("/quests").json() if q["line_code"] == "BM")
    # $358.00 split at 5 people, plus 6% ($21.48) and $0.50.
    assert hv["hold_cents"] == 35800 + 2148 + 50
    d = client.get(f"/quests/{hv['id']}").json()
    assert d["fee_bps"] == 600 and d["fee_fixed_cents"] == 50
    assert d["price_table"][0]["cents"] == hv["hold_cents"]


def test_only_admins_see_the_admin_api(client):
    assert client.get("/admin/overview", headers=login(client, "hon")).status_code == 403
    assert client.get("/admin/overview").status_code == 401
    kai = login(client, "kai")
    assert client.get("/admin/overview", headers=kai).status_code == 200
    personas = client.get("/personas").json()
    assert [p for p in personas if p["is_admin"]] == [p for p in personas if p["persona"] == "kai"]


def test_lock_records_the_fee_and_paypals_cut(client):
    qid, hon, d = locked_tour(client)
    charged = [s["member"] for s in d["seats"] if s["member"]]
    assert all(m["charged_cents"] == 8636 for m in charged)
    pay = client.get("/admin/payments?include_tours=true", headers=login(client, "kai")).json()
    charges = [p for p in pay if p["quest"]["id"] == qid and p["kind"] == "charge"]
    # Estimated at PayPal's US rate in mock mode: 3.49% of $86.36 rounded up, plus $0.49.
    assert charges and all(c["fee_cents"] == 302 + 49 and c["fee_source"] == "estimate" for c in charges)


def test_admin_decides_a_report_and_the_payout_follows_the_books(client):
    qid, hon, _ = locked_tour(client)
    # Honrui paid for a seat too, but a host can't report their own quest.
    assert client.post(f"/quests/{qid}/problem", json={"reason": "Mine"}, headers=hon).status_code == 403
    maya = login(client, "maya")
    d = client.post(f"/quests/{qid}/problem", json={"reason": "Lunch stop was closed"}, headers=maya).json()
    case = d["cases"][0]
    assert case["status"] == "open" and case["mine"] is True  # Jessie is looking at their own report
    assert d["payout"]["paused_reason"].startswith("Jessie")
    # Reporting twice is refused, and only the reporter can withdraw.
    assert client.post(f"/quests/{qid}/problem", json={"reason": "again"}, headers=maya).status_code == 409
    assert client.post(f"/cases/{case['id']}/withdraw", headers=hon).status_code == 403
    client.post(f"/cases/{case['id']}/respond", json={"text": "The cafe closed early, sorry"}, headers=hon)

    kai = login(client, "kai")
    review = client.post(f"/admin/cases/{case['id']}/review", headers=kai).json()
    assert review["ai_review"]["source"] == "offline" and review["ai_review"]["decision"]
    # Can't refund more than Jessie paid.
    too_much = client.post(f"/admin/cases/{case['id']}/resolve", headers=kai,
                           json={"decision": "refund_reporter", "refund_cents_each": 9000, "note": "x" * 5})
    assert too_much.status_code == 400
    r = client.post(f"/admin/cases/{case['id']}/resolve", headers=kai, json={
        "decision": "refund_reporter", "refund_cents_each": 1000, "note": "Lunch was part of the plan.", "pay_now": True})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "resolved" and out["quest"]["status"] == "completed"
    m = out["money"]
    # 5 x $86.36 charged, $10 back to Jessie, Sidequest keeps 5 x $5.36. The host gets the rest.
    assert m["gross_cents"] == 5 * 8636 and m["refunded_cents"] == 1000
    assert m["booking_fees_cents"] == 5 * 536
    assert m["paid_out_cents"] == m["host_due_cents"] == 5 * 8636 - 1000 - 5 * 536
    assert m["escrow_cents"] == 0 and m["owed_back_cents"] == 0
    log = client.get("/admin/audit", headers=kai).json()
    assert {"case_opened", "host_reply", "case_review", "case_resolved", "payout_released"} <= {a["action"] for a in log}


def test_full_refund_gives_the_fee_back_and_pays_nothing_out(client):
    qid, hon, _ = locked_tour(client)
    d = client.post(f"/quests/{qid}/problem", json={"reason": "The van never came"}, headers=login(client, "dev")).json()
    kai = login(client, "kai")
    out = client.post(f"/admin/cases/{d['cases'][0]['id']}/resolve", headers=kai, json={
        "decision": "refund_everyone", "refund_cents_each": 8636, "note": "The trip didn't happen.", "pay_now": True}).json()
    m = out["money"]
    assert m["refunded_cents"] == m["gross_cents"] and m["booking_fees_cents"] == 0
    assert m["paid_out_cents"] == 0 and out["quest"]["status"] == "completed"
    # Sidequest still paid PayPal's fixed fee on each capture, so the trip lost money.
    assert m["net_revenue_cents"] < 0


def test_paypal_dispute_webhook_opens_a_case_and_admin_accepts_the_claim(client):
    qid, hon, d = locked_tour(client)
    assert all(s["member"]["capture_id"] is None for s in d["seats"] if s["member"])  # not shown to the host
    d = client.get(f"/quests/{qid}", headers=login(client, "kai")).json()
    priya = next(s["member"] for s in d["seats"] if s["member"] and s["member"]["user"]["name"] == "Xiaoyu")
    event = {"id": "WH-DISPUTE-1", "event_type": "CUSTOMER.DISPUTE.CREATED", "resource": {
        "dispute_id": "PP-D-TEST1", "reason": "MERCHANDISE_OR_SERVICE_NOT_RECEIVED", "status": "OPEN",
        "dispute_amount": {"currency_code": "USD", "value": "86.36"},
        "disputed_transactions": [{"seller_transaction_id": priya["capture_id"]}]}}
    assert client.post("/webhooks/paypal", json=event).json()["status"].startswith("case")
    q = client.get(f"/quests/{qid}").json()
    case = q["cases"][0]
    assert case["source"] == "paypal" and q["payout"]["paused_reason"]
    kai = login(client, "kai")
    out = client.post(f"/admin/cases/{case['id']}/resolve", headers=kai,
                      json={"decision": "accept_claim", "note": "Xiaoyu couldn't board. Accepting on PayPal."}).json()
    assert out["status"] == "resolved" and out["paypal_status"] == "RESOLVED"
    q = client.get(f"/quests/{qid}", headers=kai).json()
    assert not q["payout"]["paused_reason"]
    assert any(e["kind"] == "refund" and e["ref"] == "PP-D-TEST1" for e in q["ledger"])


def test_fee_changes_apply_to_new_quests_only_and_are_logged(client):
    kai = login(client, "kai")
    hv = next(q for q in client.get("/quests").json() if q["line_code"] == "BM")
    assert client.post("/admin/fees", headers=kai, json={
        "booking_bps": 800, "booking_fixed_cents": 0, "host_bps": 100, "reason": ""}).status_code == 422
    out = client.post("/admin/fees", headers=kai, json={
        "booking_bps": 800, "booking_fixed_cents": 0, "host_bps": 100, "reason": "Testing a higher fee"}).json()
    assert out["current"]["booking_bps"] == 800 and len(out["history"]) == 3
    assert client.get("/quests").json()[0]["hold_cents"] is not None
    assert next(q for q in client.get("/quests").json() if q["id"] == hv["id"])["hold_cents"] == hv["hold_cents"]
    hon = login(client, "hon")
    draft = client.post("/quests/draft", json={"prompt": "cabin weekend upstate"}, headers=hon).json()
    new = client.post("/quests", json=draft, headers=hon).json()
    d = client.get(f"/quests/{new['id']}").json()
    assert d["fee_bps"] == 800 and d["fee_fixed_cents"] == 0
    tour = client.get(f"/quests/{client.post('/demo/tour').json()['id']}").json()
    assert (tour["fee_bps"], tour["fee_fixed_cents"]) == (600, 50)
    preview = client.post("/admin/fees/preview", headers=kai, json={
        "booking_bps": 600, "booking_fixed_cents": 50, "host_bps": 0, "base_cents": 10000, "people": 5}).json()
    assert preview["price_cents"] == 10650 and preview["host_gets_cents"] == 10000
    assert preview["sidequest_net_cents"] == 650 - (372 + 49) - 5
    assert any(a["action"] == "fee_change" for a in client.get("/admin/audit", headers=kai).json())


def test_seeded_admin_data_and_audit_tools(client):
    kai = login(client, "kai")
    cases = client.get("/admin/cases", headers=kai).json()
    seeded = {c["quest"]["code"][:2]: c for c in cases}
    assert seeded["JB"]["status"] == "open" and seeded["JB"]["host_response"]
    assert seeded["SK"]["source"] == "paypal" and seeded["SK"]["quest"]["status"] == "completed"
    assert seeded["PH"]["status"] == "resolved"
    detail = client.get(f"/admin/cases/{seeded['JB']['id']}", headers=kai).json()
    assert detail["chat"] and detail["members"] and detail["money"]["escrow_cents"] > 0
    ov = client.get("/admin/overview", headers=kai).json()
    assert ov["totals"]["booking_fees_cents"] > 0 and ov["open_cases"] >= 2
    mt = next(q for q in ov["quests"] if q["code"].startswith("TG"))
    # Invoices paid after the trip were passed on to the host, so nothing is left sitting with Sidequest.
    assert mt["invoices_collected_cents"] > 0 and mt["escrow_cents"] == 0
    rec = client.post("/admin/reconcile", headers=kai).json()
    assert rec["checked"] == 0 and rec["simulated"] > 0
    st = client.get("/admin/statement", headers=kai).json()
    assert st["ok"] is False and "mock" in st["error"]
    assert client.post("/admin/disputes/sync", headers=kai).status_code == 409


def test_claude_review_is_cleaned_whatever_shape_it_comes_back_in():
    from app.agent.mediator import clean

    r = clean({"summary": "s", "facts": '["Jaden paid $76.82", "Wind advisory"]', "missing": "No receipt\n- No photo",
               "decision": "refund", "refund_cents_each": "99999", "reasoning": "r"}, 7682)
    assert r["facts"] == ["Jaden paid $76.82", "Wind advisory"] and r["missing"] == ["No receipt", "No photo"]
    assert r["decision"] == "need_more_info" and r["refund_cents"] == 7682
    assert clean({"summary": "s"}, 100)["facts"] == [] and clean(None, 100) is None
    old = clean({"decision": "refund_everyone", "refund_cents_each": 2000}, 7682, people=5)
    assert old["decision"] == "split_refund" and old["refund_cents"] == 10000


def test_split_a_credit_across_everyone_who_went(client):
    qid, hon, _ = locked_tour(client)
    d = client.post(f"/quests/{qid}/problem", json={"reason": "Only an hour on the water"}, headers=login(client, "maya")).json()
    case = d["cases"][0]
    client.post(f"/cases/{case['id']}/respond", headers=hon,
                json={"text": "The outfitter refunded me $100 for the missed hour. Happy to pass it on."})
    kai = login(client, "kai")
    review = client.post(f"/admin/cases/{case['id']}/review", headers=kai).json()["ai_review"]
    assert review["decision"] == "split_refund" and review["refund_cents"] == 10000
    out = client.post(f"/admin/cases/{case['id']}/resolve", headers=kai, json={
        "decision": "split_refund", "refund_total_cents": 10000, "note": "Passing on the outfitter's refund.",
        "pay_now": True}).json()
    assert out["status"] == "resolved" and out["refund_cents_each"] == 2000
    refunds = [e for e in out["ledger"] if e["kind"] == "refund"]
    # Four members get $20 each. Honrui is the host, so their $20 share stays in their payout instead.
    assert len(refunds) == 4 and all(e["cents"] == 2000 for e in refunds)
    assert all(e["user"]["name"] != "Honrui" for e in refunds)
    m = out["money"]
    # Runs after the fee-change test, so read the quest's own fees from the books.
    assert m["refunded_cents"] == 8000
    assert m["paid_out_cents"] == m["gross_cents"] - 8000 - m["booking_fees_cents"] - m["host_fee_cents"]


def test_paypal_order_itemizes_the_booking_fee():
    from app.paypal.gateway import purchase_unit

    unit = purchase_unit(8636, "USD", "m_1", "HV-0417 hold", [("Trip share", 8100), ("Sidequest booking fee", 536)])
    assert [i["name"] for i in unit["items"]] == ["Trip share", "Sidequest booking fee"]
    assert unit["amount"]["breakdown"]["item_total"]["value"] == "86.36"
    # Lines that don't add up to the total are left off rather than sent to PayPal and rejected.
    assert "items" not in purchase_unit(8636, "USD", "m_1", "x", [("Trip share", 8100)])


def test_ask_claude_is_rate_limited(client):
    kai = login(client, "kai")
    open_case = next(c for c in client.get("/admin/cases", headers=kai).json() if c["status"] == "open")
    codes = [client.post(f"/admin/cases/{open_case['id']}/review", headers=kai).status_code for _ in range(6)]
    assert 429 in codes and codes[0] == 200


def test_admin_can_ask_both_sides_privately(client):
    kai = login(client, "kai")
    c = next(x for x in client.get("/admin/cases", headers=kai).json() if x["source"] == "paypal" and x["status"] == "open")
    d = client.post(f"/admin/cases/{c['id']}/messages", headers=kai,
                    json={"body": "Were the closed trails in the plan you shared?", "to": "host"}).json()
    assert d["waiting_on"] == ["host"] and d["messages"][-1]["role"] == "admin"
    host = c["quest"]["host"]["persona"]
    # The host sees the question on the quest page and on My money. Other members don't see the thread.
    me = client.get("/me", headers=login(client, host)).json()
    assert any(qq["case_id"] == c["id"] for qq in me["questions"])
    q = client.get(f"/quests/{c['quest']['id']}", headers=login(client, host)).json()
    thread = next(x for x in q["cases"] if x["id"] == c["id"])
    assert thread["my_role"] == "host" and thread["messages"]
    outsider = client.get(f"/quests/{c['quest']['id']}", headers=login(client, "maya")).json()
    assert all(not x["messages"] for x in outsider["cases"])
    assert client.post(f"/cases/{c['id']}/messages", headers=login(client, "maya"), json={"body": "me too"}).status_code == 403
    client.post(f"/cases/{c['id']}/messages", headers=login(client, host), json={"body": "Yes, it was in the itinerary."})
    d = client.get(f"/admin/cases/{c['id']}", headers=kai).json()
    assert d["waiting_on"] == [] and d["messages"][-1]["role"] == "host" and d["host_response"]


def test_nightly_demo_reset(client, monkeypatch):
    """Runs last: it wipes and reseeds the demo data."""
    from dataclasses import replace
    from datetime import datetime, timezone

    from app import demo

    kai = login(client, "kai")
    client.post("/admin/fees", headers=kai, json={"booking_bps": 2000, "booking_fixed_cents": 500, "host_bps": 2000,
                                                   "reason": "A judge playing with the fees"})
    four_am = datetime(2026, 10, 10, 8, 5, tzinfo=timezone.utc)  # 4:05 am in New York
    monkeypatch.setattr(demo, "settings", replace(demo.settings, demo_reset_hour=4))
    assert not demo.due(datetime(2026, 10, 10, 15, 0, tzinfo=timezone.utc))  # wrong hour
    assert demo.due(four_am)
    monkeypatch.setattr(demo, "utcnow", lambda: four_am)
    assert demo.maybe_reset() is True
    assert demo.maybe_reset() is False  # once a night
    fees = client.get("/admin/fees", headers=login(client, "kai")).json()
    assert fees["current"]["booking_bps"] == 600
    assert client.get("/config").json()["demo_reset"] == "4:00 am ET"  # shown on the admin page


def test_sample_data_version_and_thanksgiving_price():
    from app.db import session_scope
    from app.models import AuditLog, Quest
    from app.seed import SEED_ACTION, sample_data_outdated

    with session_scope() as db:
        assert sample_data_outdated(db) is False  # just seeded at the current version
        tg = db.query(Quest).filter(Quest.line_code == "TG").first()
        charged = [m for m in tg.memberships if m.status == "charged"]
        assert len(charged) == 6 and {m.charged_cents for m in charged} == {3523}
        assert "Honrui" in {m.user.name for m in charged} and "Sam" not in {m.user.name for m in charged}
        for a in db.query(AuditLog).filter(AuditLog.action == SEED_ACTION):
            a.detail = {"version": 1}
        db.flush()
        assert sample_data_outdated(db) is True
        db.rollback()


def test_sample_plans_cover_every_outcome():
    from collections import Counter

    from app.db import session_scope
    from app.models import Quest

    with session_scope() as db:
        plans = [q for q in db.query(Quest).all() if not q.tour and q.line_code != "JB"]
        assert len(plans) == 15 and all(q.is_seed for q in plans)
        assert "Hack Princeton" not in {q.title for q in plans}
        status = Counter("upcoming" if q.status in {"open", "on"} else q.status for q in plans)
        assert status == {"completed": 8, "cancelled": 4, "upcoming": 3}
        for q in plans:
            assert 3 <= len(q.memberships) <= q.max_people
            if q.status == "cancelled":
                assert len(q.memberships) < q.min_people
                assert {m.status for m in q.memberships} == {"released"} and not any(m.charged_cents for m in q.memberships)
            if q.status == "completed":
                assert all(m.status == "charged" and m.charged_cents <= m.hold_cents for m in q.memberships)
        assert sum(1 for q in plans for m in q.memberships if m.invited_by) >= 5
        hosts = Counter(q.host.name for q in plans)
        assert all(hosts[name] <= 2 for name in ("Glenn", "Jessie", "Honrui"))
        # The team shows up in exactly one plan each.
        team = Counter(m.user.name for q in db.query(Quest).filter(Quest.tour.isnot(True)) for m in q.memberships
                       if m.user.name in {"Glenn", "Jessie", "Honrui"})
        assert team == {"Glenn": 1, "Jessie": 1, "Honrui": 1}
