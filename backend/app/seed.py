"""Starting data: fifteen plans in every state a group plan ends up in. Eight ran (the minimum was
reached, everyone was charged the final split and the host was paid), four never reached their
minimum (cancelled at the deadline, every hold released, nobody charged) and three are open for
joining. Plus the Jamaica Bay kayak trip, which ran today and waits on a report, and a PayPal
dispute and an old resolved report, so the admin page has work on it. Every seeded quest has
is_seed set; seeded people are is_demo and seeded holds are simulated."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import cases, engine, fees, pricing
from .pricing import fmt
from .auth import ensure_personas
from .db import Base, engine as db_engine
import secrets

from .models import AuditLog, Case, CaseMessage, FeeSchedule, Invoice, LedgerEntry, Message, Quest, User, utcnow
from .paypal.gateway import gateway_for

TZ = ZoneInfo("America/New_York")

# Bump this whenever the sample data changes. On startup the API notices an older version and
# replaces everything with the current sample data, once.
SEED_VERSION = 8
SEED_ACTION = "sample_data"


def _at(d: date, hh: int, mm: int = 0, tz: ZoneInfo = TZ) -> datetime:
    return datetime.combine(d, time(hh, mm), tzinfo=tz)


def _next_weekday(weekday: int, min_days: int = 2) -> date:
    today = datetime.now(TZ).date()
    d = today + timedelta(days=min_days)
    while d.weekday() != weekday:
        d += timedelta(days=1)
    return d


def _join(db: Session, quest: Quest, user: User, invited_by: User | None = None):
    """Seeded members are simulated holds, clearly marked as such in the money log."""
    m = engine.Membership(quest=quest, user=user, status="pending", provider="sim",
                          hold_cents=engine.quest_hold(quest), invited_by=invited_by.id if invited_by else None)
    db.add(m)
    db.flush()
    auth = gateway_for("sim").card_authorization(m.hold_cents, quest.currency, m.id, "seed")
    m.order_id = auth.order_id
    engine._place(db, quest, m, auth.authorization_id, "card", auth.raw)
    return m


def _quest(db: Session, host: User, **kw) -> Quest:
    q = Quest(number=engine.next_number(db), host_id=host.id, is_seed=True, **kw)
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
        db, p["dev"], line_code="BM",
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
    for who in ("dev", "priya", "theo", "ana"):
        _join(db, bm, p[who])
    engine.say(db, bm, "Is there somewhere to keep boards overnight?", role="user", user=p["priya"])
    engine.say(db, bm, "Yes, Xiaoyu. The chalet has a ski room with racks for boards and skis. I added that to the "
                       "check-in stop.", role="agent", meta={"tools": ["get_quest_state", "add_stop_note"]})

    # 2. Tipped, with room to get cheaper. The cabin and the van have to be booked before the weekend.
    cb = _quest(
        db, p["noor"], line_code="CB",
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
    for who in ("noor", "maya", "priya", "theo", "sam", "jules"):
        _join(db, cb, p[who])

    # 3. A road trip the weekend after, still filling up: four of the six it needs.
    x = ensure_extras(db)
    nsat, nsun = sat + timedelta(days=7), sun + timedelta(days=7)
    nh = _quest(
        db, p["jules"], line_code="NH",
        title="Overnight road trip to North Conway, New Hampshire", area="White Mountains, New Hampshire",
        summary="We rent a passenger van in New York, drive to North Conway, stay one night in a cabin, and drive "
                "the Kancamagus Highway on Saturday afternoon. Sunday morning is tax-free outlet shopping, and we "
                "are back in the city by about 8 pm.",
        from_label="New York", to_label="North Conway, NH",
        meet_point="Columbus Circle, by the Maine Monument at the southwest corner of Central Park",
        starts_at=_at(nsat, 7), ends_at=_at(nsun, 20),
        join_by=_at(nsat - timedelta(days=2), 21),
        min_people=6, max_people=8,
        cost_lines=[
            {"label": "12-passenger van rental, 2 days", "cents": 34000, "split": "shared"},
            {"label": "Cabin in North Conway, 1 night", "cents": 48000, "split": "shared"},
            {"label": "Gas for about 650 miles", "cents": 19000, "split": "shared"},
            {"label": "Tolls both ways", "cents": 3000, "split": "shared"},
        ],
        itinerary=[
            {"time": "Sat 7:00 am", "title": "Meet and load the van", "detail": "Columbus Circle. Bring a small overnight bag and layers."},
            {"time": "Sat 12:30 pm", "title": "Lunch in Concord", "detail": "Pay your own"},
            {"time": "Sat 2:30 pm", "title": "Kancamagus Highway", "detail": "Pull-offs for views, and a short walk to Diana's Baths if the trail is clear"},
            {"time": "Sat 5:00 pm", "title": "Check in at the cabin", "detail": "Groceries and dinner, pay your own"},
            {"time": "Sun 11:30 am", "title": "Settlers Green outlets", "detail": "Tax-free shopping, about 90 minutes"},
            {"time": "Sun 1:30 pm", "title": "Drive back to New York", "detail": "Back at Columbus Circle around 8 pm"},
        ],
    )
    _join(db, nh, p["jules"])
    _join(db, nh, x["marcus"])
    _join(db, nh, x["mia"], invited_by=x["marcus"])
    _join(db, nh, x["omar"], invited_by=p["jules"])
    db.flush()

    seed_history(db, p)
    seed_cases(db, p)
    db.add(AuditLog(action=SEED_ACTION, summary="Sample trips loaded.", detail={"version": SEED_VERSION},
                    created_at=utcnow() - timedelta(days=90)))
    db.flush()


# Sample people who aren't switchable personas: hosts and guests from outside the core crowd.
EXTRAS = [
    ("henry", "Henry", "#F4C27A"), ("marcus", "Marcus", "#9EC9F5"), ("nadia", "Nadia", "#F5A3C7"),
    ("daniel", "Daniel", "#A9D9A0"), ("sofia", "Sofia", "#FFC2A1"), ("ethan", "Ethan", "#C3B5F2"),
    ("mia", "Mia", "#FFE08A"), ("tom", "Tom", "#9FDCD0"), ("omar", "Omar", "#F2B880"),
    ("lena", "Lena", "#BFD4FF"), ("rachel", "Rachel", "#F7C6C0"),
    # Outside New York: a Los Angeles design team, a Chicago office and a Vancouver ski crowd.
    ("kevin", "Kevin", "#A7D8F0"), ("grace", "Grace", "#F9C5D1"), ("jordan", "Jordan", "#C8E6A0"),
    ("nina", "Nina", "#FFD3A5"), ("raj", "Raj", "#B5C7F7"), ("chris", "Chris", "#E2C6F5"), ("tess", "Tess", "#FFE3A3"),
    ("aisha", "Aisha", "#F7B9A6"), ("ben", "Ben", "#A8DCCB"), ("carmen", "Carmen", "#F5C1E0"),
    ("hiro", "Hiro", "#C3D9F2"), ("zoe", "Zoe", "#FBD38D"),
    ("liam", "Liam", "#B9E4C9"), ("emma", "Emma", "#F6C9B0"), ("noah", "Noah", "#C7C3F4"),
]


def ensure_extras(db: Session) -> dict[str, User]:
    out = {}
    for key, name, color in EXTRAS:
        u = db.get(User, f"usr_x_{key}")
        if not u:
            u = User(id=f"usr_x_{key}", name=name, email=f"{key}@sidequest.demo", color=color, is_demo=True)
            db.add(u)
        out[key] = u
    db.flush()
    return out


def _era_fees(day: date) -> dict:
    """A plan posted before launch pricing kept the beta terms: no fees."""
    days_ago = (datetime.now(TZ).date() - day).days
    if days_ago + 9 > LAUNCH_DAYS_AGO:
        return {"fee_bps": 0, "fee_fixed_cents": 0, "host_fee_bps": 0}
    s = fees.settings
    return {"fee_bps": s.booking_fee_bps, "fee_fixed_cents": s.booking_fee_fixed_cents, "host_fee_bps": s.host_fee_bps}


def _backdate_messages(db: Session, q: Quest, start: datetime, end: datetime) -> None:
    """Spread the chat between posting and the deadline; lock, cancel and payout lines land where they happened."""
    msgs = sorted(db.scalars(select(Message).where(Message.quest_id == q.id)), key=lambda m: m.created_at)
    for i, msg in enumerate(msgs):
        event = (msg.meta or {}).get("event")
        if event in {"locked", "cancelled"}:
            msg.created_at = end
        elif event in {"completed", "paid_out", "payout"}:
            msg.created_at = aware_dt(q.ends_at) + timedelta(days=1)
        else:
            msg.created_at = start + timedelta(hours=5 * i + 1)


def _past_trip(db: Session, host: User, members: list[User], *, day: date, overage_each: int = 0,
               paid: set[str] | None = None, reminded: dict[str, int] | None = None,
               hours: tuple[int, int] = (7, 20), nights: int = 0, invited: dict[str, User] | None = None,
               dropout: tuple[User, str] | None = None, **kw) -> Quest:
    """A plan that ran: the minimum was reached, everyone was charged the final split and the host was paid.
    With overage_each, the host also sent a settle up afterwards (invoices are simulated and labelled as such).
    With dropout, one member pulled out on the day; their share was already captured, so nobody paid more."""
    now = datetime.now(TZ)
    kw = {**kw, **_era_fees(day)}
    if callable(kw.get("cost_lines")):
        kw["cost_lines"] = kw["cost_lines"](kw["fee_bps"], kw["fee_fixed_cents"])
    q = _quest(db, host, starts_at=now + timedelta(days=1), ends_at=None, join_by=now + timedelta(hours=12), **kw)
    for m in members:
        _join(db, q, m, invited_by=(invited or {}).get(m.id))
    db.refresh(q)
    engine.lock(db, q, reason=f"{host.name} locked the quest.")
    engine.complete(db, q)
    zone = ZoneInfo(q.tz or "America/New_York")
    q.starts_at, q.ends_at = _at(day, hours[0], tz=zone), _at(day + timedelta(days=nights), hours[1], tz=zone)
    q.join_by = _at(day - timedelta(days=2), 21, tz=zone)
    q.created_at = q.starts_at - timedelta(days=9)
    q.locked_at = q.join_by
    q.completed_at = q.ends_at + timedelta(days=1)
    db.flush()
    _backdate_messages(db, q, q.created_at, q.join_by)

    if dropout:
        who, line = dropout
        m = next(m for m in q.memberships if m.user_id == who.id)
        said = [
            engine.say(db, q, line, role="user", user=who),
            engine.say(db, q, f"{who.name} can't make it. Their {fmt(m.charged_cents)} share was already paid when "
                              f"the quest locked, so the split stays the same for everyone else.",
                       meta={"event": "dropout"}),
        ]
        for i, msg in enumerate(said):
            msg.created_at = q.starts_at - timedelta(hours=3) + timedelta(minutes=2 * i)
        db.flush()

    reminded = reminded or {}
    for m in [m for m in q.memberships if overage_each and m.status == "charged" and m.user_id != host.id]:
        key = m.user.persona or m.user_id
        ref = "SIM-INV2-" + secrets.token_hex(6).upper()
        engine.log(db, q, "invoice", overage_each, membership=m, ref=ref, provider="sim",
                   note=f"Invoice sent to {m.user.name}: {q.code} shared cost overage")
        inv = Invoice(quest=q, user=m.user, membership_id=m.id, paypal_id=ref, cents=overage_each,
                      item=f"{q.code} shared cost overage", provider="sim", reminders=reminded.get(key, 0))
        db.add(inv)
        db.flush()
        if key in (paid or set()):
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


def _cancelled_trip(db: Session, host: User, members: list[User], *, day: date, hours: tuple[int, int] = (18, 22),
                    nights: int = 0, invited: dict[str, User] | None = None, **kw) -> Quest:
    """A plan that never reached its minimum. At the deadline it cancelled itself and every hold was released,
    so nobody was charged anything."""
    now = datetime.now(TZ)
    q = _quest(db, host, starts_at=now + timedelta(days=3), ends_at=None, join_by=now + timedelta(days=1),
               **{**kw, **_era_fees(day)})
    for m in members:
        _join(db, q, m, invited_by=(invited or {}).get(m.id))
    db.refresh(q)
    engine.cancel(db, q, f"The deadline passed with {engine.headcount(q)} of {q.min_people}.")
    zone = ZoneInfo(q.tz or "America/New_York")
    q.starts_at, q.ends_at = _at(day, hours[0], tz=zone), _at(day + timedelta(days=nights), hours[1], tz=zone)
    q.join_by = _at(day - timedelta(days=2), 21, tz=zone)
    q.created_at = q.join_by - timedelta(days=8)
    q.cancelled_at = q.join_by
    _backdate_messages(db, q, q.created_at, q.join_by)
    for i, e in enumerate(db.scalars(select(LedgerEntry).where(LedgerEntry.quest_id == q.id))):
        e.created_at = (q.join_by + timedelta(minutes=i)) if e.kind == "release" else q.created_at + timedelta(hours=6 * i + 2)
    db.flush()
    return q


def seed_history(db: Session, p: dict[str, User]) -> None:
    x = ensure_extras(db)

    # Completed: the minimum was reached and the plan ran.
    _past_trip(
        db, x["marcus"], [x["marcus"], x["mia"], x["tom"], x["omar"], p["jules"], x["rachel"]],
        day=date(2026, 11, 14), hours=(8, 21), invited={x["mia"].id: x["marcus"], x["tom"].id: x["mia"]},
        dropout=(x["tom"], "Really sorry, my sister's flight got moved to tomorrow morning and I'm on airport duty. "
                           "Have fun without me."),
        line_code="PH", title="Road trip to Philadelphia: Eastern State and Reading Terminal",
        area="Philadelphia, Pennsylvania",
        summary="A van down the turnpike for a day in Philly: a timed tour of Eastern State Penitentiary, lunch at "
                "Reading Terminal Market and the Christmas Village at City Hall. Home by nine.",
        from_label="Midtown", to_label="Philadelphia, PA", meet_point="Penn Station, 8th Ave entrance",
        min_people=5, max_people=7,
        cost_lines=[
            {"label": "Minivan rental, one day", "cents": 21000, "split": "shared"},
            {"label": "Gas and turnpike tolls", "cents": 6600, "split": "shared"},
            {"label": "Parking near City Hall", "cents": 3000, "split": "shared"},
            {"label": "Eastern State Penitentiary timed entry", "cents": 2100, "split": "each"},
        ],
        itinerary=[
            {"time": "8:00 am", "title": "Van leaves Penn Station", "detail": "8th Ave entrance"},
            {"time": "10:30 am", "title": "Eastern State Penitentiary", "detail": "Timed entry and the audio tour"},
            {"time": "1:00 pm", "title": "Lunch at Reading Terminal Market", "detail": "Pay your own"},
            {"time": "3:00 pm", "title": "Christmas Village at City Hall", "detail": "Free to wander"},
            {"time": "6:00 pm", "title": "Drive home", "detail": "Drop-offs in Midtown around 9 pm"},
        ],
    )
    _past_trip(
        db, p["ana"], [p["ana"], p["dev"], p["sam"], p["jules"]],
        day=date(2026, 11, 21), hours=(18, 22),
        dropout=(p["sam"], "Woke up with a fever, so I'm staying in tonight. Save me some of the spicy broth."),
        line_code="HP", title="Hotpot night and board games in Astoria", area="Astoria, Queens",
        summary="Ashley does the grocery run, everyone eats. Four seats at the table.",
        from_label="Astoria", to_label="Astoria", meet_point="Ashley's place, near Astoria Blvd station",
        min_people=3, max_people=4,
        cost_lines=[
            {"label": "Hotpot ingredients for four", "cents": 10000, "split": "shared"},
            {"label": "Broth bases, sauces and drinks", "cents": 3200, "split": "shared"},
        ],
        itinerary=[
            {"time": "6:00 pm", "title": "Doors open", "detail": "Ashley's place, near Astoria Blvd station"},
            {"time": "6:30 pm", "title": "Hotpot", "detail": "Two broths, one spicy, one not"},
            {"time": "8:30 pm", "title": "Board games", "detail": "Bring one if you have a favorite"},
        ],
    )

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
        db, p["priya"], [p[w] for w in ("priya", "ana", "dev", "theo", "hon", "noor")],
        day=date(2026, 11, 26), overage_each=1100, paid={"ana", "dev", "noor"}, reminded={"hon": 2},
        hours=(15, 22),
        line_code="TG", title="Thanksgiving dinner", area="Upper West Side",
        summary="Thanksgiving at Xiaoyu's: a 16 lb turkey, all the sides, and pie from the bakery down the block. "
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
    _past_trip(
        db, x["henry"], [x["henry"], x["rachel"], x["lena"], x["omar"], p["sam"], p["noor"], p["jules"], x["ethan"]],
        day=date(2026, 11, 28), hours=(15, 21), invited={x["lena"].id: x["rachel"], p["jules"].id: p["sam"]},
        line_code="BK", title="Friendsgiving dinner cooked together in Brooklyn", area="Brooklyn",
        summary="We cook a full turkey dinner together in Henry's kitchen and sit down to eat around 6 pm. "
                "Groceries and pies are paid up front, and everyone is out the door by 9:30 pm.",
        from_label="Cobble Hill", to_label="Cobble Hill", meet_point="Cobble Hill Park, Clinton St and Verandah Pl",
        min_people=6, max_people=10,
        cost_lines=[
            {"label": "Groceries for turkey dinner and sides", "cents": 12800, "split": "shared"},
            {"label": "Two pies from Four & Twenty Blackbirds", "cents": 3200, "split": "shared"},
        ],
        itinerary=[
            {"time": "3:00 pm", "title": "Meet and walk over", "detail": "Cobble Hill Park, then Henry's apartment"},
            {"time": "3:20 pm", "title": "Split up the cooking", "detail": "One person each on stuffing, mash, green beans, gravy and cranberry sauce"},
            {"time": "6:00 pm", "title": "Dinner", "detail": "Bring your own drinks if you want something specific, pay your own"},
            {"time": "7:30 pm", "title": "Pie and dishes", "detail": "Leftovers split into containers"},
        ],
    )
    _past_trip(
        db, x["nadia"], [x["nadia"], x["rachel"], x["tom"], x["mia"], x["daniel"], x["lena"], p["theo"]],
        day=date(2026, 11, 29), hours=(14, 20), invited={x["mia"].id: x["tom"]},
        line_code="JC", title="Friendsgiving potluck in Jersey City", area="Jersey City, New Jersey",
        summary="Nadia roasts the turkey and makes the gravy, everyone brings one side. The turkey and drinks are "
                "split up front.",
        from_label="Journal Square", to_label="Jersey City, NJ", meet_point="Nadia's place, five minutes from Journal Square PATH",
        min_people=4, max_people=8,
        cost_lines=[
            {"label": "Turkey and gravy", "cents": 7500, "split": "shared"},
            {"label": "Wine and cider", "cents": 4200, "split": "shared"},
        ],
        itinerary=[
            {"time": "2:00 pm", "title": "Doors open", "detail": "Bring your side ready to reheat"},
            {"time": "4:00 pm", "title": "Dinner", "detail": "Turkey, gravy and everyone's sides"},
            {"time": "6:00 pm", "title": "Pie and games", "detail": "Whoever brings pie picks the game"},
        ],
    )
    _past_trip(
        db, p["leo"], [p["leo"], x["ethan"], p["jules"], p["noor"], p["theo"]],
        day=date(2026, 12, 5), hours=(6, 22),
        line_code="SK", title="Catskills ski trip", area="Hunter, New York",
        summary="A van up to Hunter Mountain for a full day on the slopes. Lift tickets and rentals sorted "
                "before we leave. Home by ten.",
        from_label="Midtown", to_label="Hunter, NY", meet_point="Rental counter on W 38th St",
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

    # Never reached the minimum: cancelled at the deadline, every hold released, nobody charged.
    _cancelled_trip(
        db, x["sofia"], [x["sofia"], x["lena"], x["rachel"]],
        day=date(2026, 11, 14), hours=(10, 16), nights=1, invited={x["rachel"].id: x["sofia"]},
        line_code="KG", title="Hudson Valley farmhouse Airbnb weekend", area="Hudson Valley",
        summary="A farmhouse near Kingston for one night: a fire pit, a long dinner and a slow Sunday morning.",
        from_label="Midtown", to_label="Kingston, NY", meet_point="Rental counter on W 38th St",
        min_people=5, max_people=6,
        cost_lines=[
            {"label": "Farmhouse Airbnb, one night", "cents": 62000, "split": "shared"},
            {"label": "SUV rental, two days", "cents": 18000, "split": "shared"},
            {"label": "Gas", "cents": 4000, "split": "shared"},
        ],
        itinerary=[
            {"time": "Sat 10:00 am", "title": "Pick up the car", "detail": "Rental counter on W 38th St"},
            {"time": "Sat 1:00 pm", "title": "Check in", "detail": "Groceries on the way, pay your own"},
            {"time": "Sun 4:00 pm", "title": "Drive home", "detail": "Drop-offs in Midtown"},
        ],
    )
    _cancelled_trip(
        db, x["daniel"], [x["daniel"], x["omar"], x["ethan"]],
        day=date(2026, 11, 27), hours=(17, 22), invited={x["ethan"].id: x["daniel"]},
        line_code="HB", title="Friendsgiving in Hoboken", area="Hoboken, New Jersey",
        summary="The day after Thanksgiving: Daniel cooks a turkey, the group splits the groceries and the wine.",
        from_label="Hoboken", to_label="Hoboken", meet_point="Daniel's place, near Hoboken Terminal",
        min_people=6, max_people=8,
        cost_lines=[
            {"label": "Turkey and groceries", "cents": 9600, "split": "shared"},
            {"label": "Wine and cider", "cents": 3600, "split": "shared"},
        ],
        itinerary=[
            {"time": "5:00 pm", "title": "Doors open", "detail": "Near Hoboken Terminal"},
            {"time": "6:30 pm", "title": "Dinner", "detail": "Turkey, stuffing and pie"},
        ],
    )
    _cancelled_trip(
        db, x["ethan"], [x["ethan"], x["daniel"], p["sam"], x["mia"]],
        day=date(2026, 12, 3), hours=(19, 22), invited={x["mia"].id: x["ethan"]},
        line_code="ER", title="Escape room night in Midtown", area="Midtown Manhattan",
        summary="A private booking of the hardest room in the house for six to eight, then dinner nearby.",
        from_label="Midtown", to_label="Midtown", meet_point="Lobby of the escape room on W 37th St",
        min_people=6, max_people=8,
        cost_lines=[{"label": "Private escape room booking", "cents": 21600, "split": "shared"}],
        itinerary=[
            {"time": "7:00 pm", "title": "Check in", "detail": "Lobby on W 37th St"},
            {"time": "7:15 pm", "title": "Escape room", "detail": "60 minutes"},
            {"time": "8:30 pm", "title": "Dinner nearby", "detail": "Pay your own"},
        ],
    )

    # Plans from outside New York, including informal company events.
    _past_trip(
        db, x["kevin"], [x[k] for k in ("kevin", "grace", "jordan", "nina", "raj", "chris", "tess")],
        day=date(2026, 11, 20), hours=(15, 13), nights=2,
        invited={x["jordan"].id: x["kevin"], x["chris"].id: x["grace"]},
        line_code="BB", title="Design team offsite: cabin weekend in Big Bear", area="Big Bear Lake, California",
        summary="The product design team's end-of-year offsite. Two nights in a cabin by the lake, a planning session "
                "on Saturday morning, then the afternoon off. Two SUVs up from the office.",
        from_label="Los Angeles", to_label="Big Bear Lake, CA", meet_point="Office parking lot, Arts District",
        tz="America/Los_Angeles", min_people=6, max_people=8,
        cost_lines=[
            {"label": "Lakeside cabin, two nights", "cents": 128000, "split": "shared"},
            {"label": "Two SUV rentals and gas", "cents": 32000, "split": "shared"},
            {"label": "Groceries for two breakfasts and a cookout", "cents": 24000, "split": "shared"},
        ],
        itinerary=[
            {"time": "Fri 3:00 pm", "title": "Leave the office", "detail": "Two SUVs from the Arts District lot"},
            {"time": "Fri 6:00 pm", "title": "Check in and cookout", "detail": "Groceries covered"},
            {"time": "Sat 9:30 am", "title": "2027 planning session", "detail": "Whiteboards in the living room"},
            {"time": "Sat 1:00 pm", "title": "Afternoon off", "detail": "Hike, lake or nap. Lunch in the village, pay your own"},
            {"time": "Sun 10:00 am", "title": "Check out and drive back", "detail": "At the office by 1 pm"},
        ],
    )
    _past_trip(
        db, x["aisha"], [x[k] for k in ("aisha", "ben", "carmen", "hiro", "zoe", "jordan")],
        day=date(2026, 12, 4), hours=(18, 23), invited={x["carmen"].id: x["aisha"]},
        line_code="CH", title="Team holiday dinner and karaoke in Chicago", area="West Loop, Chicago",
        summary="The Chicago office's holiday night out: Korean barbecue set menu, then a private karaoke room "
                "for three hours. Jordan's flying in from the LA office for it.",
        from_label="West Loop", to_label="Chicago, IL", meet_point="Front desk of the restaurant on Randolph St",
        tz="America/Chicago", min_people=5, max_people=8,
        cost_lines=[
            {"label": "Private karaoke room, three hours", "cents": 24000, "split": "shared"},
            {"label": "Korean barbecue set menu", "cents": 3200, "split": "each"},
        ],
        itinerary=[
            {"time": "6:00 pm", "title": "Dinner", "detail": "Set menu for the table. Drinks are pay your own"},
            {"time": "8:00 pm", "title": "Karaoke", "detail": "Private room until 11"},
        ],
    )
    _cancelled_trip(
        db, x["liam"], [x["liam"], x["emma"], x["noah"]],
        day=date(2026, 12, 5), hours=(6, 20), nights=1, invited={x["emma"].id: x["liam"]},
        line_code="WH", title="Whistler ski weekend from Vancouver", area="Whistler, British Columbia",
        summary="Up the Sea to Sky on Saturday morning, a full day on Whistler, a night in a condo in the Village "
                "and a slow Sunday before the drive home.",
        from_label="Vancouver", to_label="Whistler, BC", meet_point="Waterfront Station, Cordova St entrance",
        tz="America/Vancouver", min_people=6, max_people=8,
        cost_lines=[
            {"label": "Condo in Whistler Village, one night", "cents": 54000, "split": "shared"},
            {"label": "Van rental, two days", "cents": 21000, "split": "shared"},
            {"label": "Gas", "cents": 4500, "split": "shared"},
            {"label": "Lift ticket, Saturday", "cents": 14900, "split": "each"},
        ],
        itinerary=[
            {"time": "Sat 6:00 am", "title": "Van leaves Waterfront Station", "detail": "Cordova St entrance"},
            {"time": "Sat 8:30 am", "title": "First chair", "detail": "Lift tickets waiting at the gondola"},
            {"time": "Sat 5:00 pm", "title": "Check in to the condo", "detail": "Dinner in the Village, pay your own"},
            {"time": "Sun 3:00 pm", "title": "Drive home", "detail": "Back at Waterfront Station around 6 pm"},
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

    # 3. Decided weeks ago: a late van, but the day ran in full.
    ph = db.scalar(select(Quest).where(Quest.line_code == "PH", Quest.tour.isnot(True)))
    omar = next((m for m in ph.memberships if m.user.name == "Omar"), None) if ph else None
    if omar:
        when = aware_dt(ph.ends_at) + timedelta(hours=3)
        old = Case(quest_id=ph.id, membership_id=omar.id, opened_by=omar.user_id, source="member", provider="sim",
                   reason="The van was 40 minutes late, so we missed our timed entry at Eastern State.",
                   disputed_cents=omar.charged_cents, status="resolved", decision="release",
                   host_response="The rental counter had the van late. I called Eastern State from the road and "
                                 "they moved all six of us to the next tour.",
                   host_responded_at=when + timedelta(hours=2),
                   resolution_note="Late pickup, but the group was moved to the next tour and nobody missed a paid "
                                   "stop. Payout released.",
                   resolved_by=p["kai"].id, resolved_at=when + timedelta(hours=6), created_at=when)
        db.add(old)
        db.flush()
        db.add(AuditLog(actor_id=omar.user_id, action="case_opened", target=old.id, created_at=when,
                        summary=f"Omar reported a problem on {ph.code}: {old.reason}"))
        db.add(AuditLog(actor_id=p["kai"].id, action="case_resolved", target=old.id, created_at=old.resolved_at,
                        summary=f"Kai resolved a report on {ph.code}: released the payout. {old.resolution_note}",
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
