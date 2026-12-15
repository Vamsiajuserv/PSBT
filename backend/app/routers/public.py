"""Public (no-auth) content API for the informational website.

Serves everything the public site renders — temple profile, page content, the
seva catalogue, live donation funds and active auctions — from the database, so
the public pages contain no hardcoded data.
"""
import json
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import (Setting, Pooja, PoojaPlan, DonationCategory, Auction, Annadanam,
                      ContactMessage)
from ..site_content import DEFAULT_CONTENT, TEMPLE_EXTRAS
from ..routers.settings import DEFAULTS as SETTINGS_DEFAULTS
from ..helpers import ist_today, ist_day
from .almanac import almanac_days, POURNAMI
from ..helpers import clean_mobile, clean_email  # mobile / email format (2026-11-26)
from ..helpers import check_rate_limit, record_rate_limit_hit
from ..security import client_ip

router = APIRouter(prefix="/api/public", tags=["public"])

# Settings keys safe to expose publicly (temple profile / contact / timings).
PUBLIC_SETTING_KEYS = {
    "temple_name", "temple_name_te", "temple_place", "temple_place_te", "short_name", "established_year", "registration_number",
    "trust_name", "about", "address_line", "city", "state", "pincode", "address_te",
    "phone", "email", "website", "timings_morning", "timings_evening",
    "social_facebook", "social_instagram", "social_youtube",
    "receipt_footer_note", "default_language",
}


def _merge_content(stored: dict) -> dict:
    """Stored content wins, but keys *absent* from a stored item fall back to the
    default item of the same name.

    A plain shallow merge replaces whole lists, so a field added to a default
    entry later — the Telugu twins ``nameTe``/``descTe``, say — would be masked
    forever on any install whose ``site_content`` row predates it. Editing stays
    authoritative; only missing keys are filled in.
    """
    out = {**DEFAULT_CONTENT, **stored}
    for key, default_val in DEFAULT_CONTENT.items():
        stored_val = stored.get(key)
        if not (isinstance(default_val, list) and isinstance(stored_val, list)):
            continue
        by_name = {d["name"]: d for d in default_val if isinstance(d, dict) and d.get("name")}
        out[key] = [{**by_name.get(item.get("name"), {}), **item} if isinstance(item, dict) else item
                    for item in stored_val]
    return out


def _content(db: Session) -> dict:
    row = db.query(Setting).filter(Setting.skey == "site_content").first()
    if row and row.svalue:
        try:
            return _merge_content(json.loads(row.svalue))
        except (ValueError, TypeError):
            pass
    return DEFAULT_CONTENT


def _temple(db: Session, content: dict) -> dict:
    stored = {s.skey: s.svalue for s in db.query(Setting).all() if s.skey in PUBLIC_SETTING_KEYS}
    cfg = {k: SETTINGS_DEFAULTS.get(k) for k in PUBLIC_SETTING_KEYS}
    cfg.update(stored)
    address = ", ".join([p for p in [cfg.get("address_line"), cfg.get("city"),
                                     f"{cfg.get('state') or ''} {cfg.get('pincode') or ''}".strip()] if p])
    return {
        "name": cfg.get("temple_name"),
        "nameTelugu": cfg.get("temple_name_te") or content.get("nameTelugu") or TEMPLE_EXTRAS["nameTelugu"],
        # The small place line printed under the name (2026-12-10)
        "locality": cfg.get("temple_place") or SETTINGS_DEFAULTS["temple_place"],
        "localityTe": cfg.get("temple_place_te") or SETTINGS_DEFAULTS["temple_place_te"],
        "short": cfg.get("short_name"),
        "tagline": content.get("tagline") or TEMPLE_EXTRAS["tagline"],
        "trust": cfg.get("trust_name"),
        "managedBy": content.get("managedBy") or TEMPLE_EXTRAS["managedBy"],
        "established": cfg.get("established_year"),
        "regNo": cfg.get("registration_number"),
        "pan": content.get("pan") or TEMPLE_EXTRAS["pan"],
        "place": ", ".join([p for p in [cfg.get("city"), cfg.get("state")] if p]),
        "address": address,
        "addressTe": cfg.get("address_te") or "",
        "phone": cfg.get("phone"),
        "email": cfg.get("email"),
        "website": cfg.get("website"),
        "receiptFooter": cfg.get("receipt_footer_note"),
        "defaultLanguage": cfg.get("default_language"),
        "about": cfg.get("about"),
        "timings": content.get("timings_line") or TEMPLE_EXTRAS["timings"],
        "timingsNote": content.get("timingsNote") or TEMPLE_EXTRAS["timingsNote"],
        "social": {"facebook": cfg.get("social_facebook") or "",
                   "instagram": cfg.get("social_instagram") or "",
                   "youtube": cfg.get("social_youtube") or ""},
    }


@router.get("/site")
def site(db: Session = Depends(get_db)):
    """Everything the public website needs, in one call."""
    content = _content(db)
    temple = _temple(db, content)

    # Public seva catalogue is served from the Pooja master (the single source of
    # truth), not the retired Seva table. It is fully PLAN-EXPANDED: one card/row
    # per active plan, filed under that plan's category and priced at that plan's
    # own fee (or "Committee decided" when the plan has no fixed fee). So e.g.
    # Abhishekam shows ₹50 under Daily and ₹1,200 under Monthly, and Vinayaka
    # Chavithi shows one row per day-plan (1-Day, 3-Day, … 11-Day). The plan label
    # (e.g. "One-Time", "Life Long", "9-Day") is exposed as `plans`.
    CAT_MAP = {"Daily": "Daily", "Monthly": "Monthly", "Long-Term": "Long-term",
               "Occasion": "Ceremony", "Festival": "Festival", "Vehicle": "Vahana"}

    def _cat_for(pooja, plan):
        # Daily/Monthly plans define their own public category; everything else
        # inherits the pooja's category (Long-Term / Occasion / Vehicle).
        if plan.plan_name == "Daily":
            return "Daily"
        if plan.plan_name == "Monthly":
            return "Monthly"
        return CAT_MAP.get(pooja.category, pooja.category)

    sevas = []
    for p in db.query(Pooja).filter(Pooja.active.is_(True)).order_by(Pooja.id).all():
        plans = db.query(PoojaPlan).filter(PoojaPlan.pooja_id == p.id, PoojaPlan.active.is_(True))\
                  .order_by(PoojaPlan.id).all()
        for pl in plans:
            fee = None if (pl.committee_decided or pl.fee is None) else float(pl.fee)
            sevas.append({
                "id": f"{p.id}-{pl.id}", "code": p.code, "name": p.name, "name_te": p.name_te,
                "amount": fee, "from": False, "committee": fee is None,
                "plans": pl.plan_name, "category": _cat_for(p, pl), "description": p.description})

    # Live donation funds from the active donation categories; fall back to the
    # curated content list if none are configured yet.
    cats = db.query(DonationCategory).filter(DonationCategory.active.is_(True)).order_by(DonationCategory.code).all()
    funds = [{"id": c.code, "name": c.name, "desc": c.description or f"{c.type} donation.",
              "type": c.type, "unit": c.unit} for c in cats] \
        or content.get("donation_funds", [])

    # Donation impact — live, non-voided counters for the public donations page.
    from ..models import Donation
    year_start = ist_today().replace(month=1, day=1)
    dq = db.query(Donation).filter(Donation.voided.is_(False))
    year_amount = dq.filter(Donation.donated_on >= year_start,
                            Donation.donation_type.in_(("Cash", "Sponsorship")))\
        .with_entities(func.coalesce(func.sum(Donation.amount), 0)).scalar() or 0
    year_count = dq.filter(Donation.donated_on >= year_start).count()
    donor_count = dq.with_entities(func.count(func.distinct(Donation.donor_name))).scalar() or 0
    donations_impact = {"year_amount": float(year_amount), "year_count": int(year_count),
                        "donor_count": int(donor_count), "year": year_start.year}

    # Active / upcoming auctions (public view — no bidder identities).
    aucs = db.query(Auction).filter(Auction.status != "Completed").order_by(Auction.auction_date).all()
    auctions = [
        {"id": a.code, "item": a.item, "base": float(a.base_amount or 0),
         "current": float(a.current_amount or 0), "bids": a.bids or 0,
         "status": ("Live" if a.status == "In Progress" else ("Upcoming" if a.status == "Scheduled" else a.status)),
         "closes": str(a.closes_on or a.auction_date or "")}
        for a in aucs
    ] or content.get("auctions", [])

    # Annadanam impact — live counters from the annadanam ledger plus the
    # published per-plate rate, so the public page shows real numbers.
    rate_row = db.query(Setting).filter(Setting.skey == "annadanam_rate").first()
    ann_rate = float(rate_row.svalue) if rate_row and rate_row.svalue else float(SETTINGS_DEFAULTS.get("annadanam_rate") or 50)
    # Voided entries never happened — keep them out of the public counters.
    live = Annadanam.voided.isnot(True)
    plates, records = db.query(func.coalesce(func.sum(Annadanam.plates), 0), func.count(Annadanam.id)).filter(live).first()
    month_start = ist_today().replace(day=1)
    m_plates = db.query(func.coalesce(func.sum(Annadanam.plates), 0))\
        .filter(live, ist_day(Annadanam.created_at) >= month_start).scalar() or 0
    annadanam = {"rate": ann_rate, "total_plates": int(plates or 0),
                 "total_sponsorships": int(records or 0), "month_plates": int(m_plates)}

    return {
        "temple": temple,
        "annadanam": annadanam,
        "mantra": content.get("mantra"),
        "images": content.get("images"),
        "stats": content.get("stats"),
        "timings": content.get("timings"),
        "about": content.get("about"),
        "history": content.get("history"),
        "baba_story": content.get("baba_story"),
        "gallery": content.get("gallery"),
        "festivals": content.get("festivals"),
        "seva_categories": content.get("seva_categories"),
        "cat_image": content.get("cat_image"),
        "cat_gradient": content.get("cat_gradient"),
        "featured_img": content.get("featured_img"),
        "seva_emoji": content.get("seva_emoji"),
        "sevas": sevas,
        "funds": funds,
        "donations_impact": donations_impact,
        "donations_impact": donations_impact,
        "auctions": auctions,
    }


# ── Pournami days (almanac engine, TTD panchangam) ──────────────────────────
@router.get("/almanac")
def public_almanac(db: Session = Depends(get_db)):
    """Upcoming Pournami days for the devotee site: today to a year ahead, fixed range (the years are
    generated at startup, so an anonymous request never triggers a calculation beyond them). The
    festival-days list was removed on 2026-12-10 — the temple takes festival dates from outside
    calendars; every Pournami the engine computes is published."""
    today = ist_today()
    rows = almanac_days(db, today, today + timedelta(days=365), (POURNAMI,))
    return {"items": [{"date": str(r.event_date), "type": r.event_type, "name": r.name, "name_te": r.name_te}
                      for r in rows]}


# ── Contact-us inquiries ─────────────────────────────────────────────────────
class ContactIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    mobile: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=160)
    subject: str | None = Field(default="General", max_length=60)
    message: str = Field(min_length=5, max_length=2000)
    website: str | None = None   # honeypot — real users never fill this


CONTACT_LIMIT = 5
CONTACT_TOO_MANY = ("You have already sent several messages in the last hour. Please try again later, "
                    "or call the temple office.")


@router.post("/contact", status_code=201)
def contact(body: ContactIn, request: Request, db: Session = Depends(get_db)):
    """Store a devotee inquiry from the website and route it to the temple
    office mailbox via the notification pipeline (logged even when no email
    provider is configured, so no message is ever lost silently)."""
    if body.website:                      # honeypot tripped → pretend success
        return {"ok": True}
    if not (body.mobile or body.email):
        raise HTTPException(422, "Please provide a mobile number or an email so we can reach you.")
    # At most CONTACT_LIMIT messages an hour from one address (audit AUD-1.12: no limit, only a honeypot)
    ip = client_ip(request)
    if check_rate_limit(db, f"contact:{ip}", CONTACT_LIMIT, 60):
        raise HTTPException(429, CONTACT_TOO_MANY)
    record_rate_limit_hit(db, f"contact:{ip}", ip)
    msg = ContactMessage(name=body.name.strip(), mobile=clean_mobile(body.mobile, foreign_needs_code=True),
                         email=clean_email(body.email),
                         subject=(body.subject or "General").strip(), message=body.message.strip())
    db.add(msg)
    db.commit()

    # Route to the office mailbox through the existing notification pipeline.
    from ..notifications import notify
    office_email = (db.query(Setting).filter(Setting.skey == "email").first() or None)
    office_email = office_email.svalue if office_email else SETTINGS_DEFAULTS.get("email")
    notify(db, "contact_inquiry",
           {"name": msg.name, "mobile": msg.mobile or "—", "email": msg.email or "—",
            "subject": msg.subject, "message": msg.message},
           email=office_email, entity="ContactMessage", entity_id=msg.id, channels=["Email"])
    # The Administrator's bell always shows it — e-mail works only once SMTP is configured (AUD-1.12)
    from ..staff_alerts import inquiry_alert
    inquiry_alert(db, msg)
    return {"ok": True, "id": msg.id}
