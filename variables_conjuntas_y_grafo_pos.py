"""
Módulo de variables conjuntas descuento–propina (Malicious Sweethearting) y análisis
relacional en grafo (Empleado — Ticket — Descuento/Anulación — Aprobador) sobre
`restaurant_analytics.db` y los datasets procesados en `processed/`.

Correcciones incorporadas:
1. Higiene de propinas y cuadre contable:
   - Se contabilizan explícitamente propinas negativas (`neg_gratuity_count`, `neg_gratuity_sum`)
     y se acota `tip_to_gross_ratio` / `tip_to_net_ratio` en rangos operativos razonables
     para evitar que propinas negativas o denominadores ínfimos distorsionen el perfil.
   - Se calcula la brecha de cuadre neto (`net_items_sales + tax_total - disc_amount_sum`
     vs. `pay_amount_sum - gratuity_sum`).
2. Filtro operativo de consumo pagado (`paid_item_count > 0` y `gross_subtotal_est > 1.0`):
   - Evita que tickets de solo modificadores/ajustes o anulaciones (`paid_item_count == 0`)
     inflen artificialmente el `quid_pro_quo_index` a nivel ticket.
3. Puntuación conformal desempatada:
   - Se exporta tanto `conformal_p_value` estándar como `conformal_p_interp` (con interpolación
     de empates en la cola superior) para mantener el ordenamiento fino en los casos más extremos.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
import numpy as np
import pandas as pd


DB_PATH = Path("restaurant_analytics.db")
PROCESSED_DIR = Path("processed")
PROCESSED_DIR.mkdir(exist_ok=True)


def load_processed_or_sql(name: str, conn: sqlite3.Connection | None = None, sql: str | None = None) -> pd.DataFrame:
    pq = PROCESSED_DIR / f"{name}.parquet"
    csv = PROCESSED_DIR / f"{name}.csv"
    if pq.exists():
        return pd.read_parquet(pq)
    if csv.exists():
        return pd.read_csv(csv)
    if conn is not None:
        query = sql or f'SELECT * FROM "{name}"'
        try:
            return pd.read_sql_query(query, conn)
        except Exception:
            return pd.DataFrame()
    return pd.DataFrame()


def save_df(df: pd.DataFrame, name: str) -> None:
    df.to_csv(PROCESSED_DIR / f"{name}.csv", index=False)
    try:
        df.to_parquet(PROCESSED_DIR / f"{name}.parquet", index=False)
    except Exception:
        pass
    print(f"[OK] {name}: {len(df):,} filas x {df.shape[1]} cols")


def modified_zscore(s: pd.Series) -> pd.Series:
    med = s.median()
    mad = (s - med).abs().median()
    if pd.isna(mad) or mad == 0:
        return pd.Series(np.nan, index=s.index)
    return 0.6745 * (s - med) / mad


def extract_ticket_timestamps(conn: sqlite3.Connection) -> pd.DataFrame:
    """Extrae OpenTime, CloseTime, TableName y TrafficCount desde raw_json_records[dt=*]."""
    cur = conn.execute(
        "SELECT record_type, payload FROM raw_json_records WHERE record_type LIKE 'dt=%'"
    )
    rows = []
    for rtype, raw in cur:
        if not raw:
            continue
        try:
            p = json.loads(raw)
        except Exception:
            continue
        if not isinstance(p, dict):
            continue
        rows.append({
            "location_id": p.get("LocationId"),
            "business_date": str(p.get("BusinessDate") or rtype.replace("dt=", ""))[:10],
            "check_id": p.get("Id"),
            "open_time": p.get("OpenTime"),
            "close_time": p.get("CloseTime"),
            "table_name": p.get("TableName"),
            "traffic_count": p.get("TrafficCount"),
            "service_charge": p.get("ServiceCharge"),
        })
    df_ts = pd.DataFrame(rows)
    if df_ts.empty:
        return df_ts
    df_ts["location_id"] = pd.to_numeric(df_ts["location_id"], errors="coerce").astype("Int64")
    df_ts["check_id"] = pd.to_numeric(df_ts["check_id"], errors="coerce").astype("Int64")
    df_ts["open_dt"] = pd.to_datetime(df_ts["open_time"], errors="coerce")
    df_ts["close_dt"] = pd.to_datetime(df_ts["close_time"], errors="coerce")
    df_ts["check_duration_min"] = (df_ts["close_dt"] - df_ts["open_dt"]).dt.total_seconds() / 60.0
    df_ts["close_hour"] = df_ts["close_dt"].dt.hour + df_ts["close_dt"].dt.minute / 60.0
    df_ts["is_late_close"] = df_ts["close_dt"].dt.hour.isin([22, 23, 0, 1, 2, 3])
    return df_ts.drop_duplicates(["location_id", "business_date", "check_id"], keep="first")


def build_joint_check_features(
    conn: sqlite3.Connection,
    df_disc: pd.DataFrame,
    df_voids: pd.DataFrame,
    df_loc: pd.DataFrame,
) -> pd.DataFrame:
    """Construye tabla nivel ticket con variables conjuntas descuento–propina–contexto."""
    checks = load_processed_or_sql(
        "fact_checks_clean",
        conn,
        "SELECT location_id, business_date, check_id, revenue_center_id, tax_total, payment_total FROM fact_checks",
    )
    checks["business_date"] = checks["business_date"].astype(str).str[:10]
    checks["tax_total"] = pd.to_numeric(checks["tax_total"], errors="coerce").fillna(0.0)
    checks["payment_total"] = pd.to_numeric(checks["payment_total"], errors="coerce").fillna(0.0)

    items_chk = pd.read_sql_query(
        """
        SELECT location_id,
               SUBSTR(CAST(business_date AS TEXT), 1, 10) AS business_date,
               check_id,
               MIN(employee_id) AS primary_item_employee_id,
               COUNT(DISTINCT employee_id) AS distinct_item_employees,
               COUNT(*) AS item_line_count,
               SUM(CASE WHEN LOWER(TRIM(CAST(item_name AS TEXT))) NOT LIKE 'n/c%' AND CAST(sold_price AS REAL) > 0 THEN 1 ELSE 0 END) AS paid_item_count,
               SUM(CAST(quantity AS REAL) * CAST(sold_price AS REAL)) AS net_items_sales,
               SUM(CASE WHEN CAST(quantity AS REAL) <= 0 THEN 1 ELSE 0 END) AS non_pos_qty_lines,
               SUM(CASE WHEN CAST(sold_price AS REAL) < 0 THEN 1 ELSE 0 END) AS neg_price_lines
        FROM fact_check_items
        GROUP BY location_id, SUBSTR(CAST(business_date AS TEXT), 1, 10), check_id
        """,
        conn,
    )

    pay_chk = pd.read_sql_query(
        """
        SELECT location_id,
               SUBSTR(CAST(business_date AS TEXT), 1, 10) AS business_date,
               check_id,
               MIN(employee_id) AS payment_employee_id,
               COUNT(DISTINCT employee_id) AS distinct_pay_employees,
               COUNT(*) AS payment_count,
               SUM(CAST(amount AS REAL)) AS pay_amount_sum,
               SUM(CAST(gratuity AS REAL)) AS gratuity_sum,
               SUM(CASE WHEN CAST(gratuity AS REAL) < 0 THEN 1 ELSE 0 END) AS neg_gratuity_count,
               SUM(CASE WHEN CAST(gratuity AS REAL) < 0 THEN CAST(gratuity AS REAL) ELSE 0.0 END) AS neg_gratuity_sum,
               SUM(CASE WHEN is_cash_debit = 1 THEN CAST(amount AS REAL) ELSE 0.0 END) AS cash_amount_sum,
               SUM(CASE WHEN is_gift_card = 1 THEN CAST(amount AS REAL) ELSE 0.0 END) AS gift_card_amount_sum
        FROM fact_payments
        GROUP BY location_id, SUBSTR(CAST(business_date AS TEXT), 1, 10), check_id
        """,
        conn,
    )

    if not df_disc.empty:
        d = df_disc.copy()
        d["business_date"] = d["business_date"].astype(str).str[:10]
        d["amount"] = pd.to_numeric(d["amount"], errors="coerce").fillna(0.0)
        d["is_emp_voucher"] = d["discount_name"].astype(str).str.contains(
            r"emp|team|staff|manager|comp|friend|family", case=False, regex=True, na=False
        )
        disc_chk = d.groupby(["location_id", "business_date", "check_id"], as_index=False).agg(
            disc_count=("amount", "count"),
            disc_amount_sum=("amount", "sum"),
            emp_voucher_count=("is_emp_voucher", "sum"),
            emp_voucher_amount=("amount", lambda s: float(s[d.loc[s.index, "is_emp_voucher"]].sum())),
            disc_self_approved=("self_approved", "sum") if "self_approved" in d.columns else ("amount", lambda s: 0),
            disc_employee_id=("employee_id", "first"),
            disc_manager_id=("manager_id", "first"),
        )
    else:
        disc_chk = pd.DataFrame(columns=["location_id", "business_date", "check_id"])

    if not df_voids.empty:
        v = df_voids.copy()
        v["business_date"] = v["business_date"].astype(str).str[:10]
        v["amount"] = pd.to_numeric(v["amount"], errors="coerce").fillna(0.0)
        void_chk = v.groupby(["location_id", "business_date", "check_id"], as_index=False).agg(
            void_count=("amount", "count"),
            void_amount_sum=("amount", "sum"),
            void_self_approved=("self_approved", "sum") if "self_approved" in v.columns else ("amount", lambda s: 0),
        )
    else:
        void_chk = pd.DataFrame(columns=["location_id", "business_date", "check_id"])

    ts_chk = extract_ticket_timestamps(conn)

    df = checks.merge(items_chk, on=["location_id", "business_date", "check_id"], how="left")
    df = df.merge(pay_chk, on=["location_id", "business_date", "check_id"], how="left")
    if not disc_chk.empty:
        df = df.merge(disc_chk, on=["location_id", "business_date", "check_id"], how="left")
    if not void_chk.empty:
        df = df.merge(void_chk, on=["location_id", "business_date", "check_id"], how="left")
    if not ts_chk.empty:
        df = df.merge(ts_chk, on=["location_id", "business_date", "check_id"], how="left")

    fill_zero_cols = [
        "net_items_sales", "non_pos_qty_lines", "neg_price_lines", "paid_item_count",
        "pay_amount_sum", "gratuity_sum", "neg_gratuity_count", "neg_gratuity_sum",
        "cash_amount_sum", "gift_card_amount_sum",
        "disc_count", "disc_amount_sum", "emp_voucher_count", "emp_voucher_amount", "disc_self_approved",
        "void_count", "void_amount_sum", "void_self_approved",
    ]
    for col in fill_zero_cols:
        if col not in df.columns:
            df[col] = 0.0
        df[col] = df[col].fillna(0.0)

    df["employee_id"] = (
        df["primary_item_employee_id"]
        .fillna(df.get("payment_employee_id"))
        .fillna(df.get("disc_employee_id"))
    )

    # Cuadre contable limpio: (net_items_sales + tax_total - disc_amount_sum) vs. (payment_total - gratuity_sum)
    expected_net_check = df["net_items_sales"] + df["tax_total"] - df["disc_amount_sum"]
    actual_net_payment = df["payment_total"] - df["gratuity_sum"]
    df["net_reconciliation_diff"] = (expected_net_check - actual_net_payment).abs()

    # === VARIABLES CONJUNTAS DESCUENTO–PROPINA (CON HIGIENE OPERATIVA) ===
    df["gross_subtotal_est"] = (df["net_items_sales"] + df["disc_amount_sum"]).clip(lower=0.0)
    valid_sale_ticket = (df["paid_item_count"] > 0) & (df["gross_subtotal_est"] > 1.0)

    df["discount_rate_gross"] = np.where(
        valid_sale_ticket,
        (df["disc_amount_sum"] / df["gross_subtotal_est"].replace(0, np.nan)).clip(lower=0.0, upper=1.0),
        0.0,
    )
    # Propina acotada en [-0.50, 2.00] para evitar explosión por propinas negativas o denominadores mínimos
    df["tip_to_gross_ratio"] = np.where(
        valid_sale_ticket,
        (df["gratuity_sum"] / df["gross_subtotal_est"].replace(0, np.nan)).clip(lower=-0.50, upper=2.00),
        0.0,
    )
    net_paid_base = (df["pay_amount_sum"] - df["gratuity_sum"]).clip(lower=1.0)
    df["tip_to_net_ratio"] = np.where(
        valid_sale_ticket & (df["pay_amount_sum"] > 0),
        (df["gratuity_sum"] / net_paid_base).clip(lower=-0.50, upper=2.00),
        0.0,
    )
    df["tip_to_discount_savings_ratio"] = np.where(
        valid_sale_ticket & (df["disc_amount_sum"] > 0.5),
        (df["gratuity_sum"] / df["disc_amount_sum"]).clip(lower=-2.00, upper=5.00),
        0.0,
    )

    # Línea base de propina en tickets legítimos sin descuento y con consumo pagado
    no_disc_valid_mask = valid_sale_ticket & (df["disc_amount_sum"] == 0) & (df["gratuity_sum"] >= 0)
    emp_baseline_tip = (
        df.loc[no_disc_valid_mask]
        .groupby(["location_id", "employee_id"])["tip_to_gross_ratio"]
        .median()
        .rename("emp_nodisc_median_tip_ratio")
    )
    df = df.merge(emp_baseline_tip, on=["location_id", "employee_id"], how="left")

    store_baseline_tip = (
        df.loc[no_disc_valid_mask]
        .groupby("location_id")["tip_to_gross_ratio"]
        .median()
        .rename("store_nodisc_median_tip_ratio")
    )
    df = df.merge(store_baseline_tip, on="location_id", how="left")

    baseline = (
        df["emp_nodisc_median_tip_ratio"]
        .fillna(df["store_nodisc_median_tip_ratio"])
        .fillna(0.0)
        .clip(lower=0.0, upper=0.50)
    )
    df["tip_lift_vs_own_baseline"] = np.where(
        valid_sale_ticket & (df["disc_amount_sum"] > 0),
        df["tip_to_gross_ratio"] - baseline,
        0.0,
    )

    # Índice Quid-Pro-Quo solo en tickets con consumo pagado real (paid_item_count > 0)
    df["quid_pro_quo_index"] = np.where(
        valid_sale_ticket,
        df["discount_rate_gross"] * np.maximum(0.0, df["tip_lift_vs_own_baseline"]),
        0.0,
    )

    df["cash_share_check"] = np.where(
        df["pay_amount_sum"] > 0,
        (df["cash_amount_sum"] / df["pay_amount_sum"]).clip(lower=0.0, upper=1.0),
        0.0,
    )
    df["is_multi_employee_check"] = (
        (df["distinct_item_employees"].fillna(1) > 1)
        | (
            df["primary_item_employee_id"].notna()
            & df["payment_employee_id"].notna()
            & (df["primary_item_employee_id"] != df["payment_employee_id"])
        )
    )

    if not df_loc.empty and "Id" in df_loc.columns:
        loc_map = df_loc[["Id", "Name", "TimeZoneName"]].rename(
            columns={"Id": "location_id", "Name": "location_name"}
        )
        df = df.merge(loc_map, on="location_id", how="left")

    return df


def build_employee_joint_profile(df_checks: pd.DataFrame, df_emp: pd.DataFrame) -> pd.DataFrame:
    """Agrega las variables conjuntas por empleado-sucursal y puntúa anomalías conjuntas."""
    has_disc_paid = (df_checks["disc_amount_sum"] > 0) & (df_checks["paid_item_count"] > 0)

    agg_all = df_checks.groupby(["location_id", "employee_id"], as_index=False).agg(
        total_checks=("check_id", "count"),
        paid_checks=("paid_item_count", lambda s: int((s > 0).sum())),
        checks_with_discount=("disc_amount_sum", lambda s: int((s > 0).sum())),
        checks_with_void=("void_amount_sum", lambda s: int((s > 0).sum())),
        gross_sales_sum=("gross_subtotal_est", "sum"),
        disc_amount_sum=("disc_amount_sum", "sum"),
        void_amount_sum=("void_amount_sum", "sum"),
        gratuity_sum=("gratuity_sum", "sum"),
        neg_gratuity_checks=("neg_gratuity_count", lambda s: int((s > 0).sum())),
        neg_gratuity_sum=("neg_gratuity_sum", "sum"),
        cash_amount_sum=("cash_amount_sum", "sum"),
        pay_amount_sum=("pay_amount_sum", "sum"),
        multi_emp_checks=("is_multi_employee_check", "sum"),
        late_close_checks=("is_late_close", lambda s: int(s.fillna(False).sum())) if "is_late_close" in df_checks.columns else ("check_id", lambda s: 0),
        disc_self_approved_sum=("disc_self_approved", "sum"),
        void_self_approved_sum=("void_self_approved", "sum"),
        avg_quid_pro_quo_index=("quid_pro_quo_index", "mean"),
        max_quid_pro_quo_index=("quid_pro_quo_index", "max"),
    )

    agg_disc = (
        df_checks.loc[has_disc_paid]
        .groupby(["location_id", "employee_id"], as_index=False)
        .agg(
            disc_checks_avg_tip_gross=("tip_to_gross_ratio", "mean"),
            disc_checks_avg_tip_lift=("tip_lift_vs_own_baseline", "mean"),
            disc_checks_avg_tip_to_savings=("tip_to_discount_savings_ratio", "mean"),
            disc_checks_cash_share=("cash_share_check", "mean"),
            disc_checks_avg_paid_items=("paid_item_count", "mean"),
        )
    )

    prof = agg_all.merge(agg_disc, on=["location_id", "employee_id"], how="left")
    for c in [
        "disc_checks_avg_tip_gross", "disc_checks_avg_tip_lift",
        "disc_checks_avg_tip_to_savings", "disc_checks_cash_share", "disc_checks_avg_paid_items"
    ]:
        prof[c] = prof[c].fillna(0.0)

    prof["voucher_check_rate"] = prof["checks_with_discount"] / prof["total_checks"].replace(0, np.nan)
    prof["multi_emp_check_rate"] = prof["multi_emp_checks"] / prof["total_checks"].replace(0, np.nan)
    prof["comp_void_gross_ratio"] = (prof["disc_amount_sum"] + prof["void_amount_sum"]) / prof["gross_sales_sum"].replace(0, np.nan)

    elig = (prof["total_checks"] >= 30) & (prof["gross_sales_sum"] >= 500.0)
    joint_metrics = [
        "voucher_check_rate",
        "disc_checks_avg_tip_lift",
        "avg_quid_pro_quo_index",
        "comp_void_gross_ratio",
        "multi_emp_check_rate",
    ]
    for m in joint_metrics:
        s = prof[m].fillna(0.0)
        mz = pd.Series(np.nan, index=prof.index)
        mz.loc[elig] = s.loc[elig].groupby(prof.loc[elig, "location_id"]).transform(modified_zscore)
        q3 = s.loc[elig].groupby(prof.loc[elig, "location_id"]).transform(lambda x: x.quantile(0.75))
        q1 = s.loc[elig].groupby(prof.loc[elig, "location_id"]).transform(lambda x: x.quantile(0.25))
        tukey_ext = pd.Series(False, index=prof.index)
        tukey_ext.loc[elig] = s.loc[elig] > (q3 + 3.0 * (q3 - q1))
        prof[f"{m}_mod_z"] = mz
        prof[f"{m}_flag"] = (mz > 3.5) | tukey_ext

    flag_cols = [c for c in prof.columns if c.endswith("_flag")]
    prof["joint_alert_flags"] = prof[flag_cols].sum(axis=1).astype(int)

    z_pos = np.column_stack([prof[f"{m}_mod_z"].fillna(0.0).clip(lower=0.0, upper=15.0) for m in joint_metrics])
    prof["joint_risk_score"] = (
        z_pos.mean(axis=1) * np.log1p(prof["disc_amount_sum"] + prof["void_amount_sum"])
    )

    if not df_emp.empty and "Id" in df_emp.columns:
        cols = [c for c in ["Id", "Name", "PrimaryJobID", "Deleted", "Borrowed"] if c in df_emp.columns]
        prof = prof.merge(
            df_emp[cols].rename(columns={"Id": "employee_id", "Name": "employee_name"}),
            on="employee_id",
            how="left",
        )

    return prof.sort_values(
        ["joint_alert_flags", "joint_risk_score"],
        ascending=[False, False],
    ).reset_index(drop=True)


def build_relational_graph_tables(
    df_disc: pd.DataFrame,
    df_voids: pd.DataFrame,
    df_checks: pd.DataFrame,
    df_emp: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Construye díadas empleado–aprobador y alertas de reuso intradía."""
    events = []
    if not df_disc.empty:
        d = df_disc[["location_id", "business_date", "check_id", "employee_id", "manager_id", "amount"]].copy()
        d["event_type"] = "discount"
        events.append(d)
    if not df_voids.empty:
        v = df_voids[["location_id", "business_date", "check_id", "employee_id", "manager_id", "amount"]].copy()
        v["event_type"] = "void"
        events.append(v)

    if events:
        ev = pd.concat(events, ignore_index=True)
        ev["amount"] = pd.to_numeric(ev["amount"], errors="coerce").fillna(0.0)
        ev["business_date"] = ev["business_date"].astype(str).str[:10]
        ev["is_self_approved"] = (
            ev["employee_id"].notna()
            & ev["manager_id"].notna()
            & (ev["employee_id"] == ev["manager_id"])
        )

        dyads = ev.groupby(["location_id", "employee_id", "manager_id"], dropna=False, as_index=False).agg(
            total_events=("amount", "count"),
            discount_events=("event_type", lambda s: int((s == "discount").sum())),
            void_events=("event_type", lambda s: int((s == "void").sum())),
            distinct_checks=("check_id", "nunique"),
            distinct_days=("business_date", "nunique"),
            total_amount=("amount", "sum"),
            self_approved_events=("is_self_approved", "sum"),
        )

        emp_tot = dyads.groupby(["location_id", "employee_id"])["total_events"].transform("sum")
        mgr_tot = dyads.groupby(["location_id", "manager_id"])["total_events"].transform("sum")
        dyads["emp_manager_concentration"] = dyads["total_events"] / emp_tot.replace(0, np.nan)
        dyads["manager_emp_concentration"] = dyads["total_events"] / mgr_tot.replace(0, np.nan)
        dyads["bipartite_affinity_score"] = np.sqrt(
            dyads["emp_manager_concentration"] * dyads["manager_emp_concentration"]
        )

        chk_tip = df_checks[["location_id", "business_date", "check_id", "tip_to_gross_ratio", "quid_pro_quo_index"]].drop_duplicates()
        ev_chk = ev.merge(chk_tip, on=["location_id", "business_date", "check_id"], how="left")
        dyad_tip = ev_chk.groupby(["location_id", "employee_id", "manager_id"], dropna=False, as_index=False).agg(
            dyad_avg_tip_gross=("tip_to_gross_ratio", "mean"),
            dyad_avg_qpq_index=("quid_pro_quo_index", "mean"),
        )
        dyads = dyads.merge(dyad_tip, on=["location_id", "employee_id", "manager_id"], how="left")

        if not df_emp.empty and "Id" in df_emp.columns:
            emp_names = df_emp[["Id", "Name", "Deleted"]].drop_duplicates("Id")
            dyads = dyads.merge(
                emp_names.rename(columns={"Id": "employee_id", "Name": "employee_name", "Deleted": "employee_deleted"}),
                on="employee_id",
                how="left",
            ).merge(
                emp_names.rename(columns={"Id": "manager_id", "Name": "manager_name", "Deleted": "manager_deleted"}),
                on="manager_id",
                how="left",
            )

        dyads = dyads.sort_values(
            ["total_amount", "bipartite_affinity_score"],
            ascending=[False, False],
        ).reset_index(drop=True)
    else:
        dyads = pd.DataFrame()

    if not df_disc.empty:
        d2 = df_disc.copy()
        d2["business_date"] = d2["business_date"].astype(str).str[:10]
        d2["amount"] = pd.to_numeric(d2["amount"], errors="coerce").fillna(0.0)
        chk_info = df_checks[
            ["location_id", "business_date", "check_id", "paid_item_count", "gratuity_sum", "tip_to_gross_ratio"]
        ].drop_duplicates()
        d2 = d2.merge(chk_info, on=["location_id", "business_date", "check_id"], how="left")

        reuse = d2.groupby(
            ["location_id", "business_date", "discount_id", "discount_name"],
            dropna=False,
            as_index=False,
        ).agg(
            redemptions_in_day=("check_id", "count"),
            distinct_checks=("check_id", "nunique"),
            distinct_employees=("employee_id", "nunique"),
            distinct_managers=("manager_id", "nunique"),
            total_discount_amount=("amount", "sum"),
            avg_paid_items=("paid_item_count", "mean"),
            avg_tip_to_gross=("tip_to_gross_ratio", "mean"),
            total_gratuity=("gratuity_sum", "sum"),
        )
        reuse["daily_redemptions_mod_z"] = reuse.groupby(["location_id", "discount_id"])["redemptions_in_day"].transform(modified_zscore)
        reuse = reuse.sort_values(
            ["redemptions_in_day", "total_discount_amount"],
            ascending=[False, False],
        ).reset_index(drop=True)
    else:
        reuse = pd.DataFrame()

    return dyads, reuse


def main() -> None:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"No se encontró {DB_PATH.resolve()}")

    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        df_disc = load_processed_or_sql("fact_discounts_flat", conn)
        df_voids = load_processed_or_sql("fact_voids_flat", conn)
        df_emp = load_processed_or_sql("dim_employees", conn)
        df_loc = load_processed_or_sql("dim_locations", conn)

        df_checks_joint = build_joint_check_features(conn, df_disc, df_voids, df_loc)
        df_emp_joint = build_employee_joint_profile(df_checks_joint, df_emp)
        df_dyads, df_reuse = build_relational_graph_tables(df_disc, df_voids, df_checks_joint, df_emp)
    finally:
        conn.close()

    save_df(df_checks_joint, "check_joint_discount_tip_features")
    save_df(df_emp_joint, "employee_joint_behavior_summary")
    save_df(df_dyads, "graph_collusion_dyads")
    save_df(df_reuse, "graph_voucher_reuse_alerts")


if __name__ == "__main__":
    main()
