"""Generate the synthetic SQLite data set: customers, transactions, destinations and risk flags.

Everything is seeded, so `make data` produces the same ops.db on every machine.
A handful of cases are planted on purpose (W-1042, C-0311, C-0127, ...) so the
demo and the eval questions have known answers.

Usage: python -m ops_copilot.generate_data
"""

# In plain English: creates a fake but realistic data set for a fictional exchange: customers,
# their bank accounts and wallets, 2,000 transactions and risk alerts. "Seeded" random numbers
# mean everyone who runs it gets exactly the same data, so the eval answers never change.
from __future__ import annotations

import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from .config import Settings, get_settings

# The database layout: four tables. The comments inside describe each column.
SCHEMA = """
CREATE TABLE customers (
    customer_id      TEXT PRIMARY KEY,          -- C-0001
    full_name        TEXT NOT NULL,
    country          TEXT NOT NULL,             -- ISO-2
    occupation       TEXT NOT NULL,
    onboarded_at     TEXT NOT NULL,
    kyc_status       TEXT NOT NULL,             -- verified | pending | refresh_due | rejected
    kyc_tier         INTEGER NOT NULL,          -- 1 basic, 2 standard, 3 enhanced
    last_kyc_review  TEXT NOT NULL,
    pep              INTEGER NOT NULL DEFAULT 0,
    risk_rating      TEXT NOT NULL,             -- low | medium | high
    risk_score       INTEGER NOT NULL           -- 0-100
);

CREATE TABLE destinations (
    customer_id  TEXT NOT NULL REFERENCES customers(customer_id),
    destination  TEXT NOT NULL,                 -- masked bank account or wallet address
    kind         TEXT NOT NULL,                 -- bank | wallet
    added_at     TEXT NOT NULL,
    PRIMARY KEY (customer_id, destination)
);

CREATE TABLE transactions (
    txn_id       TEXT PRIMARY KEY,              -- D-1000 deposit, W-1000 withdrawal, T-1000 trade
    customer_id  TEXT NOT NULL REFERENCES customers(customer_id),
    txn_type     TEXT NOT NULL,                 -- deposit | withdrawal | trade
    asset        TEXT NOT NULL,                 -- SGD | USDT | USDC | BTC | ETH
    amount       REAL NOT NULL,                 -- in asset units
    amount_sgd   REAL NOT NULL,
    rail         TEXT NOT NULL,                 -- FAST | PayNow | bank_wire | on_chain | internal
    destination  TEXT,                          -- withdrawals only
    status       TEXT NOT NULL,                 -- completed | pending | held | rejected | reversed
    hold_reason  TEXT,                          -- set when the payment was ever held
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE TABLE risk_flags (
    flag_id      TEXT PRIMARY KEY,              -- F-0001
    customer_id  TEXT NOT NULL REFERENCES customers(customer_id),
    txn_id       TEXT REFERENCES transactions(txn_id),
    rule_code    TEXT NOT NULL,                 -- TM-01 .. TM-08, see aml-transaction-monitoring.md
    severity     TEXT NOT NULL,                 -- low | medium | high
    status       TEXT NOT NULL,                 -- open | escalated | cleared
    created_at   TEXT NOT NULL,
    note         TEXT NOT NULL
);

CREATE INDEX ix_txn_customer ON transactions(customer_id);
CREATE INDEX ix_txn_created ON transactions(created_at);
CREATE INDEX ix_flags_customer ON risk_flags(customer_id);
"""

# Name lists and other ingredients for making up customers.
FIRST = ["Wei Ling", "Arjun", "Siti", "Daniel", "Mei Hua", "Ravi", "Nur Aisyah", "Jun Jie", "Priya", "Marcus",
         "Hui Min", "Farhan", "Grace", "Kenji", "Anh", "Rizal", "Sofia", "Ethan", "Lakshmi", "Bao"]
LAST = ["Tan", "Lim", "Ng", "Wong", "Kumar", "Rahman", "Lee", "Chua", "Goh", "Nair",
        "Santos", "Nguyen", "Halim", "Ong", "Teo", "Pillai", "Koh", "Reyes", "Yeo", "Ismail"]
COUNTRIES = ["SG"] * 14 + ["MY", "MY", "ID", "PH", "VN", "AU", "GB"]
OCCUPATIONS = ["Software engineer", "Accountant", "Teacher", "Business owner", "Nurse", "Student",
               "Sales manager", "Freelance consultant", "Civil servant", "Trader", "Retiree", "Designer"]
# Fixed prices used to convert crypto amounts into Singapore dollars.
ASSET_PRICE_SGD = {"SGD": 1.0, "USDT": 1.335, "USDC": 1.335, "BTC": 128_000.0, "ETH": 4_650.0}

LARGE_WITHDRAWAL_SGD = 10_000
# How often KYC (know-your-customer) files must be refreshed, by risk level, per kyc-periodic-review.md.
REVIEW_DAYS = {"high": 365, "medium": 730, "low": 1095}  # kyc-periodic-review.md


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _wallet(rng: random.Random) -> str:
    return "0x" + "".join(rng.choice("0123456789abcdef") for _ in range(6)) + "..." + \
        "".join(rng.choice("0123456789abcdef") for _ in range(4))


def _bank(rng: random.Random) -> str:
    return f"{rng.choice(['DBS', 'OCBC', 'UOB', 'Maybank', 'HSBC'])} ****{rng.randint(1000, 9999)}"


def _risk_rating(score: int) -> str:
    return "high" if score >= 70 else "medium" if score >= 40 else "low"


# Builds the database from scratch.
def build(settings: Settings | None = None, db_path: Path | None = None) -> Path:
    s = settings or get_settings()
    # A random-number generator started from a fixed seed, so results are repeatable.
    rng = random.Random(s.data.seed)
    as_of = datetime.fromisoformat(s.data.as_of_date).replace(hour=23, minute=59, second=59)
    start = as_of - timedelta(days=90)
    out = Path(db_path or s.path(s.data.db_path))
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()

    con = sqlite3.connect(out)
    con.executescript(SCHEMA)

    # ---- customers -------------------------------------------------------------
    # --- Customers: random names, countries, risk scores and KYC dates ---
    customers = []
    for i in range(1, s.data.n_customers + 1):
        cid = f"C-{i:04d}"
        onboarded = as_of - timedelta(days=rng.randint(120, 1500))
        last_review = onboarded + timedelta(days=rng.randint(0, max(1, (as_of - onboarded).days)))
        score = max(0, min(100, int(rng.gauss(32, 16))))
        overdue = (as_of - last_review).days > REVIEW_DAYS[_risk_rating(score)]
        kyc_status = "refresh_due" if overdue else rng.choices(["verified", "pending"], [0.96, 0.04])[0]
        customers.append({
            "customer_id": cid,
            "full_name": f"{rng.choice(FIRST)} {rng.choice(LAST)}",
            "country": rng.choice(COUNTRIES),
            "occupation": rng.choice(OCCUPATIONS),
            "onboarded_at": _ts(onboarded),
            "kyc_status": kyc_status,
            "kyc_tier": rng.choices([1, 2, 3], [0.3, 0.6, 0.1])[0],
            "last_kyc_review": _ts(last_review),
            "pep": 0,
            "risk_rating": _risk_rating(score),
            "risk_score": score,
        })
    cust = {c["customer_id"]: c for c in customers}

    # Planted customer profiles.
    # Overwrite a few customers with hand-written profiles used by the demo and eval questions.
    cust["C-0311"].update(full_name="Daniel Koh", country="SG", occupation="Freelance consultant",
                          onboarded_at="2023-03-14 10:12:00", kyc_status="refresh_due", kyc_tier=2,
                          last_kyc_review="2024-11-02 15:40:00", risk_rating="high", risk_score=78)
    cust["C-0127"].update(full_name="Siti Rahman", country="SG", occupation="Business owner",
                          kyc_status="verified", kyc_tier=2, last_kyc_review="2026-02-11 09:00:00",
                          risk_rating="high", risk_score=72)
    cust["C-0088"].update(full_name="Ravi Nair", country="SG", occupation="Accountant",
                          kyc_status="verified", kyc_tier=2, last_kyc_review="2026-06-20 11:30:00",
                          risk_rating="medium", risk_score=45)
    cust["C-0205"].update(full_name="Grace Santos", country="PH", occupation="Civil servant", pep=1,
                          kyc_status="verified", kyc_tier=3, last_kyc_review="2026-09-01 10:00:00",
                          risk_rating="high", risk_score=81)
    cust["C-0042"].update(full_name="Marcus Teo", country="SG", occupation="Retiree",
                          onboarded_at="2022-01-10 08:00:00", kyc_status="verified", kyc_tier=2,
                          last_kyc_review="2025-01-15 10:00:00", risk_rating="medium", risk_score=52)
    cust["C-0019"].update(full_name="Mei Hua Lim", country="SG", occupation="Teacher",
                          kyc_status="verified", kyc_tier=2, last_kyc_review="2026-05-05 10:00:00",
                          risk_rating="low", risk_score=12)

    # ---- destinations ----------------------------------------------------------
    # --- Destinations: each customer's bank account and (sometimes) crypto wallet ---
    destinations: dict[str, list[tuple[str, str, str]]] = {}
    for c in customers:
        onb = datetime.fromisoformat(c["onboarded_at"])
        ds = [(_bank(rng), "bank", _ts(onb + timedelta(days=1)))]
        if rng.random() < 0.6:
            ds.append((_wallet(rng), "wallet", _ts(onb + timedelta(days=rng.randint(2, 60)))))
        destinations[c["customer_id"]] = ds

    # ---- planted transactions ----------------------------------------------------
    # --- Planted cases: hand-made transactions and alerts with known answers ---
    planted: list[dict] = []
    flags: list[dict] = []

    def txn(tid, cid, ttype, asset, amount, rail, created, status="completed", dest=None, hold=None,
            updated=None):
        planted.append({
            "txn_id": tid, "customer_id": cid, "txn_type": ttype, "asset": asset,
            "amount": round(amount, 8 if asset in ("BTC", "ETH") else 2),
            "amount_sgd": round(amount * ASSET_PRICE_SGD[asset], 2), "rail": rail,
            "destination": dest, "status": status, "hold_reason": hold,
            "created_at": created, "updated_at": updated or created,
        })

    def flag(cid, tid, rule, sev, status, created, note):
        flags.append({"customer_id": cid, "txn_id": tid, "rule_code": rule, "severity": sev,
                      "status": status, "created_at": created, "note": note})

    # W-1042: the demo case. Large USDT withdrawal to a wallet added 19 hours earlier,
    # same day as a S$19,000 FAST deposit, KYC refresh overdue.
    # W-1042 is the star of the demo: a big USDT withdrawal to a wallet added the evening before,
    # on the same day as a S$19,000 deposit, from a customer whose KYC review is overdue.
    new_wallet = "0x9f3a1c...7be2"
    destinations["C-0311"].append((new_wallet, "wallet", "2026-12-07 19:41:00"))
    txn("D-1311", "C-0311", "deposit", "SGD", 19_000, "FAST", "2026-12-08 09:05:00")
    txn("T-1311", "C-0311", "trade", "USDT", 13_900, "internal", "2026-12-08 09:20:00")
    txn("W-1042", "C-0311", "withdrawal", "USDT", 13_900, "on_chain", "2026-12-08 14:22:00",
        status="held", dest=new_wallet, hold="LARGE_WITHDRAWAL,NEW_DESTINATION,KYC_REFRESH_DUE")
    flag("C-0311", "W-1042", "TM-01", "medium", "open", "2026-12-08 14:22:05",
         "Withdrawal of S$18,556.50 is at or above the S$10,000 review threshold.")
    flag("C-0311", "W-1042", "TM-03", "high", "open", "2026-12-08 14:22:05",
         "Destination wallet 0x9f3a1c...7be2 was added 18h41m before the withdrawal (rule: 48h).")
    flag("C-0311", "W-1042", "TM-05", "high", "open", "2026-12-08 14:22:06",
         "S$19,000 FAST deposit D-1311 at 09:05 converted to USDT and withdrawn the same day.")
    flag("C-0311", None, "KYC-REFRESH", "medium", "open", "2025-11-02 00:00:00",
         "Periodic KYC review overdue: last review 2024-11-02, high-risk customers are reviewed yearly.")
    # Older, cleared history for C-0311.
    flag("C-0311", None, "TM-02", "low", "cleared", "2026-10-03 11:00:00",
         "Six withdrawals in 24h; cleared after customer explained payroll to contractors.")

    # C-0127: structuring, three deposits just under S$10,000 within five days.
    for tid, amt, day in [("D-1127", 9_500, "2026-12-01 10:15:00"), ("D-1128", 9_800, "2026-12-03 16:40:00"),
                          ("D-1129", 9_700, "2026-12-05 12:05:00")]:
        txn(tid, "C-0127", "deposit", "SGD", amt, "PayNow", day)
    flag("C-0127", "D-1129", "TM-04", "high", "escalated", "2026-12-05 12:05:10",
         "Three deposits between S$9,000 and S$9,999 within 7 days (S$29,000 total). Escalated to Compliance.")

    # C-0088: possible sanctions name match, withdrawal held for screening.
    txn("W-1088", "C-0088", "withdrawal", "SGD", 4_200, "bank_wire", "2026-12-09 10:30:00",
        status="held", dest=destinations["C-0088"][0][0], hold="SANCTIONS_HIT")
    flag("C-0088", "W-1088", "TM-07", "high", "open", "2026-12-09 10:30:02",
         "Beneficiary name 82% fuzzy match to a listed person; awaiting L2 screening review.")

    # C-0205: PEP sending USDC to an unhosted wallet without travel-rule originator data.
    pep_wallet = _wallet(rng)
    destinations["C-0205"].append((pep_wallet, "wallet", "2026-10-02 09:00:00"))
    txn("W-1205", "C-0205", "withdrawal", "USDC", 2_400, "on_chain", "2026-12-09 17:10:00",
        status="held", dest=pep_wallet, hold="TRAVEL_RULE_MISSING")
    flag("C-0205", "W-1205", "TRAVEL-RULE", "medium", "open", "2026-12-09 17:10:03",
         "Transfer of S$3,204 is above S$1,500 and beneficiary information is incomplete.")

    # C-0042: dormant account reactivated with a large withdrawal.
    txn("W-1043", "C-0042", "withdrawal", "SGD", 7_500, "FAST", "2026-12-06 08:45:00",
        status="completed", dest=destinations["C-0042"][0][0], hold="DORMANT_REACTIVATION",
        updated="2026-12-06 15:10:00")
    flag("C-0042", "W-1043", "TM-08", "medium", "cleared", "2026-12-06 08:45:03",
         "First activity in 212 days. Customer verified by phone call; released 15:10.")

    # C-0019: low-risk, a few ordinary payments.
    txn("D-1019", "C-0019", "deposit", "SGD", 1_200, "PayNow", "2026-11-28 20:00:00")
    txn("T-1019", "C-0019", "trade", "BTC", 0.009, "internal", "2026-11-28 20:05:00")

    planted_ids = {t["txn_id"] for t in planted}
    special = {"C-0311", "C-0127", "C-0088", "C-0205", "C-0042", "C-0019"}

    # ---- random transactions ----------------------------------------------------
    # --- Random background transactions (the other ~1,990) ---
    counters = {"deposit": 1000, "withdrawal": 1000, "trade": 1000}
    prefix = {"deposit": "D", "withdrawal": "W", "trade": "T"}

    def next_id(ttype: str) -> str:
        while True:
            tid = f"{prefix[ttype]}-{counters[ttype]}"
            counters[ttype] += 1
            if tid not in planted_ids:
                return tid

    pool = [c for c in customers if c["customer_id"] not in special]
    rows = []
    n_random = s.data.n_transactions - len(planted)
    # Each transaction: random customer, type, date in the last 90 days and a realistic amount.
    for _ in range(n_random):
        c = rng.choice(pool)
        ttype = rng.choices(["deposit", "withdrawal", "trade"], [0.36, 0.30, 0.34])[0]
        created = start + timedelta(seconds=rng.randint(0, int((as_of - start).total_seconds())))
        amount_sgd = min(150_000.0, round(rng.lognormvariate(7.6, 1.15), 2))
        if ttype == "deposit":
            asset, rail = "SGD", rng.choice(["FAST", "PayNow", "PayNow", "bank_wire"])
            dest = None
        elif ttype == "trade":
            asset, rail, dest = rng.choice(["BTC", "ETH", "USDT", "USDC"]), "internal", None
        else:
            asset = rng.choices(["SGD", "USDT", "USDC", "BTC", "ETH"], [0.5, 0.2, 0.1, 0.1, 0.1])[0]
            rail = rng.choice(["FAST", "bank_wire"]) if asset == "SGD" else "on_chain"
            kinds = [d for d in destinations[c["customer_id"]] if d[1] == ("bank" if asset == "SGD" else "wallet")]
            if not kinds:
                w = (_wallet(rng), "wallet", _ts(created - timedelta(days=rng.randint(3, 40))))
                destinations[c["customer_id"]].append(w)
                kinds = [w]
            dest = rng.choice(kinds)[0]
        amount = amount_sgd / ASSET_PRICE_SGD[asset]

        status, hold, updated = "completed", None, created + timedelta(minutes=rng.randint(0, 30))
        age_h = (as_of - created).total_seconds() / 3600
        # Apply the same hold rules the procedure documents describe, so data and policy agree:
        # large withdrawals are held; recent ones are still on hold, older ones were released or rejected.
        if ttype == "withdrawal" and amount_sgd >= LARGE_WITHDRAWAL_SGD:
            hold = "LARGE_WITHDRAWAL"
            if age_h < 72:
                status, updated = "held", created
            else:
                status = rng.choices(["completed", "rejected"], [0.9, 0.1])[0]
                updated = created + timedelta(hours=rng.randint(2, 30))
        elif ttype == "withdrawal" and c["kyc_status"] == "refresh_due" and amount_sgd > 1_000:
            hold = "KYC_REFRESH_DUE"
            if age_h < 72:
                status, updated = "held", created
        elif ttype == "withdrawal" and rng.random() < 0.03:
            hold = "VELOCITY"
            status = "held" if age_h < 48 else "completed"
        elif ttype == "deposit" and rng.random() < 0.01:
            status = "reversed"
        elif age_h < 2 and ttype != "trade":
            status = "pending"
        rows.append({
            "txn_id": next_id(ttype), "customer_id": c["customer_id"], "txn_type": ttype, "asset": asset,
            "amount": round(amount, 8 if asset in ("BTC", "ETH") else 2), "amount_sgd": amount_sgd,
            "rail": rail, "destination": dest, "status": status, "hold_reason": hold,
            "created_at": _ts(created), "updated_at": _ts(updated),
        })
        if hold == "LARGE_WITHDRAWAL":
            flag(c["customer_id"], rows[-1]["txn_id"], "TM-01", "medium",
                 "open" if status == "held" else "cleared", _ts(created),
                 f"Withdrawal of S${amount_sgd:,.2f} is at or above the S$10,000 review threshold.")
        elif hold == "VELOCITY":
            flag(c["customer_id"], rows[-1]["txn_id"], "TM-02", "low",
                 "open" if status == "held" else "cleared", _ts(created),
                 "More than five withdrawals or over S$20,000 withdrawn in 24 hours.")

    # Sort everything by date, number the risk alerts, and write it all to the database.
    all_txns = rows + planted
    all_txns.sort(key=lambda t: t["created_at"])
    flags.sort(key=lambda f: f["created_at"])
    for i, f in enumerate(flags, 1):
        f["flag_id"] = f"F-{i:04d}"

    con.executemany("INSERT INTO customers VALUES (:customer_id,:full_name,:country,:occupation,:onboarded_at,"
                    ":kyc_status,:kyc_tier,:last_kyc_review,:pep,:risk_rating,:risk_score)", customers)
    con.executemany("INSERT INTO destinations VALUES (?,?,?,?)",
                    [(cid, d, k, a) for cid, ds in destinations.items() for d, k, a in ds])
    con.executemany("INSERT INTO transactions VALUES (:txn_id,:customer_id,:txn_type,:asset,:amount,:amount_sgd,"
                    ":rail,:destination,:status,:hold_reason,:created_at,:updated_at)", all_txns)
    con.executemany("INSERT INTO risk_flags VALUES (:flag_id,:customer_id,:txn_id,:rule_code,:severity,:status,"
                    ":created_at,:note)", flags)
    con.commit()
    con.close()
    return out


def main() -> None:
    out = build()
    con = sqlite3.connect(out)
    counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("customers", "destinations", "transactions", "risk_flags")}
    con.close()
    print(f"Wrote {out}: " + ", ".join(f"{v} {k}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
