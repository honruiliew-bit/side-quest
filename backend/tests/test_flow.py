"""End-to-end lifecycle in mock PayPal mode with the offline agent."""

import os
import sys
from pathlib import Path

DB = Path(__file__).parent / "test.db"
if DB.exists():
    DB.unlink()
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
    "CRON_SECRET": "tick",
})
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.pricing import price_cents  # noqa: E402
from main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        # Persona switching and demo controls need admin mode; these tests run with it on.
        c.headers["X-Admin-Key"] = c.post("/auth/admin").json()["admin_key"]
        yield c


def login(client, persona):
    r = client.post("/auth/demo", json={"persona": persona})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


SEEDED = {"BM": "BM-0417", "CB": "CB-0418", "NH": "NH-0419", "SK": "SK-0425"}


def quest_by_code(client, prefix):
    for q in client.get("/quests?status=all").json():
        if q["code"] == SEEDED[prefix]:
            return q
    raise AssertionError(prefix)


def test_pricing_only_goes_down():
    lines = [{"label": "Van", "cents": 24000, "split": "shared"}, {"label": "Entry", "cents": 3300, "split": "each"}]
    assert price_cents(lines, 5) == 8100
    assert price_cents(lines, 6) == 7300
    assert price_cents(lines, 7) == 6729
    assert price_cents(lines, 7) < price_cents(lines, 6) < price_cents(lines, 5)


def test_full_lifecycle(client):
    hv = quest_by_code(client, "BM")
    qid = hv["id"]
    assert hv["status"] == "open" and hv["headcount"] == 4 and hv["hold_cents"] == 35800

    # Glenn holds a spot through the PayPal flow: create order, approve, authorize.
    leo = login(client, "leo")
    r = client.post(f"/quests/{qid}/holds", headers=leo)
    assert r.status_code == 200, r.text
    hold = r.json()
    assert hold["hold_cents"] == 35800 and hold["approve_url"]
    looked = client.get(f"/paypal/orders/{hold['order_id']}").json()
    assert looked["membership"]["status"] == "pending"
    r = client.post(f"/holds/{hold['membership_id']}/confirm", json={"order_id": hold["order_id"]}, headers=leo)
    d = r.json()
    assert d["status"] == "on" and d["headcount"] == 5 and d["share_cents"] == 35800
    # Confirm is idempotent (redirect, JS SDK and webhook may all call it).
    assert client.post(f"/holds/{hold['membership_id']}/confirm", json={}, headers=leo).status_code == 200

    # Two more join, the share drops.
    host = login(client, "dev")  # Jerome hosts Blue Mountain
    d = client.post(f"/demo/quests/{qid}/crowd", json={"count": 2}, headers=host).json()
    assert d["headcount"] == 7 and d["share_cents"] == 32372

    # One more goes to standby.
    d = client.post(f"/demo/quests/{qid}/crowd", json={"count": 1}, headers=host).json()
    assert len(d["standby"]) == 1
    standby_name = d["standby"][0]["user"]["name"]

    # Only the host can lock.
    assert client.post(f"/quests/{qid}/lock", headers=leo).status_code == 403
    d = client.post(f"/quests/{qid}/lock", headers=host).json()
    assert d["status"] == "locked" and d["stage"] == 3
    charged = [s["member"] for s in d["seats"] if s["member"]]
    assert all(m["status"] == "charged" and m["charged_cents"] == 32372 for m in charged)
    assert all(m["charged_cents"] <= m["hold_cents"] for m in charged)
    assert d["money"]["charged_cents"] == 32372 * 7
    # Glenn drops out after lock through the agent. It becomes a swap proposal for the host.
    r = client.post(f"/quests/{qid}/chat", json={"text": "Sorry everyone, I can't make it anymore"}, headers=leo).json()
    assert "leave_quest" in r["reply"]["tools"]
    pending = [p for p in r["quest"]["proposals"] if p["status"] == "pending"]
    assert pending and pending[0]["title"] == f"Swap Glenn for {standby_name}"

    # Glenn can't approve their own refund.
    assert client.post(f"/proposals/{pending[0]['id']}/decide", json={"approve": True}, headers=leo).status_code == 403
    d = client.post(f"/proposals/{pending[0]['id']}/decide", json={"approve": True}, headers=host).json()
    # The host's yes isn't enough: the person on standby has to agree to pay before anything moves.
    assert [p for p in d["proposals"] if p["id"] == pending[0]["id"]][0]["status"] == "offered"
    assert d["money"]["refunded_cents"] == 0 and standby_name not in [s["member"]["user"]["name"] for s in d["seats"] if s["member"]]
    pid = pending[0]["id"]
    assert client.post(f"/proposals/{pid}/seat", json={"accept": True}, headers=host).status_code == 403
    d = client.post(f"/proposals/{pid}/seat", json={"accept": True}, headers=login(client, standby_name.lower())).json()
    assert [p for p in d["proposals"] if p["id"] == pid][0]["status"] == "executed"
    names = [s["member"]["user"]["name"] for s in d["seats"] if s["member"]]
    assert "Glenn" not in names and standby_name in names and len(names) == 7
    assert d["money"]["refunded_cents"] == 32372

    # Costs ran over by $35. Settle up becomes PayPal invoices through the Agent Toolkit.
    d = client.post(f"/quests/{qid}/settle", json={"actual_shared_cents": 63500}, headers=host).json()
    settle = [p for p in d["proposals"] if p["status"] == "pending"][0]
    assert all(a["type"] == "invoice" for a in settle["actions"]) and len(settle["actions"]) == 7
    d = client.post(f"/proposals/{settle['id']}/decide", json={"approve": True}, headers=host).json()
    assert sum(1 for e in d["ledger"] if e["kind"] == "invoice") == 7
    dues = [x for x in client.get("/me/books", headers=host).json()["dues"] if x["quest_id"] == qid]
    assert len(dues) == 7 and all(x["status"] == "Open" and x["can_remind"] for x in dues)

    # The host can't take the money before the trip. It releases on its own after the dispute window.
    early = client.post(f"/quests/{qid}/complete", headers=host)
    assert early.status_code == 409 and "on its own" in early.json()["detail"]
    d = client.post(f"/demo/quests/{qid}/payout", headers=host).json()
    assert d["status"] == "completed" and d["stage"] == 4
    payout = [e for e in d["ledger"] if e["kind"] == "payout"][0]
    assert payout["cents"] == 32372 * 7 - 32372 + 32372  # refund for Glenn, charge for the standby swap


def test_leave_before_lock_is_instant_and_promotes_standby(client):
    hon = login(client, "hon")
    draft = client.post("/quests/draft", json={"prompt": "kayak day for 8 people next weekend"}, headers=hon).json()
    draft.update(min_people=4, max_people=8)
    qid = client.post("/quests", json=draft, headers=hon).json()["id"]
    client.post(f"/demo/quests/{qid}/crowd", json={"count": 8}, headers=hon)
    d = client.post(f"/demo/quests/{qid}/crowd", json={"count": 1}, headers=hon).json()
    assert d["headcount"] == 8 and len(d["standby"]) == 1
    waiting = d["standby"][0]["user"]["name"]
    who = [s["member"]["user"]["persona"] for s in d["seats"] if s["member"]][0]
    r = client.post(f"/quests/{qid}/leave", headers=login(client, who)).json()
    assert r["result"]["done"] is True
    names = [s["member"]["user"]["name"] for s in r["quest"]["seats"] if s["member"]]
    assert waiting in names and len(r["quest"]["standby"]) == 0
    assert any(e["kind"] == "release" for e in r["quest"]["ledger"])


def test_deadline_without_enough_people_releases_everyone(client):
    hon = login(client, "hon")
    r = client.post("/quests/draft", json={"prompt": "hotpot night for 6 people this weekend"}, headers=hon)
    draft = r.json()
    assert draft["cost_lines"] and draft["source"] == "offline"
    draft["join_by_hours_before"] = 1
    r = client.post("/quests", json=draft, headers=hon)
    assert r.status_code == 200, r.text
    qid = r.json()["id"]
    client.post(f"/demo/quests/{qid}/crowd", json={"count": 2}, headers=hon)
    d = client.post(f"/demo/quests/{qid}/deadline", headers=hon).json()
    assert d["status"] == "cancelled"
    assert d["money"]["charged_cents"] == 0
    assert all(s["member"] is None for s in d["seats"])


def test_webhook_confirms_ledger(client):
    cb = quest_by_code(client, "CB")
    # PayPal ids are staff only: a guest or member sees the event but not the id.
    assert all(e["ref"] is None for e in client.get(f"/quests/{cb['id']}").json()["ledger"])
    d = client.get(f"/quests/{cb['id']}", headers=login(client, "kai")).json()
    entry = [e for e in d["ledger"] if e["kind"] == "hold"][0]
    event = {"id": "WH-1", "event_type": "PAYMENT.AUTHORIZATION.CREATED", "resource": {"id": entry["ref"]}}
    assert client.post("/webhooks/paypal", json=event).json()["status"] == "confirmed"
    assert client.post("/webhooks/paypal", json=event).json()["status"] == "duplicate"
    d = client.get(f"/quests/{cb['id']}").json()
    assert [e for e in d["ledger"] if e["id"] == entry["id"]][0]["confirmed"] is True


def test_approved_order_webhook_authorizes(client):
    cb = quest_by_code(client, "CB")
    dev = login(client, "dev")
    hold = client.post(f"/quests/{cb['id']}/holds", headers=dev).json()
    event = {"id": "WH-2", "event_type": "CHECKOUT.ORDER.APPROVED", "resource": {"id": hold["order_id"]}}
    assert client.post("/webhooks/paypal", json=event).json()["status"] == "authorized"


def test_mcp_lists_quests(client):
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}}
    r = client.post("/mcp/", json=init, headers=headers)
    assert r.status_code == 200, r.text
    r = client.post("/mcp/", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, headers=headers)
    names = [t["name"] for t in r.json()["result"]["tools"]]
    assert {"list_quests", "get_quest", "hold_spot", "check_my_spot"} <= set(names)
    r = client.post("/mcp/", json={"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                   "params": {"name": "hold_spot", "arguments": {
                                       "quest_id": quest_by_code(client, "CB")["id"], "name": "Riley",
                                       "email": "riley@example.com"}}}, headers=headers)
    body = r.json()["result"]
    assert "approve_url" in str(body)


def test_tick_requires_secret(client):
    assert client.post("/cron/tick").status_code == 403
    assert client.post("/cron/tick", headers={"X-Cron-Secret": "tick"}).status_code == 200


def test_proposal_runs_once_and_duplicates_collapse(client):
    from app.db import session_scope
    from app.models import Quest
    from app import engine

    from datetime import datetime, timedelta
    from app.auth import ensure_personas
    from app.seed import _join, _quest

    # A locked hotpot night: four seats taken and Glenn waiting on standby.
    with session_scope() as db:
        p = ensure_personas(db)
        now = datetime.now().astimezone()
        q = _quest(db, p["ana"], line_code="HP", title="Hotpot night", area="Astoria", min_people=3, max_people=4,
                   starts_at=now + timedelta(days=3), join_by=now + timedelta(days=1),
                   cost_lines=[{"label": "Hotpot ingredients", "cents": 14000, "split": "shared"}])
        for who in ("ana", "dev", "sam", "maya", "leo"):
            _join(db, q, p[who])
        db.refresh(q)
        engine.lock(db, q)
        hp = {"id": q.id}
    with session_scope() as db:
        q = db.get(Quest, hp["id"])
        dev = [m for m in q.memberships if m.user.persona == "dev"][0]
        leo = [m for m in q.memberships if m.user.persona == "leo"][0]
        acts = [{"type": "promote", "membership_id": leo.id},
                {"type": "refund", "membership_id": dev.id, "cents": dev.charged_cents, "note": "a"}]
        p1 = engine.create_proposal(db, q, "Swap", "why", acts)
        acts[1]["note"] = "different wording"
        p2 = engine.create_proposal(db, q, "Swap again", "why", acts)
        assert p1.id == p2.id
        pid = p1.id
    ana = login(client, "ana")
    assert client.post(f"/proposals/{pid}/decide", json={"approve": True}, headers=ana).status_code == 200
    second = client.post(f"/proposals/{pid}/decide", json={"approve": True}, headers=ana)
    assert second.status_code == 409
    leo_h = login(client, "leo")
    assert client.post(f"/proposals/{pid}/seat", json={"accept": True}, headers=leo_h).status_code == 200
    assert client.post(f"/proposals/{pid}/seat", json={"accept": True}, headers=leo_h).status_code == 409
    d = client.get(f"/quests/{hp['id']}").json()
    assert sum(1 for e in d["ledger"] if e["kind"] == "refund") == 1
    assert sum(1 for e in d["ledger"] if e["kind"] == "charge" and e["user"]["name"] == "Glenn") == 1


def test_builder_and_publish_turn_away_plans_with_nothing_to_pay_up_front(client):
    hon = login(client, "hon")
    draft = client.post("/quests/draft", json={"prompt": "bakery crawl in Brooklyn"}, headers=hon).json()
    assert draft["fit"]["ok"] is False and "don't need Sidequest" in draft["fit"]["note"]
    r = client.post("/quests", json=draft, headers=hon)
    assert r.status_code == 422 and "up front" in r.json()["detail"]
    cabin = client.post("/quests/draft", json={"prompt": "cabin weekend for 8 of us"}, headers=hon).json()
    assert cabin["fit"]["ok"] and cabin["nights"] == 1
    made = client.post("/quests", json=cabin, headers=hon).json()
    q = client.get(f"/quests/{made['id']}").json()
    from datetime import datetime
    assert (datetime.fromisoformat(q["ends_at"]) - datetime.fromisoformat(q["starts_at"])).days >= 1
