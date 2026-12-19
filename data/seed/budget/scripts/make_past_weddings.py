"""Builds seed_data/past_weddings.json and prints the lesson numbers derived from it.

Amounts are written in thousands of rupees below and stored in rupees.
Usage: python3 scripts/make_past_weddings.py seed_data/past_weddings.json
"""
import json
import sys

CATS = ["venue", "catering", "decor", "photography", "entertainment",
        "makeup_attire", "logistics", "invitations"]

# (label, month, guests, late_guest_change, planned{}, actual{})  -- thousands of rupees
RAW = [
    ("P1", "2025-11", 260, True,
     dict(venue=520, catering=900, decor=820, photography=380, entertainment=220, makeup_attire=180, logistics=340, invitations=200),
     dict(venue=520, catering=985, decor=1025, photography=380, entertainment=230, makeup_attire=185, logistics=445, invitations=215)),
    ("P2", "2025-12", 240, False,
     dict(venue=550, catering=860, decor=780, photography=380, entertainment=220, makeup_attire=180, logistics=320, invitations=190),
     dict(venue=550, catering=890, decor=897, photography=380, entertainment=230, makeup_attire=190, logistics=330, invitations=195)),
    ("P3", "2025-12", 220, False,
     dict(venue=500, catering=790, decor=760, photography=350, entertainment=200, makeup_attire=170, logistics=300, invitations=176),
     dict(venue=500, catering=810, decor=889, photography=355, entertainment=200, makeup_attire=175, logistics=312, invitations=176)),
    ("P4", "2026-01", 300, True,
     dict(venue=600, catering=940, decor=900, photography=400, entertainment=250, makeup_attire=200, logistics=380, invitations=210),
     dict(venue=650, catering=1110, decor=1098, photography=400, entertainment=260, makeup_attire=200, logistics=505, invitations=240)),
    ("P5", "2026-01", 200, False,
     dict(venue=450, catering=720, decor=700, photography=330, entertainment=180, makeup_attire=160, logistics=280, invitations=160),
     dict(venue=450, catering=735, decor=819, photography=330, entertainment=185, makeup_attire=160, logistics=290, invitations=160)),
    ("P6", "2026-02", 180, False,
     dict(venue=420, catering=650, decor=600, photography=320, entertainment=170, makeup_attire=150, logistics=250, invitations=144),
     dict(venue=420, catering=660, decor=672, photography=320, entertainment=170, makeup_attire=150, logistics=260, invitations=144)),
]


def build():
    rows = []
    for label, month, guests, late, planned, actual in RAW:
        assert set(planned) == set(CATS) and set(actual) == set(CATS)
        p = {c: planned[c] * 1000 for c in CATS}
        a = {c: actual[c] * 1000 for c in CATS}
        rows.append({
            "id": label,
            "month": month,
            "guests": guests,
            "late_guest_change": late,
            "planned": p,
            "actual": a,
            "planned_total": sum(p.values()),
            "actual_total": sum(a.values()),
        })
    return rows


def lessons(rows):
    over = lambda r, c: (r["actual"][c] - r["planned"][c]) / r["planned"][c] * 100
    decor = [over(r, "decor") for r in rows]
    late = [over(r, "logistics") for r in rows if r["late_guest_change"]]
    calm = [over(r, "logistics") for r in rows if not r["late_guest_change"]]
    cat_pg = [r["actual"]["catering"] / r["guests"] for r in rows]
    total = [(r["actual_total"] - r["planned_total"]) / r["planned_total"] * 100 for r in rows]
    return {
        "decor_overrun_avg_pct": round(sum(decor) / len(decor), 1),
        "decor_overrun_each_pct": [round(x, 1) for x in decor],
        "logistics_overrun_late_change_avg_pct": round(sum(late) / len(late), 1),
        "logistics_overrun_no_change_avg_pct": round(sum(calm) / len(calm), 1),
        "catering_actual_per_guest_min": round(min(cat_pg)),
        "catering_actual_per_guest_max": round(max(cat_pg)),
        "total_overrun_avg_pct": round(sum(total) / len(total), 1),
        "total_overrun_each_pct": [round(x, 1) for x in total],
    }


if __name__ == "__main__":
    out = sys.argv[1]
    rows = build()
    with open(out, "w") as f:
        json.dump({"_note": "Six finished weddings by the same planner. Client names removed. Rupees.",
                   "past_weddings": rows}, f, indent=2)
    print(json.dumps(lessons(rows), indent=2))
