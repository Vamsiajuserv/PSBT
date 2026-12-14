"""Test helper: an Other Sale's material must be an active row of the Other Material Master
(flows doc section 7; QA 2026-12-13, 4-5). old_paper(db) adds "Old Paper" once and returns its name.
"""
from app.models import WasteMaterial


def old_paper(db, name: str = "Old Paper", *, active: bool = True, unit: str = "Kilogram (kg)") -> str:
    m = db.query(WasteMaterial).filter(WasteMaterial.name == name).first()
    if m is None:
        n = db.query(WasteMaterial).count() + 1
        db.add(WasteMaterial(code=f"WMAT-{n:04d}", name=name, unit=unit, active=active))
        db.commit()
    return name
