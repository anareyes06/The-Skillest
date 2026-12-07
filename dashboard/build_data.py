"""Build a local, de-identified dashboard snapshot from the four pipeline exports."""
import csv
import json
import math
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
SOURCES = {
    "ranked": "employee_joint_conformal_ranked.csv",
    "profiles": "employee_joint_behavior_summary.csv",
    "dyads": "graph_collusion_dyads.csv",
    "vouchers": "graph_voucher_reuse_alerts.csv",
}
FLAGS = {
    "voucher_check_rate_flag": "Discounted-ticket rate",
    "disc_checks_avg_tip_lift_flag": "Tip lift on discounted tickets",
    "avg_quid_pro_quo_index_flag": "Average quid-pro-quo index",
    "comp_void_gross_ratio_flag": "Combined comp and void ratio",
    "multi_emp_check_rate_flag": "Multi-employee ticket rate",
}


def boolean(value):
    if value not in {"True", "False"}:
        raise ValueError(f"Unexpected boolean {value!r}")
    return value == "True"


def integer(value):
    try:
        number = Decimal(value)
    except InvalidOperation as error:
        raise ValueError(f"Invalid integer {value!r}") from error
    if not number.is_finite() or number != number.to_integral_value():
        raise ValueError(f"Invalid integer {value!r}")
    return int(number)


def numeric(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite CSV value")
    return number


def read_source(name, keys, columns):
    path = ROOT.parent / "processed" / SOURCES[name]
    result = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = set(keys) | set(columns)
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path.name}: missing columns {', '.join(sorted(missing))}")
        for line, row in enumerate(reader, start=2):
            try:
                key = tuple(keys[field](row[field]) for field in keys)
                if key in result:
                    raise ValueError("duplicate key")
                result[key] = {
                    field: convert(row[field]) if row[field] else None
                    for field, convert in columns.items()
                }
            except (TypeError, ValueError, KeyError) as error:
                raise ValueError(f"{path.name}, line {line}: {error}") from error
    return result


def business_date(value):
    return date.fromisoformat(value).isoformat()


def pack(rows):
    rows = iter(rows)
    first = next(rows, None)
    if first is None:
        return {"columns": [], "rows": []}
    columns = list(first)
    return {"columns": columns, "rows": [
        list(first.values()), *([row[field] for field in columns] for row in rows)
    ]}


def build_snapshot():
    person_keys = {"location_id": int, "employee_id": integer}
    profile_columns = dict.fromkeys(
        ["gross_sales_sum", "disc_amount_sum", "void_amount_sum", "gratuity_sum",
         "disc_checks_avg_tip_lift", "disc_checks_avg_tip_gross", "avg_quid_pro_quo_index",
         "voucher_check_rate", "comp_void_gross_ratio", "multi_emp_check_rate",
         "joint_risk_score"], numeric
    )
    profile_columns.update(dict.fromkeys(
        ["total_checks", "paid_checks", "checks_with_discount", "checks_with_void",
         "joint_alert_flags"], int
    ))
    profile_columns.update(dict.fromkeys(FLAGS, boolean))
    profile_columns["Deleted"] = boolean
    ranked = read_source("ranked", person_keys, {
        **profile_columns, "bh_rank": int, "conformal_p_value": numeric,
        "conformal_p_interp": numeric, "bh_threshold": numeric, "fdr_q10_selected": boolean,
    })
    profiles = read_source("profiles", person_keys, profile_columns)
    dyads = read_source("dyads", {**person_keys, "manager_id": integer}, {
        **dict.fromkeys(["total_events", "discount_events", "void_events", "distinct_checks",
                         "distinct_days", "self_approved_events"], int),
        **dict.fromkeys(["total_amount", "emp_manager_concentration", "manager_emp_concentration",
                         "bipartite_affinity_score"], numeric),
    })
    vouchers = read_source("vouchers", {
        "location_id": int, "business_date": business_date, "discount_id": integer,
    }, {
        "discount_name": str,
        **dict.fromkeys(["redemptions_in_day", "distinct_checks", "distinct_employees",
                         "distinct_managers"], int),
        **dict.fromkeys(["total_discount_amount", "avg_paid_items", "avg_tip_to_gross",
                         "total_gratuity", "daily_redemptions_mod_z"], numeric),
    })

    eligible = {key for key, row in profiles.items()
                if row["total_checks"] >= 30 and row["gross_sales_sum"] >= 500}
    if eligible != ranked.keys():
        raise ValueError("Ranked keys differ from the eligible behavior profiles")
    ordered = sorted(ranked.items(), key=lambda item: item[1]["bh_rank"])
    if [row["bh_rank"] for _, row in ordered] != list(range(1, len(ordered) + 1)):
        raise ValueError("BH ranks are incomplete or duplicated")
    cutoff = max((row["bh_rank"] for _, row in ordered
                  if row["conformal_p_interp"] <= row["bh_threshold"]), default=0)
    for key, row in ordered:
        if any(row[field] != profiles[key][field] for field in profile_columns):
            raise ValueError("Employee exports disagree on a shared field")
        if row["joint_alert_flags"] != sum(row[field] is True for field in FLAGS):
            raise ValueError("Employee flag count disagrees with its indicators")
        if row["fdr_q10_selected"] is not (row["bh_rank"] <= cutoff):
            raise ValueError("Selected marker disagrees with the exported BH ranks and thresholds")

    identifiers = {employee for _, employee in profiles}
    for _, employee, manager in dyads:
        identifiers.update((employee, manager))
    aliases = {identifier: f"P-{index:05}" for index, identifier in enumerate(sorted(identifiers), 1)}
    employees = []
    peers = defaultdict(list)
    for loc, employee in sorted(eligible):
        row = profiles[loc, employee]
        if row["voucher_check_rate"] is not None:
            peers[loc].append(row["voucher_check_rate"])
    for (loc, employee), row in ordered:
        employees.append({"loc": loc, "caseId": aliases[employee], **row})
    selected = [row for row in employees if row["fdr_q10_selected"]]
    flag_distribution = Counter(row["joint_alert_flags"] for row in selected)

    return {
        "sources": {key: {"file": "processed/" + name, "rows": len(rows)}
                    for key, name, rows in (
                        ("ranked", SOURCES["ranked"], ranked), ("profiles", SOURCES["profiles"], profiles),
                        ("dyads", SOURCES["dyads"], dyads), ("vouchers", SOURCES["vouchers"], vouchers))},
        "summary": {
            "eligible": len(eligible), "selected": len(selected),
            "selectedPeople": len({row["caseId"] for row in selected}),
            "stores": len({loc for loc, _ in eligible}),
            "flagDistribution": dict(sorted(flag_distribution.items())),
            "flags": {field: sum(row[field] is True for row in selected) for field in FLAGS},
            "selfApprovalPairs": sum(row["self_approved_events"] > 0 for row in dyads.values()),
            "missingVoucherScore": sum(row["daily_redemptions_mod_z"] is None for row in vouchers.values()),
        },
        "flags": FLAGS,
        "peerMedians": {loc: {"median": median(values), "count": len(values)} for loc, values in peers.items()},
        "employees": employees,
        "dyads": pack({"loc": loc, "caseId": f"A-{index:05}", "employee": aliases[employee],
                   "manager": aliases[manager], **row}
                  for index, ((loc, employee, manager), row) in enumerate(dyads.items(), 1)),
        "vouchers": pack({"loc": loc, "caseId": f"V-{index:06}", "date": day, "discountId": code, **row}
                     for index, ((loc, day, code), row) in enumerate(vouchers.items(), 1)),
    }


def main():
    snapshot = build_snapshot()
    target = ROOT / "data" / "results.json"
    target.parent.mkdir(exist_ok=True)
    temporary = target.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(snapshot, handle, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    temporary.replace(target)
    print(json.dumps({"sources": snapshot["sources"], "summary": snapshot["summary"]}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError) as error:
        raise SystemExit(f"Dashboard snapshot was not updated: {error}")
