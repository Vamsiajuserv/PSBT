"""Stock Reports, in the Reports style (client, 2026-12-12).

The Stock Report screen used to stack several tables on two tabs, with the detail behind "click an
item type". The client found the Reports screen far easier: pick one report from a list, a period,
Generate, one table with a Total row, PDF / Excel. These are the stock reports in that shape — the
same {title, subtitle, columns, rows, total} the Reports screen draws — shown on Stores → Stock Reports
and as a "Stores Reports" group on the Reports screen.

Every figure comes from the stock report's own replay (routers/stock_report.py), so the summaries
match what the store screens have always shown. Optional filters (Stock Reports screen only):
item type and location (tagged pieces kept there on the To date). 7 reports since 2026-12-12.
"""
from decimal import Decimal
from datetime import date

from fastapi import HTTPException
from sqlalchemy.orm import Session

from .models import (Auction, AuctionPiece, AuctionSale, ConsumableUse, DonationCategory,
                     ManualStockEntry, OpenSale, StoreLocation)
from .routers import stock_report as sr
from .routers.consumables import (SRC_DONATED, SRC_OTHER, SRC_PURCHASED, batch_text, donation_arrivals, is_write_off,
                                  is_count_extra, manual_source, _start as consumables_start)

M = lambda k, label: {"key": k, "label": label, "type": "money"}      # noqa: E731
N = lambda k, label: {"key": k, "label": label, "type": "num"}        # noqa: E731
T = lambda k, label: {"key": k, "label": label, "type": "text"}       # noqa: E731

# The menu's names: "Tagged Items" became General Stock and "Consumables" Consumable Stock (2026-12-10)
TAGGED_GROUP = "General Stock"
CONSUMABLE_GROUP = "Consumable Stock"
# 7 reports (user, 2026-12-12: "too many options"). Removed: Where the Pieces Are (the register's status chips),
# Items Lent Out Register (the Items Lent Out screen), Stock Value by Location (Stock Summary + Location),
# Low Stock Report (Balance → Low stock; Consumable Summary's Status); Expiry & Write-off joined the uses in
# Consumables Used Register. The Source filter went too (a column in the Received registers).
REPORTS = {
    TAGGED_GROUP: ["Stock Summary", "Pieces Received Register", "Pieces Sold Register", "Pieces Written Off Register"],
    CONSUMABLE_GROUP: ["Consumable Summary", "Consumables Received Register", "Consumables Used Register"],
}
ALL_REPORTS = [r for g in REPORTS.values() for r in g]
# Which of the screen's filters each report uses (the others are hidden for it)
FILTERS = {
    "Stock Summary": ["tagged_type", "location"],
    "Pieces Received Register": ["tagged_type", "location"],
    "Pieces Sold Register": ["tagged_type", "location"],
    "Pieces Written Off Register": ["tagged_type", "location"],
    "Consumable Summary": ["consumable_type"],
    "Consumables Received Register": ["consumable_type"],
    "Consumables Used Register": ["consumable_type"],
}
# "Opening & other" is the stored word; the screens say "Opening stock" (2026-12-10)
SRC_LABEL = {SRC_DONATED: "Donated", SRC_PURCHASED: "Purchased", SRC_OTHER: "Opening stock"}


def catalog() -> dict:
    return {"categories": [{"key": "tagged", "label": TAGGED_GROUP, "reports": REPORTS[TAGGED_GROUP]},
                           {"key": "consumables", "label": CONSUMABLE_GROUP, "reports": REPORTS[CONSUMABLE_GROUP]}],
            "filters": FILTERS}


def _d(day: date | None) -> str:
    return day.strftime("%d %b %Y") if day else "-"


def _q(v) -> float:
    return round(float(v or 0), 3)


def _total(rows: list[dict], first: str, keys: list[str]) -> dict | None:
    if not rows:
        return None
    return {first: "Total", **{k: round(sum(float(r.get(k) or 0) for r in rows), 3) for k in keys}}


def _pieces(db: Session, category_id, location_id, source, end):
    """Tagged records (with their histories) passing the filters, and the Tagged item types."""
    cats = {c.id: c for c in db.query(DonationCategory).filter(DonationCategory.tracking == "Tagged").all()}
    items, events = sr._piece_histories(db, category_id)
    if location_id or source:
        keep = sr._keep_pieces(db, items, events, end, location_id, source)
        items = {i: v for i, v in items.items() if i in keep}
    items = {i: v for i, v in items.items() if v.category_id in cats}
    return cats, items, events


def generate(db: Session, report: str, start: date, end: date, category_id: int | None = None,
             location_id: int | None = None, source: str | None = None) -> dict:
    if report not in ALL_REPORTS:
        raise HTTPException(404, "Report not found")
    if end < start:
        raise HTTPException(422, "The end date is before the start date.")
    sr._check_filters(db, location_id, source)
    if category_id and not db.get(DonationCategory, category_id):
        raise HTTPException(404, "Item type not found")
    fn = _BUILDERS[report]
    out = fn(db, start, end, category_id, location_id, source)
    out.setdefault("title", report)
    return out


# ── Tagged items ─────────────────────────────────────────────────────────────
def _stock_summary(db, start, end, cid, lid, src):
    rows = [{"item": r["name"], "opening": r["opening"], "received": r["received"], "sold": r["sold"],
             "written_off": r["out"], "closing": r["closing"], "value": r["value_in_store"], "realised": r["realised"]}
            for r in sr._tagged_rows(db, start, end, cid, lid, src)]
    keys = ["opening", "received", "sold", "written_off", "closing", "value", "realised"]
    return {"subtitle": "Pieces per item type: opening + received − sold − written off = closing. "
                        "Written off includes pieces kept by the poojari. Value in hand: the pieces still held "
                        "on the To date, including those in an auction or Open Sale.",
            "columns": [T("item", "Item type"), N("opening", "Opening"), N("received", "Received"), N("sold", "Sold"),
                        N("written_off", "Written off"), N("closing", "Closing"), M("value", "Value in hand (₹)"),
                        M("realised", "Amount realised (₹)")],
            "rows": rows, "total": _total(rows, "item", keys)}


def _received(db, start, end, cid, lid, src):
    cats, items, events = _pieces(db, cid, lid, src, end)
    msrc = sr._manual_sources(db, items.values())
    locs = {l.id: l.name for l in db.query(StoreLocation).all()}
    rows = []
    for iid, item in items.items():
        p = sr._replay(events.get(iid, []), start, end)
        if not p["tag_ev"] or not p["received"]:
            continue
        day, by = p["tag_ev"]
        rows.append({"date": _d(day), "_day": day, "tag": item.tag_id, "item": cats[item.category_id].name,
                     "description": item.description or "-", "pieces": p["received"],
                     "source": SRC_LABEL[sr.piece_source(item, msrc)], "ref": item.source_ref or "-",
                     "donor": item.donor_name or "-", "location": locs.get(item.location_id, "-"),
                     "value": float(item.est_value or 0), "by": by or "-"})
    rows.sort(key=lambda r: (r["_day"], r["tag"]))
    for r in rows:
        r.pop("_day")
    return {"subtitle": "Each tagged piece received into the store in the period.",
            "columns": [T("date", "Date"), T("tag", "Tag ID"), T("item", "Item type"), T("description", "Description"),
                        N("pieces", "Pieces"), T("source", "Source"), T("ref", "Receipt / entry"), T("donor", "Donor / from"),
                        T("location", "Location now"), M("value", "Value (₹)"), T("by", "Tagged by")],
            "rows": rows, "total": _total(rows, "date", ["pieces", "value"])}


def _sold(db, start, end, cid, lid, src):
    cats, items, events = _pieces(db, cid, lid, src, end)
    sale_of = {}
    for ap, sale, au in (db.query(AuctionPiece, AuctionSale, Auction)
                         .join(Auction, Auction.id == AuctionPiece.auction_id)
                         .outerjoin(AuctionSale, AuctionSale.id == AuctionPiece.sale_id)
                         .filter(AuctionPiece.stock_item_id.in_(list(items) or [0]), AuctionPiece.result == "Sold",
                                 Auction.status != "Void").order_by(AuctionPiece.id).all()):
        sale_of[ap.stock_item_id] = (au.code, sale)
    open_of = {s.stock_item_id: s for s in db.query(OpenSale).filter(OpenSale.stock_item_id.in_(list(items) or [0])).all()}
    rows = []
    for iid, item in items.items():
        p = sr._replay(events.get(iid, []), start, end)
        if not (p["sold_ev"] and p["end_state"] == "sold"):
            continue
        day = p["sold_ev"][0]
        base = {"date": _d(day), "_day": day, "tag": item.tag_id, "item": cats[item.category_id].name, "pieces": p["n"] or 1}
        if iid in open_of:
            o = open_of[iid]
            rows.append({**base, "via": "Open Sale", "code": "-", "buyer_name": o.buyer_name or "-", "amount": float(o.amount or 0),
                         "payment": "Paid", "mode": "Online" if o.payment_mode == "UPI/QR Code" else (o.payment_mode or "-"),
                         "receipt_no": o.receipt_no or "-"})
        else:
            code, sale = sale_of.get(iid, (item.last_auction_code, None))
            mode = sale.payment_mode if sale else None
            rows.append({**base, "via": "Auction", "code": code or "-",
                         "buyer_name": (sale.buyer_name if sale else None) or "-", "amount": float(item.sold_amount or 0),
                         "payment": (sale.payment_status if sale else None) or "-",
                         "mode": "Online" if mode == "UPI/QR Code" else (mode or "-"),
                         "receipt_no": (sale.receipt_no if sale else None) or "-"})
    rows.sort(key=lambda r: (r["_day"], r["tag"]))
    for r in rows:
        r.pop("_day")
    return {"subtitle": "Each tagged piece sold in the period — by auction or Open Sale.",
            "columns": [T("date", "Date"), T("tag", "Tag ID"), T("item", "Item type"), N("pieces", "Pieces"),
                        T("via", "Sold through"), T("code", "Auction no."), T("buyer_name", "Buyer"), M("amount", "Amount (₹)"),
                        T("payment", "Payment"), T("mode", "Mode"), T("receipt_no", "Receipt")],
            "rows": rows, "total": _total(rows, "date", ["pieces", "amount"])}


def _written_off(db, start, end, cid, lid, src):
    cats, items, events = _pieces(db, cid, lid, src, end)
    rows = []
    for iid, item in items.items():
        p = sr._replay(events.get(iid, []), start, end)
        if not (p["out_ev"] and p["end_state"] == "out"):
            continue
        day, detail, by = p["out_ev"]
        rows.append({"date": _d(day), "_day": day, "tag": item.tag_id, "item": cats[item.category_id].name,
                     "pieces": p["n"] or 1, "reason": detail or "-", "value": float(item.est_value or 0),
                     "by": by or "-"})
    rows.sort(key=lambda r: (r["_day"], r["tag"]))
    for r in rows:
        r.pop("_day")
    return {"subtitle": "Tagged pieces that left the stock without a sale in the period: damaged or lost "
                        "(approved by the Committee) and pieces kept by the poojari.",
            "columns": [T("date", "Date"), T("tag", "Tag ID"), T("item", "Item type"), N("pieces", "Pieces"),
                        T("reason", "Reason"), M("value", "Value (₹)"), T("by", "Recorded by")],
            "rows": rows, "total": _total(rows, "date", ["pieces", "value"])}


def _qcats(db, cid):
    q = db.query(DonationCategory).filter(DonationCategory.type == "Material", DonationCategory.tracking == "Quantity")
    if cid:
        q = q.filter(DonationCategory.id == cid)
    return q.order_by(DonationCategory.name).all()


def _consumable_summary(db, start, end, cid, lid, src):
    rows = [{"item": r["name"], "unit": r["unit"] or "-", "opening": _q(r["opening"]),
             "received_donated": _q(r["received_donated"]), "received_purchased": _q(r["received_purchased"]),
             "received_other": _q(r["received_other"]), "used": _q(r["used"]), "written_off": _q(r["written_off"]),
             "received": _q(Decimal(str(r["received_donated"] or 0)) + Decimal(str(r["received_purchased"] or 0))
                            + Decimal(str(r["received_other"] or 0))),
             "closing": _q(r["closing"]), "status": "Low stock" if r["low"] else "OK"}
            for r in sr._quantity_rows(db, start, end, cid, src)]
    # The sum first (opening + received − used − written off = closing, then Status) so the key columns are
    # on screen at 1366; where the stock came from follows (QA 2026-12-13, 6-17: Closing and Status needed a
    # sideways scroll)
    return {"subtitle": "Each consumable: opening + received − used − expired / written off = closing.",
            "columns": [T("item", "Item"), T("unit", "Unit"), N("opening", "Opening"), N("received", "Received"),
                        N("used", "Used"), N("written_off", "Expired / Written off"), N("closing", "Closing"), T("status", "Status"),
                        N("received_donated", "Received: Donated"), N("received_purchased", "Received: Purchased"),
                        N("received_other", "Received: Opening / found in count")],
            "rows": rows, "total": None}      # units differ (kg, litres…) — no total row


def _uses(db, start, end, cid):
    cats = {c.id: c for c in _qcats(db, cid)}
    q = (db.query(ConsumableUse).filter(ConsumableUse.status == "Active", ConsumableUse.used_on >= start,
                                        ConsumableUse.used_on <= end, ConsumableUse.category_id.in_(list(cats) or [0]))
         .order_by(ConsumableUse.used_on, ConsumableUse.id))
    return [(u, cats[u.category_id]) for u in q.all()]


def _names(db) -> dict:
    from .models import User
    return {u: n for u, n in db.query(User.username, User.name).all()}


def _used_register(db, start, end, cid, lid, src):
    """Uses and write-offs together (2026-12-12): one list, a write-off marked "Written off" with its reason."""
    names = _names(db)
    rows = []
    for u, c in _uses(db, start, end, cid):
        off = is_write_off(u.purpose)
        rows.append({"date": _d(u.used_on), "code": u.code, "item": c.name, "quantity": _q(u.quantity), "unit": c.unit or "-",
                     "what": "Written off" if off else "Used",
                     "purpose": u.purpose + (f" — {u.notes}" if off and u.notes else ""),
                     "issued_to": u.issued_to or "-", "batch": batch_text(u.batch_note, c.unit),
                     "by": names.get(u.created_by, u.created_by or "-")})
    return {"subtitle": "Each consumable taken out in the period — used for the temple, or written off (expired stock, "
                        "approved count shortages). Cancelled entries are left out.",
            "columns": [T("date", "Date"), T("code", "Entry"), T("item", "Item"), N("quantity", "Quantity"), T("unit", "Unit"),
                        T("what", "What"), T("purpose", "Purpose / reason"), T("issued_to", "Given to"), T("batch", "Batch taken"),
                        T("by", "Recorded by")],
            "rows": rows, "total": None}


def _consumables_received(db, start, end, cid, lid, src):
    cats = _qcats(db, cid)
    by_id = {c.id: c for c in cats}
    rows = []
    for a in donation_arrivals(db, cats, consumables_start(db)):
        day = a["received"]
        if not day or not (start <= day <= end) or a["qty"] <= 0 or (src and src != SRC_DONATED):
            continue
        d, c = a["d"], by_id[a["category_id"]]
        rows.append({"_day": day, "date": _d(day), "item": c.name, "quantity": _q(a["qty"]), "unit": c.unit or "-",
                     "source": "Donated", "ref": d.receipt_no, "donor": d.donor_name or "-",
                     "best_before": _d(d.expiry_date) if d.expiry_date else "-"})
    for m in db.query(ManualStockEntry).filter(ManualStockEntry.status == "Verified",
                                               ManualStockEntry.category_id.in_(list(by_id) or [0])).all():
        day = sr._ist_date(m.verified_at)
        s = manual_source(m)
        if not day or not (start <= day <= end) or (src and src != s):
            continue
        c = by_id[m.category_id]
        rows.append({"_day": day, "date": _d(day), "item": c.name, "quantity": _q(m.quantity), "unit": c.unit or "-",
                     "source": "Found in count" if is_count_extra(m) else SRC_LABEL[s], "ref": m.code, "donor": m.shop_name or m.donor_name or "-",
                     "best_before": _d(m.expiry_date) if m.expiry_date else "-"})
    rows.sort(key=lambda r: (r["_day"], r["item"]))
    for r in rows:
        r.pop("_day")
    return {"subtitle": "Each consumable that arrived in the store in the period — donated or bought, "
                        "with its best-before date.",
            "columns": [T("date", "Date"), T("item", "Item"), N("quantity", "Quantity"), T("unit", "Unit"),
                        T("source", "Source"), T("ref", "Receipt / entry"), T("donor", "Donor / shop"),
                        T("best_before", "Best before")],
            "rows": rows, "total": None}


_BUILDERS = {
    "Stock Summary": _stock_summary, "Pieces Received Register": _received, "Pieces Sold Register": _sold,
    "Pieces Written Off Register": _written_off, "Consumable Summary": _consumable_summary,
    "Consumables Received Register": _consumables_received, "Consumables Used Register": _used_register,
}
