"""Starting data. Four upcoming quests at different stages, three finished ones (Glenn's Catskills
ski trip, Xiaoyu's Thanksgiving dinner and Jessie's Hack Princeton weekend) so the host desk has a
real history, and a few reports and a PayPal dispute so the admin page has work on it: one waiting
on a decision, one PayPal dispute, one already decided."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import cases, engine, fees, pricing
from .auth import ensure_personas
from .db import Base, engine as db_engine
import secrets

from .models import AuditLog, Case, CaseMessage, FeeSchedule, Invoice, LedgerEntry, Quest, User, utcnow
from .paypal.gateway import gateway_for

TZ = ZoneInfo("America/New_York")

# Bump this whenever the sample data changes. On startup the API notices an older version and
# replaces everything with the current sample data, once.
SEED_VERSION = 4
SEED_ACTION = "sample_data"


def _at(d: date, hh: int, mm: int = 0) -> datetime:
    return datetime.combine(d, time(hh, mm), tzinfo=TZ)


def _next_weekday(weekday: int, min_days: int = 2) -> date:
    today = datetime.now(TZ).date()
    d = today + timedelta(days=min_days)
    while d.weekday() != weekday:
        d += timedelta(days=1)
    return d


def _join(db: Session, quest: Quest, user: User):
    """Seeded members are simulated holds, clearly marked as such in the money log."""
    m = engine.Membership(quest=quest, user=user, status="pending", provider="sim",
                          hold_cents=engine.quest_hold(quest))
    db.add(m)
    db.flush()
    auth = gateway_for("sim").card_authorization(m.hold_cents, quest.currency, m.id, "seed")
    m.order_id = auth.order_id
    engine._place(db, quest, m, auth.authorization_id, "card", auth.raw)
    return m


def _quest(db: Session, host: User, **kw) -> Quest:
    q = Quest(number=engine.next_number(db), host_id=host.id, **kw)
    if "fee_bps" not in kw:
        fees.apply_to(db, q)
    db.add(q)
    db.flush()
    db.refresh(q)
    return q


HERO = dict(
    line_code="HV",
    title="Apple picking and cider in the Hudson Valley", area="Hudson Valley",
    summary="A minivan out of Midtown, an orchard, a farm lunch and a cider flight. Back in the city by seven.",
    from_label="Grand Central", to_label="Fishkill, NY",
    meet_point="42nd St and Park Ave, by the Pershing Square corner",
    min_people=5, max_people=7,
    cost_lines=[
        {"label": "Minivan rental", "cents": 18000, "split": "shared"},
        {"label": "Gas and tolls", "cents": 6000, "split": "shared"},
        {"label": "Orchard entry", "cents": 1500, "split": "each"},
        {"label": "Cider flight", "cents": 1800, "split": "each"},
    ],
    itinerary=[
        {"time": "8:10 am", "title": "Meet at the van", "detail": "42nd St and Park Ave, by the Pershing Square corner"},
        {"time": "10:00 am", "title": "Apple picking", "detail": "Orchard entry and a half-peck bag each"},
        {"time": "1:00 pm", "title": "Lunch at the farm cafe", "detail": "Pay your own",
         "note": "Two vegetarian sandwiches and a soup on the menu."},
        {"time": "2:30 pm", "title": "Cider tasting", "detail": "Flight of five, 21 and over"},
        {"time": "5:00 pm", "title": "Drive back to the city", "detail": "Drop-offs in Midtown"},
    ],
)


def _hero(sat: date, now: datetime) -> dict:
    return dict(HERO, starts_at=_at(sat, 8, 10), ends_at=_at(sat, 19),
                join_by=max(_at(sat - timedelta(days=2), 21), now + timedelta(days=1)))


def make_tour(db: Session) -> Quest:
    """A private copy of the hero quest, four of five people in, for the guided demo."""
    p = ensure_personas(db)
    sat = _next_weekday(5, min_days=3)
    now = datetime.now(TZ)
    # The tour always uses launch fees, so prices match the tour copy and the video even after
    # another judge changes the fee schedule as Kai.
    s = fees.settings
    q = _quest(db, p["hon"], tour=True, fee_bps=s.booking_fee_bps, fee_fixed_cents=s.booking_fee_fixed_cents,
               host_fee_bps=s.host_fee_bps, **_hero(sat, now))
    for who in ("hon", "maya", "dev", "priya"):
        _join(db, q, p[who])
    db.flush()
    return q


def seed(db: Session) -> None:
    p = ensure_personas(db)
    seed_fee_history(db, p)
    sat = _next_weekday(5)
    sun = sat + timedelta(days=1)
    now = datetime.now(TZ)

    # 1. The featured quest. 4 of 5, one more and it's on.
    bm = _quest(
        db, p["hon"], line_code="BM",
        title="Blue Mountain ski and snowboard weekend", area="Blue Mountain, Ontario",
        summary="A van up from Toronto on Saturday morning, two days on the slopes and a night in a chalet by "
                "the Village. Back in the city Sunday evening.",
        from_label="Toronto", to_label="Blue Mountain, ON", meet_point="Union Station, Front St entrance",
        tz="America/Toronto",
        starts_at=_at(sat, 7), ends_at=_at(sun, 19),
        join_by=max(_at(sat - timedelta(days=2), 21), now + timedelta(days=1)),
        min_people=5, max_people=7,
        cost_lines=[
            {"label": "Chalet, one night (sleeps 8)", "cents": 34000, "split": "shared"},
            {"label": "Van rental, two days", "cents": 20000, "split": "shared"},
            {"label": "Gas and parking", "cents": 6000, "split": "shared"},
            {"label": "Two-day lift ticket", "cents": 14900, "split": "each"},
            {"label": "Ski or snowboard rental, two days", "cents": 8900, "split": "each"},
        ],
        itinerary=[
            {"time": "Sat 7:00 am", "title": "Van leaves Union Station", "detail": "Front St entrance"},
            {"time": "Sat 10:00 am", "title": "First runs", "detail": "Lift tickets and rentals waiting at the Village"},
            {"time": "Sat 6:00 pm", "title": "Check in to the chalet", "detail": "Dinner in the Village, pay your own",
             "note": "The chalet has a ski room with racks for boards and skis."},
            {"time": "Sun 9:00 am", "title": "Second day on the slopes", "detail": "Same lift ticket"},
            {"time": "Sun 4:00 pm", "title": "Drive back to Toronto", "detail": "Drop-offs at Union Station"},
        ],
    )
    for who in ("hon", "maya", "dev", "priya"):
        _join(db, bm, p[who])
    engine.say(db, bm, "Is there somewhere to keep boards overnight?", role="user", user=p["priya"])
    engine.say(db, bm, "Yes, Xiaoyu. The chalet has a ski room with racks for boards and skis. I added that to the "
                       "check-in stop.", role="agent", meta={"tools": ["get_quest_state", "add_stop_note"]})

    # 2. Tipped, with room to get cheaper. The cabin and the van have to be booked before the weekend.
    cb = _quest(
        db, p["maya"], line_code="CB",
        title="Catskills cabin weekend: hot tub and a fire pit", area="Phoenicia, NY",
        summary="A minivan up on Saturday, one night in a cabin that sleeps eight, dinner cooked together. Home Sunday evening.",
        from_label="Midtown", to_label="Phoenicia, NY", meet_point="Rental counter on W 38th St",
        starts_at=_at(sat, 9), ends_at=_at(sun, 18),
        join_by=max(_at(sat - timedelta(days=1), 20), now + timedelta(hours=12)),
        min_people=4, max_people=8,
        cost_lines=[
            {"label": "Cabin, one night (sleeps 8)", "cents": 42000, "split": "shared"},
            {"label": "Minivan rental, two days", "cents": 26000, "split": "shared"},
            {"label": "Gas and tolls", "cents": 7000, "split": "shared"},
            {"label": "Groceries for dinner and breakfast", "cents": 12000, "split": "shared"},
        ],
        itinerary=[
            {"time": "Sat 9:00 am", "title": "Pick up the van", "detail": "Rental counter on W 38th St"},
            {"time": "Sat 12:00 pm", "title": "Check in to the cabin", "detail": "Hot tub, fire pit, eight beds"},
            {"time": "Sat 1:00 pm", "title": "Lunch in Phoenicia", "detail": "Pay your own"},
            {"time": "Sat 7:00 pm", "title": "Dinner at the cabin", "detail": "Groceries covered, everyone cooks"},
            {"time": "Sun 3:00 pm", "title": "Check out and drive home", "detail": "Drop-offs in Midtown"},
        ],
    )
    for who in ("maya", "priya", "theo", "sam", "jules", "noor"):
        _join(db, cb, p[who])

    # 4. Locked, with someone on standby. Good for the swap demo. Ashley buys the ingredients up front.
    hp = _quest(
        db, p["ana"], line_code="HP",
        title="Hotpot night and board games in Astoria", area="Astoria, Queens",
        summary="Ashley does the grocery run, everyone eats. Four seats at the table, so the fifth person waits on standby.",
        from_label="Astoria", to_label="Astoria", meet_point="Ashley's place, near Astoria Blvd station",
        starts_at=_at(sun, 18), ends_at=_at(sun, 22, 30), join_by=now + timedelta(days=1),
        min_people=3, max_people=4,
        cost_lines=[
            {"label": "Hotpot ingredients for four", "cents": 14000, "split": "shared"},
            {"label": "Broth bases, sauces and drinks", "cents": 4000, "split": "shared"},
        ],
        itinerary=[
            {"time": "6:00 pm", "title": "Doors open", "detail": "Ashley's place, near Astoria Blvd station"},
            {"time": "6:30 pm", "title": "Hotpot", "detail": "Two broths, one spicy, one not"},
            {"time": "8:30 pm", "title": "Board games", "detail": "Bring one if you have a favorite"},
        ],
    )
    for who in ("ana", "dev", "sam", "maya", "leo"):
        _join(db, hp, p[who])
    db.refresh(hp)
    engine.lock(db, hp, reason="Ashley locked the quest early.")
    hp.join_by = now - timedelta(hours=2)

    # 5. Completed last weekend, host paid out.
    last_sat = sat - timedelta(days=7)
    sk = _quest(
        db, p["leo"], line_code="SK",
        title="Catskills ski trip", area="Hunter, New York",
        summary="A van up to Hunter Mountain for a full day on the slopes. Lift tickets and rentals sorted "
                "before we leave. Home by ten.",
        from_label="Midtown", to_label="Hunter, NY", meet_point="Rental counter on W 38th St",
        starts_at=now + timedelta(days=1), ends_at=None, join_by=now + timedelta(hours=12),
        min_people=4, max_people=5,
        cost_lines=[
            {"label": "Van rental", "cents": 20000, "split": "shared"},
            {"label": "Gas and tolls", "cents": 9000, "split": "shared"},
            {"label": "Lift ticket", "cents": 8900, "split": "each"},
            {"label": "Ski or board rental", "cents": 5500, "split": "each"},
        ],
        itinerary=[
            {"time": "6:00 am", "title": "Pick up the van", "detail": "Rental counter on W 38th St"},
            {"time": "9:00 am", "title": "First chair", "detail": "Lift tickets and rentals waiting at the lodge"},
            {"time": "12:30 pm", "title": "Lunch at the lodge", "detail": "Pay your own"},
            {"time": "4:00 pm", "title": "Last run, then drive home", "detail": "Drop-offs in Midtown"},
        ],
    )
    for who in ("leo", "hon", "jules", "noor", "theo"):
        _join(db, sk, p[who])
    db.refresh(sk)
    engine.lock(db, sk, reason="Glenn locked the quest.")
    engine.complete(db, sk)
    sk.starts_at = _at(last_sat, 6)
    sk.ends_at = _at(last_sat, 22)
    sk.join_by = _at(last_sat - timedelta(days=2), 21)
    db.flush()

    seed_history(db, p)
    seed_cases(db, p)
    db.add(AuditLog(action=SEED_ACTION, summary="Sample trips loaded.", detail={"version": SEED_VERSION},
                    created_at=utcnow() - timedelta(days=90)))
    db.flush()


def _past_trip(db: Session, host: User, members: list[User], *, days_ago: int, overage_each: int,
               paid: set[str], reminded: dict[str, int] | None = None, hours: tuple[int, int] = (7, 20),
               nights: int = 0, **kw) -> Quest:
    """A finished quest with a settle up already sent. Invoices are simulated and labelled as such."""
    now = datetime.now(TZ)
    # A trip posted before launch pricing kept the beta terms: no fees.
    if days_ago + 9 > LAUNCH_DAYS_AGO:
        kw = {**kw, "fee_bps": 0, "fee_fixed_cents": 0, "host_fee_bps": 0}
    else:
        s = fees.settings
        kw = {**kw, "fee_bps": s.booking_fee_bps, "fee_fixed_cents": s.booking_fee_fixed_cents,
              "host_fee_bps": s.host_fee_bps}
    if callable(kw.get("cost_lines")):
        kw["cost_lines"] = kw["cost_lines"](kw["fee_bps"], kw["fee_fixed_cents"])
    q = _quest(db, host, starts_at=now + timedelta(days=1), ends_at=None, join_by=now + timedelta(hours=12), **kw)
    for m in members:
        _join(db, q, m)
    db.refresh(q)
    engine.lock(db, q, reason=f"{host.name} locked the quest.")
    engine.complete(db, q)
    day = now.date() - timedelta(days=days_ago)
    q.starts_at, q.ends_at = _at(day, hours[0]), _at(day + timedelta(days=nights), hours[1])
    q.join_by = _at(day - timedelta(days=2), 21)
    q.created_at = q.starts_at - timedelta(days=9)
    db.flush()

    reminded = reminded or {}
    for m in [m for m in q.memberships if m.status == "charged" and m.user_id != host.id]:
        ref = "SIM-INV2-" + secrets.token_hex(6).upper()
        engine.log(db, q, "invoice", overage_each, membership=m, ref=ref, provider="sim",
                   note=f"Invoice sent to {m.user.name}: {q.code} shared cost overage")
        inv = Invoice(quest=q, user=m.user, membership_id=m.id, paypal_id=ref, cents=overage_each,
                      item=f"{q.code} shared cost overage", provider="sim",
                      reminders=reminded.get(m.user.persona or "", 0))
        db.add(inv)
        db.flush()
        if m.user.persona in paid:
            engine.mark_invoice(db, inv, "paid")
            inv.paid_at = q.ends_at + timedelta(days=2)

    # Put every money event at a believable time around the trip.
    when = {"hold": -8, "reauthorize": -2, "charge": -1, "release": -1, "refund": 1, "payout": 1,
            "invoice": 1, "invoice_paid": 3}
    for i, e in enumerate(db.scalars(select(LedgerEntry).where(LedgerEntry.quest_id == q.id))):
        e.created_at = q.starts_at + timedelta(days=when.get(e.kind, 0), minutes=7 * i)
    for inv in db.scalars(select(Invoice).where(Invoice.quest_id == q.id)):
        inv.created_at = q.ends_at + timedelta(days=1)
        if inv.reminders:
            inv.last_reminded_at = q.ends_at + timedelta(days=4)
    db.flush()
    return q


def _last_thanksgiving(today: date) -> date:
    """The most recent US Thanksgiving (fourth Thursday of November) at least five days back."""
    for year in (today.year, today.year - 1):
        nov1 = date(year, 11, 1)
        day = nov1 + timedelta(days=(3 - nov1.weekday()) % 7 + 21)
        if day <= today - timedelta(days=5):
            return day
    return day


def _friday_before(day: date) -> date:
    return day - timedelta(days=(day.weekday() - 4) % 7)


def seed_history(db: Session, p: dict[str, User]) -> None:
    today = datetime.now(TZ).date()

    def thanksgiving_costs(fee_bps: int, fee_fixed: int) -> list[dict]:
        """Groceries sized so each of the six pays exactly $35.23, whatever the fee terms."""
        target, people, other = 3523, 6, 4900 + 2800
        base = next(b for b in range(target, 0, -1) if b + pricing.booking_fee(b, fee_bps, fee_fixed) <= target)
        return [
            {"label": "Turkey and groceries", "cents": base * people - other, "split": "shared"},
            {"label": "Wine and cider", "cents": 4900, "split": "shared"},
            {"label": "Folding table and chair rental", "cents": 2800, "split": "shared"},
        ]

    _past_trip(
        db, p["priya"], [p[w] for w in ("priya", "maya", "dev", "leo", "hon", "noor")],
        days_ago=(today - _last_thanksgiving(today)).days, overage_each=1100, paid={"maya", "dev", "noor"},
        hours=(15, 22),
        line_code="TG", title="Thanksgiving dinner", area="Upper West Side",
        summary="Friendsgiving at Xiaoyu's: a 16 lb turkey, all the sides, and pie from the bakery down the block. "
                "Bring a bottle if you like.",
        from_label="Upper West Side", to_label="Upper West Side", meet_point="Xiaoyu's apartment, near 86th St station",
        min_people=5, max_people=6,
        cost_lines=thanksgiving_costs,
        itinerary=[
            {"time": "3:00 pm", "title": "Doors open", "detail": "Help with the sides if you like"},
            {"time": "5:00 pm", "title": "Dinner", "detail": "Turkey, stuffing, mac and cheese, greens"},
            {"time": "7:30 pm", "title": "Pie and board games", "detail": "Pumpkin and apple"},
        ],
    )
    hack = _friday_before(today - timedelta(days=31))
    _past_trip(
        db, p["maya"], [p[w] for w in ("maya", "priya", "jules", "theo", "ana")],
        days_ago=(today - hack).days, overage_each=800, paid={"priya", "jules", "ana"}, reminded={"theo": 2},
        hours=(15, 20), nights=2,
        line_code="HK", title="Hack Princeton", area="Princeton, New Jersey",
        summary="A van down to Princeton for the weekend hackathon. 36 hours of building, then a ride home on Sunday.",
        from_label="Midtown", to_label="Princeton, NJ", meet_point="Penn Station, 8th Ave entrance",
        min_people=4, max_people=5,
        cost_lines=[
            {"label": "Van rental, three days", "cents": 27000, "split": "shared"},
            {"label": "Gas, tolls and parking", "cents": 6000, "split": "shared"},
            {"label": "Late-night snacks and coffee", "cents": 2500, "split": "each"},
        ],
        itinerary=[
            {"time": "Fri 3:00 pm", "title": "Van leaves Penn Station", "detail": "8th Ave entrance"},
            {"time": "Fri 5:30 pm", "title": "Check-in and opening ceremony", "detail": "Bring your student ID"},
            {"time": "Fri 9:00 pm", "title": "Hacking starts", "detail": "36 hours"},
            {"time": "Sun 9:00 am", "title": "Demos and judging", "detail": "Five minutes per team"},
            {"time": "Sun 3:00 pm", "title": "Drive home", "detail": "Drop-offs in Midtown"},
        ],
    )


LAUNCH_DAYS_AGO = 30


def seed_fee_history(db: Session, p: dict[str, User]) -> None:
    """Free during the beta, then launch pricing. The newest row is what new quests get."""
    now = utcnow()
    db.add(FeeSchedule(booking_bps=0, booking_fixed_cents=0, host_bps=0,
                       reason="Beta: free while we test with friends", created_at=now - timedelta(days=75)))
    db.flush()
    launch = FeeSchedule(booking_bps=fees.settings.booking_fee_bps,
                         booking_fixed_cents=fees.settings.booking_fee_fixed_cents,
                         host_bps=fees.settings.host_fee_bps, created_by=p["kai"].id,
                         reason="Launch pricing: covers PayPal's fees with a margin. Hosts pay nothing.",
                         created_at=now - timedelta(days=LAUNCH_DAYS_AGO))
    db.add(launch)
    db.flush()
    db.add(AuditLog(actor_id=p["kai"].id, action="fee_change", target=launch.id, created_at=launch.created_at,
                    summary=f"Fees changed to {fees.describe(launch)}. Was free during the beta. {launch.reason}"))
    db.flush()


def _backdate(db: Session, target: str, when: datetime) -> None:
    for a in db.scalars(select(AuditLog).where(AuditLog.target == target)):
        a.created_at = when


def seed_cases(db: Session, p: dict[str, User]) -> None:
    now = datetime.now(TZ)

    # 1. Waiting on a decision. The trip ended this afternoon, so the payout is due tomorrow.
    kb = _quest(
        db, p["theo"], line_code="JB",
        title="Jamaica Bay guided kayak and sunset", area="Jamaica Bay, Queens",
        summary="A two hour guided paddle through the marsh islands, then sunset from the dock.",
        from_label="Broad Channel", to_label="Jamaica Bay", meet_point="Broad Channel A station",
        starts_at=now + timedelta(days=1), ends_at=None, join_by=now + timedelta(hours=12),
        min_people=4, max_people=6,
        cost_lines=[
            {"label": "Kayak outfitter, guided 2 hours", "cents": 30000, "split": "shared"},
            {"label": "Dry bag and snacks", "cents": 1200, "split": "each"},
        ],
        itinerary=[
            {"time": "10:00 am", "title": "Meet at Broad Channel", "detail": "A train to Broad Channel"},
            {"time": "10:30 am", "title": "Guided paddle", "detail": "Two hours through the marsh islands"},
            {"time": "1:00 pm", "title": "Lunch on the dock", "detail": "Pay your own"},
        ],
    )
    for who in ("theo", "jules", "noor", "sam", "ana"):
        _join(db, kb, p[who])
    db.refresh(kb)
    engine.lock(db, kb, reason="Karthik locked the quest.")
    trip = (now - timedelta(hours=8)).replace(minute=0, second=0, microsecond=0)
    kb.starts_at, kb.ends_at = trip - timedelta(hours=2), trip + timedelta(hours=3)
    kb.join_by = trip - timedelta(days=2)
    engine.say(db, kb, "Wind picked up around 11 and the guide called it early.", role="user", user=p["sam"])
    engine.say(db, kb, "We were back on the dock by 11:30, so about an hour on the water.", role="user", user=p["noor"])
    db.flush()
    c = cases.report(db, kb, p["jules"], "We only got one hour on the water. The listing said two.")
    cases.respond(db, c, p["theo"], "The outfitter cut it short for a wind advisory. They refunded me $100 "
                                    "for the missed hour, which I'm happy to pass on to the group.")
    c.created_at = now - timedelta(hours=3)
    c.host_responded_at = now - timedelta(hours=2)
    for msg in db.scalars(select(CaseMessage).where(CaseMessage.case_id == c.id)):
        msg.created_at = c.host_responded_at
    _backdate(db, c.id, now - timedelta(hours=2))

    # 2. A PayPal dispute on a trip whose host was already paid. Sidequest is on the hook if it's accepted.
    sk = db.scalar(select(Quest).where(Quest.line_code == "SK", Quest.tour.isnot(True)))
    noor = next((m for m in sk.memberships if m.user_id == p["noor"].id and m.capture_id), None) if sk else None
    if noor:
        d = cases.from_paypal_dispute(db, {
            "dispute_id": "PP-D-" + secrets.token_hex(4).upper(),
            "reason": "MERCHANDISE_OR_SERVICE_NOT_AS_DESCRIBED",
            "status": "WAITING_FOR_SELLER_RESPONSE",
            "dispute_amount": {"currency_code": "USD", "value": f"{noor.charged_cents / 100:.2f}"},
            "disputed_transactions": [{"seller_transaction_id": noor.capture_id}],
            "messages": [{"posted_by": "BUYER", "content": "Half the trails were closed and we didn't get home until 1 am."}],
        }, provider="sim")
        if d:
            d.created_at = now - timedelta(days=1, hours=4)
            _backdate(db, d.id, d.created_at)

    # 3. Decided weeks ago: a late van, but the weekend ran in full.
    ck = db.scalar(select(Quest).where(Quest.line_code == "HK", Quest.tour.isnot(True)))
    theo = next((m for m in ck.memberships if m.user_id == p["theo"].id), None) if ck else None
    if theo:
        when = aware_dt(ck.ends_at) + timedelta(hours=3)
        old = Case(quest_id=ck.id, membership_id=theo.id, opened_by=p["theo"].id, source="member", provider="sim",
                   reason="The van was 40 minutes late, so we missed team formation at check-in.",
                   disputed_cents=theo.charged_cents, status="resolved", decision="release",
                   host_response="The rental counter had the van late. I messaged the organizers and we still made "
                                 "the opening ceremony.",
                   host_responded_at=when + timedelta(hours=2),
                   resolution_note="Late pickup, but the weekend ran in full and nobody missed a paid stop. "
                                   "Payout released.",
                   resolved_by=p["kai"].id, resolved_at=when + timedelta(hours=6), created_at=when)
        db.add(old)
        db.flush()
        db.add(AuditLog(actor_id=p["theo"].id, action="case_opened", target=old.id, created_at=when,
                        summary=f"Karthik reported a problem on {ck.code}: {old.reason}"))
        db.add(AuditLog(actor_id=p["kai"].id, action="case_resolved", target=old.id, created_at=old.resolved_at,
                        summary=f"Kai resolved a report on {ck.code}: released the payout. {old.resolution_note}",
                        detail={"decision": "release"}))
    db.flush()


def aware_dt(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=TZ)


def sample_data_outdated(db: Session) -> bool:
    """True when the database holds sample data from an older SEED_VERSION."""
    if not db.scalar(select(Quest.id).limit(1)):
        return False  # empty: seed_if_empty fills it
    versions = [a.detail.get("version") for a in db.scalars(select(AuditLog).where(AuditLog.action == SEED_ACTION))
                if a.detail]
    return SEED_VERSION not in versions


def seed_if_empty(db: Session) -> bool:
    if db.scalar(select(Quest.id).limit(1)):
        p = ensure_personas(db)
        changed = False
        # Databases seeded before the host desk existed get its history once.
        if not db.scalar(select(Quest.id).where(Quest.line_code.in_(["MT", "TG"]), Quest.tour.isnot(True)).limit(1)):
            seed_history(db, p)
            changed = True
        # And before the admin page existed: fee history and a few cases to review.
        if not db.scalar(select(FeeSchedule.id).limit(1)):
            seed_fee_history(db, p)
            seed_cases(db, p)
            changed = True
        return changed
    seed(db)
    return True


def reset(db: Session) -> None:
    db.close()
    Base.metadata.drop_all(db_engine)
    Base.metadata.create_all(db_engine)
