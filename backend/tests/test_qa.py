"""Regression tests for the QA pass: races, closed quests, resets, limits, migrations."""

import os
import sqlite3
import sys
import threading
from pathlib import Path

DB = Path(__file__).parent / "test_qa.db"
if DB.exists():
    DB.unlink()
# An "old" database without the newest column, to prove startup upgrades it in place.
con = sqlite3.connect(DB)
con.execute("CREATE TABLE quests (id VARCHAR(40) PRIMARY KEY, number INTEGER, title VARCHAR(160), summary TEXT, "
            "area VARCHAR(80), line_code VARCHAR(4), from_label VARCHAR(80), to_label VARCHAR(80), meet_point VARCHAR(200), "
            "starts_at DATETIME, ends_at DATETIME, join_by DATETIME, tz VARCHAR(40), min_people INTEGER, max_people INTEGER, "
            "currency VARCHAR(3), fee_bps INTEGER, cost_lines JSON, itinerary JSON, status VARCHAR(16), host_id VARCHAR(40), "
            "tipped_at DATETIME, locked_at DATETIME, completed_at DATETIME, cancelled_at DATETIME, created_at DATETIME)")
con.commit()
con.close()

os.environ.update({
    "DATABASE_URL": f"sqlite:///{DB}",
    "PAYPAL_MODE": "mock",
    "DEMO_RESET_HOUR": "-1",  # never reset mid-test; test_admin covers the reset itself
    # Amounts in these tests are the bare split. Fees have their own tests in test_admin.py.
    "BOOKING_FEE_BPS": "0",
    "BOOKING_FEE_FIXED_CENTS": "0",
    "ANTHROPIC_API_KEY": "",
    "DEMO_MODE": "1",
    "SEED_ON_START": "1",
    "SCHEDULER_SECONDS": "3600",
    "CHAT_PER_MINUTE": "3",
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


def test_old_database_gets_new_column(client):
    cols = [r[1] for r in sqlite3.connect(DB).execute("PRAGMA table_info(quests)")]
    assert "tour" in cols


def test_tour_creates_private_copy(client):
    a = client.post("/demo/tour").json()["id"]
    b = client.post("/demo/tour").json()["id"]
    assert a != b
    q = client.get(f"/quests/{a}").json()
    assert q["tour"] is True and q["headcount"] == 4 and q["status"] == "open"


def test_two_people_racing_for_the_last_seat(client):
    qid = client.post("/demo/tour").json()["id"]
    hon = login(client, "hon")
    client.post(f"/demo/quests/{qid}/crowd", json={"count": 2}, headers=hon)  # 6 of 7 seats
    racers = []
    for persona in ("sam", "jules"):
        h = login(client, persona)
        racers.append((h, client.post(f"/quests/{qid}/holds", headers=h).json()))
    results = []

    def confirm(h, hold):
        results.append(client.post(f"/holds/{hold['membership_id']}/confirm", json={"order_id": hold["order_id"]}, headers=h))

    threads = [threading.Thread(target=confirm, args=r) for r in racers]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert all(r.status_code == 200 for r in results)
    q = client.get(f"/quests/{qid}").json()
    seats = [s["member"]["seat"] for s in q["seats"] if s["member"]]
    assert len(seats) == 7 and len(set(seats)) == 7
    assert len(q["standby"]) == 1


def test_hold_is_not_placed_on_a_closed_quest(client):
    qid = client.post("/demo/tour").json()["id"]
    leo = login(client, "leo")
    hold = client.post(f"/quests/{qid}/holds", headers=leo).json()
    hon = login(client, "hon")
    client.post(f"/demo/quests/{qid}/deadline", headers=hon)  # 4 of 5: the quest is cancelled
    r = client.post(f"/holds/{hold['membership_id']}/confirm", json={"order_id": hold["order_id"]}, headers=leo)
    assert r.status_code == 409
    q = client.get(f"/quests/{qid}").json()
    assert q["status"] == "cancelled"
    assert not any(e["kind"] == "hold" and e["user"]["name"] == "Glenn" for e in q["ledger"])


def test_session_survives_demo_reset(client):
    leo = login(client, "leo")
    assert client.get("/me", headers=leo).status_code == 200
    client.post("/demo/reset")
    assert client.get("/me", headers=leo).status_code == 200


def test_deadline_must_fit_in_paypal_hold_window(client):
    hon = login(client, "hon")
    draft = client.post("/quests/draft", json={"prompt": "cabin weekend upstate"}, headers=hon).json()
    draft["date"] = "2027-03-01"
    r = client.post("/quests", json=draft, headers=hon)
    assert r.status_code == 422 and "29 days" in r.json()["detail"]


def test_chat_is_rate_limited(client):
    qid = client.post("/demo/tour").json()["id"]
    maya = login(client, "maya")
    codes = [client.post(f"/quests/{qid}/chat", json={"text": "who's going?"}, headers=maya).status_code for _ in range(4)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429


def test_agent_nudges_once_when_short_near_deadline(client):
    from datetime import timedelta

    from app.db import session_scope
    from app.engine import tick
    from app.models import Quest, utcnow

    qid = client.post("/demo/tour").json()["id"]
    with session_scope() as db:
        db.get(Quest, qid).join_by = utcnow() + timedelta(hours=5)
    with session_scope() as db:
        tick(db)
        tick(db)
    q = client.get(f"/quests/{qid}").json()
    nudges = [m for m in q["messages"] if m["role"] == "agent" and m["body"].startswith("Heads up")]
    assert len(nudges) == 1 and "1 more person" in nudges[0]["body"]


def _locked_tour(client):
    qid = client.post("/demo/tour").json()["id"]
    hon = login(client, "hon")
    client.post(f"/demo/quests/{qid}/crowd", json={"count": 1}, headers=hon)
    assert client.post(f"/quests/{qid}/lock", headers=hon).json()["status"] == "locked"
    return qid, hon


def test_payout_releases_itself_after_the_trip_unless_paused(client):
    from datetime import timedelta

    from app.db import session_scope
    from app.engine import tick
    from app.models import Quest, utcnow

    qid, hon = _locked_tour(client)
    # A member who paid reports a problem. That pauses the payout.
    maya = login(client, "maya")
    d = client.post(f"/quests/{qid}/problem", json={"reason": "The van never showed up"}, headers=maya).json()
    assert d["payout"]["paused_reason"].startswith("Jessie")
    # Someone who didn't pay can't pause it.
    assert client.post(f"/quests/{qid}/problem", json={"reason": "spite"}, headers=login(client, "noor")).status_code == 403
    with session_scope() as db:
        q = db.get(Quest, qid)
        q.starts_at = utcnow() - timedelta(days=3)
        q.ends_at = utcnow() - timedelta(days=2)
    with session_scope() as db:
        tick(db)
    assert client.get(f"/quests/{qid}").json()["status"] == "locked"  # paused, not paid
    case = d["cases"][0]
    # The host can reply but can't close it. Only a Sidequest admin decides.
    assert client.post(f"/cases/{case['id']}/respond", json={"text": "The van was 20 minutes late"}, headers=hon).status_code == 200
    assert client.post(f"/admin/cases/{case['id']}/resolve", headers=hon,
                       json={"decision": "release", "note": "ok"}).status_code == 403
    kai = login(client, "kai")
    r = client.post(f"/admin/cases/{case['id']}/resolve", headers=kai,
                    json={"decision": "release", "note": "Late van, but the trip ran."})
    assert r.status_code == 200 and r.json()["status"] == "resolved"
    with session_scope() as db:
        tick(db)
    d = client.get(f"/quests/{qid}").json()
    assert d["status"] == "completed"
    assert any(e["kind"] == "payout" for e in d["ledger"])


def test_receipts_drive_the_settle_up(client):
    import base64
    import io

    qid, hon = _locked_tour(client)
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"fake receipt one").decode()
    # The AI is off in this suite, so the host gives the total and the receipt is labelled unverified.
    r = client.post(f"/quests/{qid}/receipts", headers=hon,
                    json={"filename": "gas.png", "media_type": "image/png", "data_base64": png, "total_cents": 9500})
    assert r.status_code == 200, r.text
    assert r.json()["receipt"]["status"] == "unverified"
    dupe = client.post(f"/quests/{qid}/receipts", headers=hon,
                       json={"filename": "gas.png", "media_type": "image/png", "data_base64": png, "total_cents": 9500})
    assert dupe.status_code == 409
    # Only the host can add receipts.
    assert client.post(f"/quests/{qid}/receipts", headers=login(client, "maya"),
                       json={"filename": "x.png", "media_type": "image/png", "data_base64": png}).status_code == 403
    d = client.post(f"/quests/{qid}/settle", json={}, headers=hon).json()
    p = [x for x in d["proposals"] if x["status"] == "pending"][0]
    assert p["evidence"] and p["evidence"][0]["total_cents"] == 9500
    assert "receipt" in p["rationale"]
    img = client.get(f"/receipts/{p['evidence'][0]['id']}/image")
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"


def test_books_show_hosts_everything_and_members_only_their_own(client):
    host = client.get("/me/ledger", headers=login(client, "dev")).json()  # Jerome hosts Blue Mountain
    hv = [r for r in host if r["quest"]["line_code"] == "BM" and not r["quest"]["tour"]]
    assert hv and all(r["quest"]["role"] == "host" for r in hv)
    assert len({r["user"]["id"] for r in hv if r["user"]}) > 1  # the host sees every traveler's holds

    member_headers = login(client, "maya")
    member_id = client.get("/me", headers=member_headers).json()["user"]["id"]
    member = client.get("/me/ledger", headers=member_headers).json()
    assert member, "Jessie joined seeded quests, so they have entries"
    assert all(r["user"]["id"] == member_id for r in member if r["quest"]["role"] == "member")
    assert client.get("/me/ledger").status_code == 401


def test_host_desk_tracks_who_still_owes(client):
    xiaoyu = login(client, "priya")
    books = client.get("/me/books", headers=xiaoyu).json()
    assert books["hosting"] is True
    assert "Thanksgiving dinner" in {q["title"] for q in books["quests"]}
    open_dues = [d for d in books["dues"] if d["status"] == "Open"]
    assert {d["person"] for d in open_dues} == {"Karthik", "Honrui"}
    assert all(d["source"] == "Simulated" for d in books["dues"])
    assert any(r["event"] == "Invoice paid" for r in books["ledger"])

    # Members only see their own invoices.
    theo = client.get("/me/books", headers=login(client, "theo")).json()
    assert {d["person"] for d in theo["dues"]} == {"Karthik"}

    theo_due = next(d for d in open_dues if d["person"] == "Karthik")
    note = {"subject": "Thanksgiving groceries", "note": "Hey Karthik, just a heads-up on the $11 for groceries."}
    assert client.post(f"/invoices/{theo_due['id']}/remind", json=note, headers=login(client, "theo")).status_code == 403
    r = client.post(f"/invoices/{theo_due['id']}/remind", json=note, headers=xiaoyu)
    assert r.status_code == 200 and r.json()["reminders"] == 1
    again = client.post(f"/invoices/{theo_due['id']}/remind", json=note, headers=xiaoyu)
    assert again.status_code == 400 and "12 hours" in again.json()["detail"]

    # Honrui has been reminded twice already, and can still get another nudge.
    books = client.get("/me/books", headers=xiaoyu).json()
    hon_due = next(d for d in books["dues"] if d["status"] == "Open" and d["person"] == "Honrui")
    assert hon_due["reminders"] == 2 and hon_due["can_remind"] is True


def test_invoice_paid_webhook_and_studio_proxy(client):
    from app.db import session_scope
    from app.models import Invoice, Quest

    hon = login(client, "priya")  # Xiaoyu hosted Thanksgiving dinner
    with session_scope() as db:
        q = db.query(Quest).filter(Quest.line_code == "TG").first()
        q_id = q.id
        sam = next(m for m in q.memberships if m.user.persona == "hon")
        inv = Invoice(quest_id=q.id, user_id=sam.user_id, membership_id=sam.id, paypal_id="INV2-TEST-PAID-0001",
                      cents=1100, item="test")
        db.add(inv)
        from app import engine
        engine.log(db, q, "invoice", 1100, membership=sam, ref=inv.paypal_id, provider="toolkit")
    event = {"id": "WH-INV-1", "event_type": "INVOICING.INVOICE.PAID",
             "resource": {"invoice": {"id": "INV2-TEST-PAID-0001", "status": "PAID"}}}
    assert client.post("/webhooks/paypal", json=event).json()["status"] == "paid"
    assert client.post("/webhooks/paypal", json=event).json()["status"] == "duplicate"
    books = client.get("/me/books", headers=hon).json()
    paid = [r for r in books["ledger"] if r["quest_id"] == q_id and r["person"] == "Honrui" and r["event"] == "Invoice paid"
            and r["confirmed"] == "Yes"]
    assert len(paid) == 1 and "paypal_id" not in paid[0]  # hosts see the event, not PayPal's id

    # With no Anthropic key the proxy answers in plain words instead of failing.
    r = client.post("/studio/llm", headers=hon, json={"messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 200 and "off" in r.json()["content"][0]["text"]
    assert client.post("/studio/llm", json={"messages": [{"role": "user", "content": "hi"}]}).status_code == 401


def test_settle_up_runs_on_render_workflows_and_falls_back_safely(client, monkeypatch):
    from app import render_workflows

    calls = []

    def fake_settle_up(jobs):
        calls.append(jobs)
        # Every job carries a deterministic invoice number, so retries can't double-bill.
        assert all(j["number"].startswith("SQ-") and len(j["number"]) <= 25 for j in jobs)
        return [{"key": j["key"], "invoice_id": f"INV2-WF-{i}", "status": "SENT"} for i, j in enumerate(jobs)], "trn-abc123"

    monkeypatch.setattr(render_workflows, "enabled", lambda: True)
    monkeypatch.setattr(render_workflows, "settle_up", fake_settle_up)
    qid, hon = _locked_tour(client)
    d = client.post(f"/quests/{qid}/settle", json={"actual_shared_cents": 30000}, headers=hon).json()
    p = [x for x in d["proposals"] if x["status"] == "pending"][0]
    d = client.post(f"/proposals/{p['id']}/decide", json={"approve": True}, headers=hon).json()
    notes = [e["note"] for e in d["ledger"] if e["kind"] == "invoice"]
    assert calls and notes and all("Render Workflows run trn-abc123" in n for n in notes)
    assert any("Render Workflows" in m["body"] for m in d["messages"])

    # If the workflow can't start, invoices still go out from the API.
    def not_started(jobs):
        raise render_workflows.NotStarted("bad key")

    monkeypatch.setattr(render_workflows, "settle_up", not_started)
    qid, hon = _locked_tour(client)
    d = client.post(f"/quests/{qid}/settle", json={"actual_shared_cents": 30000}, headers=hon).json()
    p = [x for x in d["proposals"] if x["status"] == "pending"][0]
    d = client.post(f"/proposals/{p['id']}/decide", json={"approve": True}, headers=hon).json()
    assert all("Sent from the API" in e["note"] for e in d["ledger"] if e["kind"] == "invoice")

    # If it started but is slow, never resend: the proposal stops and says why.
    def still_running(jobs):
        raise render_workflows.StillRunning("trn-slow")

    monkeypatch.setattr(render_workflows, "settle_up", still_running)
    qid, hon = _locked_tour(client)
    d = client.post(f"/quests/{qid}/settle", json={"actual_shared_cents": 30000}, headers=hon).json()
    p = [x for x in d["proposals"] if x["status"] == "pending"][0]
    r = client.post(f"/proposals/{p['id']}/decide", json={"approve": True}, headers=hon)
    assert r.status_code == 400 and "still sending" in r.json()["detail"]
    assert not [e for e in client.get(f"/quests/{qid}", headers=hon).json()["ledger"] if e["kind"] == "invoice"]


def test_tour_accepts_the_official_sample_receipt_but_real_quests_do_not(client):
    from app import engine
    from app.db import session_scope
    from app.models import Quest, User

    claude_says = {"is_receipt": False, "legible": True, "merchant": "Route 9 Fuel", "date": None, "total_usd": 95.0,
                   "category": "fuel", "cost_line": "Gas and tolls",
                   "concerns": ["Banner at top reads 'SAMPLE RECEIPT, SIDEQUEST DEMO'", "Footer states 'Not a real purchase.'"]}
    qid, _ = _locked_tour(client)
    with session_scope() as db:
        tour = db.get(Quest, qid)
        hon = db.get(User, tour.host_id)
        r = engine.add_receipt(db, tour, hon, "sample.png", "image/png", b"\x89PNGsample-tour", pre_read=(claude_says, None))
        assert r.status == "verified" and r.total_cents == 9500 and r.issues == []

        real = db.query(Quest).filter(Quest.line_code == "SK", Quest.tour.isnot(True)).first()
        host = db.get(User, real.host_id)
        r2 = engine.add_receipt(db, real, host, "sample.png", "image/png", b"\x89PNGsample-real", pre_read=(claude_says, None))
        assert r2.status == "rejected" and any("SAMPLE" in i for i in r2.issues)


def test_standby_can_turn_down_a_seat_and_the_host_gets_a_new_choice(client):
    qid = client.post("/demo/tour").json()["id"]
    hon = login(client, "hon")
    client.post(f"/demo/quests/{qid}/crowd", json={"count": 4}, headers=hon)  # 7 seats and one on standby
    d = client.post(f"/quests/{qid}/lock", headers=hon).json()
    standby = d["standby"][0]["user"]
    d = client.post(f"/quests/{qid}/leave", headers=login(client, "dev")).json()["quest"]
    swap = next(p for p in d["proposals"] if p["status"] == "pending")
    d = client.post(f"/proposals/{swap['id']}/decide", json={"approve": True}, headers=hon).json()
    assert d["payout"]["blocker"] and "standby" in d["payout"]["blocker"]
    d = client.post(f"/proposals/{swap['id']}/seat", json={"accept": False}, headers=login(client, standby["persona"])).json()
    assert next(p for p in d["proposals"] if p["id"] == swap["id"])["status"] == "declined"
    assert any(e["kind"] == "release" and e["user"]["name"] == standby["name"] for e in d["ledger"])
    # Nobody else is on standby, so the host now decides on a plain refund for Jerome.
    fresh = [p for p in d["proposals"] if p["status"] == "pending"]
    assert fresh and fresh[0]["title"] == "Refund Jerome"
    assert not any(e["kind"] == "refund" for e in d["ledger"])


def test_unanswered_seat_offer_lapses(client):
    from datetime import timedelta

    from app.db import session_scope
    from app.engine import tick
    from app.models import Proposal, utcnow

    qid = client.post("/demo/tour").json()["id"]
    hon = login(client, "hon")
    client.post(f"/demo/quests/{qid}/crowd", json={"count": 4}, headers=hon)
    client.post(f"/quests/{qid}/lock", headers=hon)
    d = client.post(f"/quests/{qid}/leave", headers=login(client, "dev")).json()["quest"]
    swap = next(p for p in d["proposals"] if p["status"] == "pending")
    client.post(f"/proposals/{swap['id']}/decide", json={"approve": True}, headers=hon)
    with session_scope() as db:
        db.get(Proposal, swap["id"]).decided_at = utcnow() - timedelta(hours=13)
    with session_scope() as db:
        tick(db)
    d = client.get(f"/quests/{qid}").json()
    assert next(p for p in d["proposals"] if p["id"] == swap["id"])["status"] == "declined"
    assert any("didn't confirm the seat in time" in m["body"] for m in d["messages"])


def test_member_can_pay_a_demo_invoice_but_nobody_else_can(client):
    sam = login(client, "hon")  # Honrui still owes for Thanksgiving dinner
    due = next(d for d in client.get("/me/books", headers=sam).json()["dues"] if d["status"] == "Open")
    assert client.post(f"/invoices/{due['id']}/pay-demo", headers=login(client, "sam")).status_code == 404
    assert client.post(f"/invoices/{due['id']}/pay-demo", headers=sam).status_code == 200
    after = next(d for d in client.get("/me/books", headers=sam).json()["dues"] if d["id"] == due["id"])
    assert after["status"] == "Paid"
    assert client.post(f"/invoices/{due['id']}/pay-demo", headers=sam).status_code == 409


def test_host_claims_back_what_a_receipt_proves_and_the_rest_waits(client):
    import base64

    qid, hon = _locked_tour(client)
    d = client.get(f"/quests/{qid}", headers=hon).json()
    assert d["payout"]["claim"]["cents"] == 0
    # Nothing to claim without a receipt, and only the host can claim.
    assert client.post(f"/quests/{qid}/claim", headers=hon).status_code == 400
    assert client.post(f"/quests/{qid}/claim", headers=login(client, "maya")).status_code == 403
    # Honrui rented the van for $200. The group only paid in $180 for it, so $180 comes back now.
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"van rental receipt").decode()
    r = client.post(f"/quests/{qid}/receipts", headers=hon, json={
        "filename": "van.png", "media_type": "image/png", "data_base64": png,
        "total_cents": 20000, "cost_line": "Minivan rental"})
    assert r.status_code == 200, r.text
    assert r.json()["quest"]["payout"]["claim"]["cents"] == 18000
    d = client.post(f"/quests/{qid}/claim", headers=hon).json()
    payouts = [e for e in d["ledger"] if e["kind"] == "payout"]
    assert len(payouts) == 1 and payouts[0]["cents"] == 18000
    assert d["status"] == "locked" and d["payout"]["claim"]["cents"] == 0
    assert any("paid back $180.00" in m["body"] for m in d["messages"])
    # Claiming twice pays nothing more.
    assert client.post(f"/quests/{qid}/claim", headers=hon).status_code == 400
    # After the trip the rest goes out, and the total never exceeds what the host is owed.
    d = client.post(f"/demo/quests/{qid}/payout", headers=hon).json()
    assert d["status"] == "completed"
    m = client.get(f"/quests/{qid}", headers=login(client, "kai")).json()
    paid = sum(e["cents"] for e in m["ledger"] if e["kind"] == "payout")
    assert len([e for e in m["ledger"] if e["kind"] == "payout"]) == 2
    from app.db import session_scope
    from app.fees import quest_money_db
    from app.models import Quest
    with session_scope() as db:
        money = quest_money_db(db, db.get(Quest, qid))
        assert paid == money.host_due_cents and money.escrow_cents == 0


def test_a_report_pauses_claims_and_real_quests_need_a_checked_receipt(client):
    import base64

    qid, hon = _locked_tour(client)
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"van receipt two").decode()
    client.post(f"/quests/{qid}/receipts", headers=hon, json={
        "filename": "van.png", "media_type": "image/png", "data_base64": png,
        "total_cents": 18000, "cost_line": "Minivan rental"})
    client.post(f"/quests/{qid}/problem", json={"reason": "The van was never booked"}, headers=login(client, "maya"))
    r = client.post(f"/quests/{qid}/claim", headers=hon)
    assert r.status_code == 409 and "report" in r.json()["detail"]

    # On a real quest, a receipt nobody could check waits for the normal payout after the trip.
    from app.db import session_scope
    from app.models import Quest
    with session_scope() as db:
        db.get(Quest, qid).tour = False
        db.get(Quest, qid).payout_paused_reason = None
    d = client.get(f"/quests/{qid}", headers=hon).json()
    assert d["payout"]["claim"]["cents"] == 0 and d["payout"]["claim"]["waiting"] == 1


def test_tour_claim_then_gas_receipt_still_settles_with_invoices(client):
    import base64

    qid, hon = _locked_tour(client)
    van = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"tour van").decode()
    client.post(f"/quests/{qid}/receipts", headers=hon, json={
        "filename": "van.png", "media_type": "image/png", "data_base64": van, "total_cents": 18000, "cost_line": "Minivan rental"})
    assert client.post(f"/quests/{qid}/claim", headers=hon).status_code == 200
    gas = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"tour gas").decode()
    client.post(f"/quests/{qid}/receipts", headers=hon, json={
        "filename": "gas.png", "media_type": "image/png", "data_base64": gas, "total_cents": 9500, "cost_line": "Gas and tolls"})
    d = client.post(f"/quests/{qid}/settle", json={}, headers=hon).json()
    p = [x for x in d["proposals"] if x["status"] == "pending"][0]
    # The van cost what was planned, so only the $35 of extra gas is invoiced.
    assert all(a["type"] == "invoice" for a in p["actions"])
    d = client.post(f"/proposals/{p['id']}/decide", json={"approve": True}, headers=hon).json()
    assert any(e["kind"] == "invoice" for e in d["ledger"])
    d = client.post(f"/demo/quests/{qid}/payout", headers=hon).json()
    assert d["status"] == "completed"


def test_switching_people_and_demo_controls_need_admin_mode(client):
    from fastapi.testclient import TestClient

    from main import app

    plain = TestClient(app)  # same server, no admin key
    assert plain.get("/config").json()["admin_mode_available"] is True
    assert plain.post("/auth/demo", json={"persona": "kai"}).status_code == 403
    assert plain.get("/personas").status_code == 403
    assert plain.post("/demo/tour").status_code == 403
    assert plain.post("/demo/reset").status_code == 403
    assert plain.post("/auth/demo", json={"persona": "kai"}, headers={"X-Admin-Key": "forged"}).status_code == 403
    # The sample people can't be claimed by typing their email, least of all Kai the admin.
    assert plain.post("/auth/register", json={"name": "Me", "email": "kai@sidequest.demo",
                                              "password": "letmein123"}).status_code == 403
    assert plain.post("/auth/login", json={"email": "kai@sidequest.demo", "password": "anything"}).status_code == 401
    me = plain.post("/auth/register", json={"name": "Real Person", "email": "real@example.com",
                                            "password": "hunter2hunter2"}).json()
    assert me["user"]["is_admin"] is False


def test_adventurer_browses_and_chats_but_needs_an_account_to_pay(client):
    from fastapi.testclient import TestClient

    from main import app

    plain = TestClient(app)
    g = plain.post("/auth/guest").json()
    assert g["user"]["name"] == "Adventurer" and g["user"]["is_guest"] is True
    guest = {"Authorization": f"Bearer {g['token']}"}
    assert plain.get("/me", headers=guest).status_code == 200
    assert plain.post("/quests/draft", json={"prompt": "kayaking next saturday"}, headers=guest).status_code == 200
    qid = client.post("/demo/tour").json()["id"]  # a fresh quest with seats left
    r = plain.post(f"/quests/{qid}/holds", headers=guest)
    assert r.status_code == 403 and "account" in r.json()["detail"]
    # Creating the account keeps the same person, now with a name.
    me = plain.post("/auth/register", json={"name": "Robin", "email": "robin@example.com", "password": "robin-pass-1"},
                    headers=guest).json()
    assert me["user"]["id"] == g["user"]["id"] and me["user"]["name"] == "Robin" and me["user"]["is_guest"] is False
    acct = {"Authorization": f"Bearer {me['token']}"}
    assert plain.post(f"/quests/{qid}/holds", headers=acct).status_code == 200
    assert plain.post("/auth/register", json={"name": "x", "email": f"{g['user']['id']}@guest.sidequest",
                                              "password": "whatever-123"}).status_code == 422


def test_accounts_use_email_and_password(client):
    from fastapi.testclient import TestClient

    from app.db import session_scope
    from app.models import User
    from main import app

    plain = TestClient(app)
    body = {"name": "Casey", "email": "Casey@Example.com", "password": "correct horse"}
    made = plain.post("/auth/register", json=body).json()
    with session_scope() as db:
        stored = db.get(User, made["user"]["id"]).password_hash
        assert stored.startswith("pbkdf2_sha256$") and "correct horse" not in stored

    # One account per email, whatever the capitals.
    again = plain.post("/auth/register", json={**body, "email": "casey@example.com", "name": "Other"})
    assert again.status_code == 409 and "Sign in" in again.json()["detail"]
    assert plain.post("/auth/register", json={**body, "email": "new@example.com", "password": "short"}).status_code == 422

    back = plain.post("/auth/login", json={"email": "casey@example.com ", "password": "correct horse"}).json()
    assert back["user"]["id"] == made["user"]["id"]
    wrong = plain.post("/auth/login", json={"email": "casey@example.com", "password": "wrong horse"})
    assert wrong.status_code == 401
    assert plain.post("/auth/login", json={"email": "nobody@example.com", "password": "x"}).status_code == 401
    for _ in range(8):
        plain.post("/auth/login", json={"email": "casey@example.com", "password": "wrong"})
    locked = plain.post("/auth/login", json={"email": "casey@example.com", "password": "correct horse"})
    assert locked.status_code == 429

    # Someone an AI agent signed up by email alone can set a password by creating the account.
    from app.auth import get_or_create_user
    with session_scope() as db:
        get_or_create_user(db, "Pat", "pat@example.com")
    claimed = plain.post("/auth/register", json={"name": "Pat", "email": "pat@example.com", "password": "pat-pass-99"})
    assert claimed.status_code == 200
    assert plain.post("/auth/login", json={"email": "pat@example.com", "password": "pat-pass-99"}).status_code == 200


def test_admin_toggle_is_refused_when_demo_mode_is_off(client, monkeypatch):
    from dataclasses import replace

    from app import auth

    monkeypatch.setattr(auth, "settings", replace(auth.settings, demo_mode=False))
    assert client.post("/auth/admin").status_code == 403
    # Even a key handed out earlier stops working once it's switched off.
    assert client.post("/auth/demo", json={"persona": "kai"}).status_code == 403
