"""
Extracción y aplanamiento de dimensiones y eventos JSON desde restaurant_analytics.db,
con cálculo inicial de métricas y señales de anomalía por empleado y sucursal.

Salidas generadas en `processed/`:
- dim_locations.parquet / .csv
- dim_revenue_centers.parquet / .csv
- dim_employees.parquet / .csv (y tabla puente dim_employee_jobs.parquet)
- fact_discounts_flat.parquet / .csv (descuentos a nivel check y a nivel ItemsSold[])
- fact_voids_flat.parquet / .csv
- fact_payments_clean.parquet / .csv
- anomaly_employee_summary.parquet / .csv
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
import numpy as np
import pandas as pd


DB_PATH = Path("restaurant_analytics.db")
OUTPUT_DIR = Path("processed")
OUTPUT_DIR.mkdir(exist_ok=True)


def safe_json_loads(raw) -> dict | list | None:
    if raw is None:
        return None
    if isinstance(raw, (dict, list)):
        return raw
    s = str(raw).strip()
    if not s or s.lower() in {"nan", "none", "null"}:
        return None
    try:
        return json.loads(s)
    except Exception:
        return None


def to_float(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").astype("float64")


def extract_dimensions(conn: sqlite3.Connection) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    # 1. Locations
    loc_rows = conn.execute(
        "SELECT payload FROM raw_json_records WHERE record_type = 'locations'"
    ).fetchall()
    loc_records = [d for (raw,) in loc_rows if isinstance(d := safe_json_loads(raw), dict)]
    df_locations = pd.DataFrame(loc_records)
    if not df_locations.empty:
        df_locations["Id"] = pd.to_numeric(df_locations["Id"], errors="coerce").astype("Int64")
        df_locations["OpenDate"] = pd.to_datetime(df_locations.get("OpenDate"), errors="coerce")
        df_locations["ClosedDate"] = pd.to_datetime(df_locations.get("ClosedDate"), errors="coerce")
        df_locations = df_locations.drop_duplicates("Id", keep="first").sort_values("Id").reset_index(drop=True)

    # 2. Revenue Centers
    rc_rows = conn.execute(
        "SELECT payload FROM raw_json_records WHERE record_type = 'revenue_centers'"
    ).fetchall()
    rc_records = [d for (raw,) in rc_rows if isinstance(d := safe_json_loads(raw), dict)]
    df_rc = pd.DataFrame(rc_records)
    if not df_rc.empty:
        df_rc["Id"] = pd.to_numeric(df_rc["Id"], errors="coerce").astype("Int64")
        df_rc = df_rc.drop_duplicates("Id", keep="first").sort_values("Id").reset_index(drop=True)

    # 3. Employees + bridge table for JobID[]
    emp_rows = conn.execute(
        "SELECT payload FROM raw_json_records WHERE record_type = 'employees'"
    ).fetchall()
    emp_records = [d for (raw,) in emp_rows if isinstance(d := safe_json_loads(raw), dict)]
    df_emp = pd.DataFrame(emp_records)
    job_rows = []
    if not df_emp.empty:
        df_emp["Id"] = pd.to_numeric(df_emp["Id"], errors="coerce").astype("Int64")
        df_emp["LocationId"] = pd.to_numeric(df_emp.get("LocationId"), errors="coerce").astype("Int64")
        df_emp["HomeLocationId"] = pd.to_numeric(df_emp.get("HomeLocationId"), errors="coerce").astype("Int64")
        df_emp["PrimaryJobID"] = pd.to_numeric(df_emp.get("PrimaryJobID"), errors="coerce").astype("Int64")
        for _, r in df_emp.iterrows():
            emp_id = r.get("Id")
            jobs = r.get("JobID")
            if isinstance(jobs, list):
                for jid in jobs:
                    job_rows.append({"employee_id": emp_id, "job_id": jid})
        df_emp["job_count"] = df_emp["JobID"].apply(lambda x: len(x) if isinstance(x, list) else 0)
        df_emp_flat = df_emp.drop(columns=["JobID"], errors="ignore").drop_duplicates("Id", keep="first").reset_index(drop=True)
    else:
        df_emp_flat = pd.DataFrame()

    df_emp_jobs = pd.DataFrame(job_rows).drop_duplicates().reset_index(drop=True) if job_rows else pd.DataFrame(columns=["employee_id", "job_id"])
    return df_locations, df_rc, df_emp_flat, df_emp_jobs


def extract_discounts_and_voids(conn: sqlite3.Connection) -> tuple[pd.DataFrame, pd.DataFrame]:
    # fact_discounts
    disc_df = pd.read_sql_query(
        "SELECT location_id, business_date, check_id, discount_index, payload FROM fact_discounts",
        conn,
    )
    disc_expanded = []
    for row in disc_df.itertuples(index=False):
        p = safe_json_loads(row.payload) or {}
        disc_expanded.append({
            "location_id": row.location_id,
            "business_date": row.business_date,
            "check_id": row.check_id,
            "discount_index": row.discount_index,
            "discount_source": "fact_discounts",
            "item_id": pd.NA,
            "discount_id": p.get("DiscountId"),
            "discount_name": p.get("DiscountName"),
            "amount": p.get("Amount"),
            "employee_id": p.get("EmployeeId"),
            "manager_id": p.get("ManagerId"),
        })

    # Also collect nested ItemsSold[].Discounts[] from dt=% partitions
    dt_rows = conn.execute(
        "SELECT record_type, payload FROM raw_json_records WHERE record_type LIKE 'dt=%'"
    ).fetchall()
    for rtype, raw in dt_rows:
        p = safe_json_loads(raw)
        if not isinstance(p, dict):
            continue
        loc_id = p.get("LocationId")
        bdate = p.get("BusinessDate") or rtype.replace("dt=", "")
        chk_id = p.get("Id")
        for item in p.get("ItemsSold") or []:
            if not isinstance(item, dict):
                continue
            item_id = item.get("ItemId")
            for idx, d in enumerate(item.get("Discounts") or []):
                if not isinstance(d, dict):
                    continue
                disc_expanded.append({
                    "location_id": loc_id,
                    "business_date": bdate,
                    "check_id": chk_id,
                    "discount_index": idx,
                    "discount_source": "items_sold_nested",
                    "item_id": item_id,
                    "discount_id": d.get("DiscountId"),
                    "discount_name": d.get("DiscountName"),
                    "amount": d.get("Amount"),
                    "employee_id": d.get("EmployeeId"),
                    "manager_id": d.get("ManagerId"),
                })

    df_discounts = pd.DataFrame(disc_expanded)
    if not df_discounts.empty:
        df_discounts["business_date"] = pd.to_datetime(df_discounts["business_date"], errors="coerce")
        df_discounts["amount"] = to_float(df_discounts["amount"])
        df_discounts["employee_id"] = pd.to_numeric(df_discounts["employee_id"], errors="coerce").astype("Int64")
        df_discounts["manager_id"] = pd.to_numeric(df_discounts["manager_id"], errors="coerce").astype("Int64")
        df_discounts["self_approved"] = (
            df_discounts["employee_id"].notna()
            & df_discounts["manager_id"].notna()
            & (df_discounts["employee_id"] == df_discounts["manager_id"])
        )
        df_discounts["missing_manager"] = df_discounts["manager_id"].isna()

    # fact_voids
    void_df = pd.read_sql_query(
        "SELECT location_id, business_date, check_id, void_index, payload FROM fact_voids",
        conn,
    )
    void_expanded = []
    for row in void_df.itertuples(index=False):
        p = safe_json_loads(row.payload) or {}
        void_expanded.append({
            "location_id": row.location_id,
            "business_date": row.business_date,
            "check_id": row.check_id,
            "void_index": row.void_index,
            "item_id": p.get("ItemId"),
            "item_plu": p.get("ItemPLU"),
            "item_name": p.get("ItemName"),
            "quantity": p.get("Quantity"),
            "amount": p.get("Amount"),
            "void_category_id": p.get("VoidCategoryId"),
            "void_category_name": p.get("VoidCategoryName"),
            "employee_id": p.get("EmployeeId"),
            "manager_id": p.get("ManagerId"),
        })

    df_voids = pd.DataFrame(void_expanded)
    if not df_voids.empty:
        df_voids["business_date"] = pd.to_datetime(df_voids["business_date"], errors="coerce")
        df_voids["quantity"] = to_float(df_voids["quantity"])
        df_voids["amount"] = to_float(df_voids["amount"])
        df_voids["employee_id"] = pd.to_numeric(df_voids["employee_id"], errors="coerce").astype("Int64")
        df_voids["manager_id"] = pd.to_numeric(df_voids["manager_id"], errors="coerce").astype("Int64")
        df_voids["self_approved"] = (
            df_voids["employee_id"].notna()
            & df_voids["manager_id"].notna()
            & (df_voids["employee_id"] == df_voids["manager_id"])
        )
        df_voids["missing_manager"] = df_voids["manager_id"].isna()

    return df_discounts, df_voids


def modified_zscore(s: pd.Series) -> pd.Series:
    med = s.median()
    mad = (s - med).abs().median()
    if pd.isna(mad) or mad == 0:
        return pd.Series(np.nan, index=s.index)
    return 0.6745 * (s - med) / mad


def tukey_extreme_flag(s: pd.Series) -> pd.Series:
    q1 = s.quantile(0.25)
    q3 = s.quantile(0.75)
    iqr = q3 - q1
    upper = q3 + 3.0 * iqr
    return s > upper


def build_employee_anomaly_summary(
    conn: sqlite3.Connection,
    df_discounts: pd.DataFrame,
    df_voids: pd.DataFrame,
    df_emp: pd.DataFrame,
) -> pd.DataFrame:
    items = pd.read_sql_query(
        "SELECT location_id, business_date, check_id, employee_id, quantity, sold_price, item_name FROM fact_check_items",
        conn,
    )
    items["quantity"] = to_float(items["quantity"])
    items["sold_price"] = to_float(items["sold_price"])
    items["line_gross"] = items["quantity"] * items["sold_price"]
    items["is_non_pos_qty"] = items["quantity"] <= 0
    items["is_neg_price"] = items["sold_price"] < 0
    items["is_nc_modifier"] = items["item_name"].astype(str).str.startswith("N/C", na=False)
    items["is_zero_non_nc"] = (items["sold_price"] == 0) & (~items["is_nc_modifier"])

    emp_items = items.groupby(["location_id", "employee_id"], as_index=False).agg(
        total_lines=("check_id", "count"),
        distinct_checks=("check_id", "nunique"),
        gross_line_sales=("line_gross", "sum"),
        non_pos_qty_lines=("is_non_pos_qty", "sum"),
        neg_price_lines=("is_neg_price", "sum"),
        zero_non_nc_lines=("is_zero_non_nc", "sum"),
    )

    # Payments if present
    payments = pd.read_sql_query(
        "SELECT location_id, check_id, employee_id, amount, gratuity, is_cash_debit, is_gift_card FROM fact_payments",
        conn,
    )
    if not payments.empty:
        payments["amount"] = to_float(payments["amount"])
        payments["gratuity"] = to_float(payments["gratuity"])
        payments["cash_amt"] = np.where(payments["is_cash_debit"].astype(bool), payments["amount"], 0.0)
        payments["gc_amt"] = np.where(payments["is_gift_card"].astype(bool), payments["amount"], 0.0)
        emp_pay = payments.groupby(["location_id", "employee_id"], as_index=False).agg(
            pay_count=("check_id", "count"),
            pay_amount_sum=("amount", "sum"),
            gratuity_sum=("gratuity", "sum"),
            cash_amount_sum=("cash_amt", "sum"),
            gift_card_amount_sum=("gc_amt", "sum"),
        )
    else:
        emp_pay = pd.DataFrame(columns=["location_id", "employee_id"])

    # Discounts & Voids by employee
    if not df_discounts.empty:
        emp_disc = df_discounts.groupby(["location_id", "employee_id"], as_index=False).agg(
            disc_count=("amount", "count"),
            disc_amount_sum=("amount", "sum"),
            disc_self_approved=("self_approved", "sum"),
        )
    else:
        emp_disc = pd.DataFrame(columns=["location_id", "employee_id"])

    if not df_voids.empty:
        emp_void = df_voids.groupby(["location_id", "employee_id"], as_index=False).agg(
            void_count=("amount", "count"),
            void_amount_sum=("amount", "sum"),
            void_self_approved=("self_approved", "sum"),
        )
    else:
        emp_void = pd.DataFrame(columns=["location_id", "employee_id"])

    summary = emp_items.copy()
    for part in (emp_pay, emp_disc, emp_void):
        if not part.empty:
            summary = summary.merge(part, on=["location_id", "employee_id"], how="left")

    for col in [
        "pay_count", "pay_amount_sum", "gratuity_sum", "cash_amount_sum", "gift_card_amount_sum",
        "disc_count", "disc_amount_sum", "disc_self_approved",
        "void_count", "void_amount_sum", "void_self_approved",
    ]:
        if col not in summary.columns:
            summary[col] = 0.0
        summary[col] = summary[col].fillna(0.0)

    if not df_emp.empty and "Id" in df_emp.columns:
        emp_dim_cols = [c for c in ["Id", "Name", "PrimaryJobID", "Deleted", "Borrowed"] if c in df_emp.columns]
        summary = summary.merge(
            df_emp[emp_dim_cols].rename(columns={"Id": "employee_id", "Name": "employee_name"}),
            on="employee_id",
            how="left",
        )

    denom_sales = summary["gross_line_sales"].replace(0, np.nan)
    summary["non_pos_qty_rate"] = summary["non_pos_qty_lines"] / summary["total_lines"].replace(0, np.nan)
    summary["neg_price_rate"] = summary["neg_price_lines"] / summary["total_lines"].replace(0, np.nan)
    summary["zero_non_nc_rate"] = summary["zero_non_nc_lines"] / summary["total_lines"].replace(0, np.nan)
    summary["comp_void_sales_ratio"] = (summary["disc_amount_sum"] + summary["void_amount_sum"]) / denom_sales
    summary["cash_share"] = np.where(
        summary["pay_amount_sum"] > 0,
        summary["cash_amount_sum"] / summary["pay_amount_sum"].replace(0, np.nan),
        np.nan,
    )
    summary["tip_rate"] = np.where(
        (summary["pay_amount_sum"] - summary["gratuity_sum"]) > 0,
        summary["gratuity_sum"] / (summary["pay_amount_sum"] - summary["gratuity_sum"]).replace(0, np.nan),
        np.nan,
    )

    # Peer scoring within location_id for employees with >= 30 checks
    eligible = summary["distinct_checks"] >= 30
    for metric in ["non_pos_qty_rate", "neg_price_rate", "zero_non_nc_rate", "comp_void_sales_ratio"]:
        s = summary[metric].fillna(0.0)
        mz = pd.Series(np.nan, index=summary.index)
        mz.loc[eligible] = s.loc[eligible].groupby(summary.loc[eligible, "location_id"]).transform(modified_zscore)
        tukey = pd.Series(False, index=summary.index)
        tukey.loc[eligible] = s.loc[eligible].groupby(summary.loc[eligible, "location_id"]).transform(tukey_extreme_flag).fillna(False)
        summary[f"{metric}_mod_z"] = mz
        summary[f"{metric}_tukey_ext"] = (mz.abs() > 3.5) | tukey

    flag_cols = [c for c in summary.columns if c.endswith("_tukey_ext")]
    summary["alert_flags_count"] = summary[flag_cols].sum(axis=1).astype(int)
    summary = summary.sort_values(
        ["alert_flags_count", "comp_void_sales_ratio", "non_pos_qty_rate"],
        ascending=[False, False, False],
    ).reset_index(drop=True)
    return summary


def main() -> None:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"No se encontró {DB_PATH.resolve()}")

    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        df_loc, df_rc, df_emp, df_emp_jobs = extract_dimensions(conn)
        df_disc, df_voids = extract_discounts_and_voids(conn)
        df_summary = build_employee_anomaly_summary(conn, df_disc, df_voids, df_emp)
    finally:
        conn.close()

    exports = {
        "dim_locations": df_loc,
        "dim_revenue_centers": df_rc,
        "dim_employees": df_emp,
        "dim_employee_jobs": df_emp_jobs,
        "fact_discounts_flat": df_disc,
        "fact_voids_flat": df_voids,
        "anomaly_employee_summary": df_summary,
    }
    for name, df in exports.items():
        df.to_csv(OUTPUT_DIR / f"{name}.csv", index=False)
        try:
            df.to_parquet(OUTPUT_DIR / f"{name}.parquet", index=False)
        except Exception:
            pass
        print(f"{name}: {len(df):,} filas")


if __name__ == "__main__":
    main()
