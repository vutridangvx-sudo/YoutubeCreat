"""Deterministic Japanese household finance & 10,000-household simulator for hokai_keizai_jp.

Implements Section 3, 4, 6, and 7.4 of the Hokai 30-Day Growth Plan:
- Exact equal-payment (元利均等返済) amortization with r = 0 edge case and unrounded M before total interest.
- LTV threshold cliff analysis (80% / 90% / 100%) grounded in Docomo SMTB Net Bank's 2026-12-21 official notice.
- Early home sale & breakeven price calculator (35-year vs 50-year loans, statutory brokerage ceiling).
- 50-year canonical family / parallel-choice comparison (ある家族の50年 / 同じ年収、違う人生).
- Reproducible fixed-seed 10,000-household (100x100 grid) simulation separating cashflow deficit,
  buffer depletion, and payment insolvency, persisted to SQLite (data/hokai_household_sim.db).
- 6h / 24h / 48h checkpoint evaluator & PII-scrubbed viewer question miner.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = ROOT / "data" / "hokai_household_sim.db"
CONFIG_CHANNELS_DIR = ROOT / "config" / "channels"

# Shared multi-market household finance profiles (channel config `household_sim_profile` can override any field).
MARKET_HOUSEHOLD_PROFILES: dict[str, dict[str, Any]] = {
    "ja": {
        "currency": "JPY",
        "symbol": "¥",
        "default_loan": 80_000_000,
        "default_rate_pct": 1.75,
        "default_years": 35,
        "default_brokerage_pct": 3.0,
        "default_brokerage_flat": 60_000,
        "consumption_tax_mult": 1.10,
    },
    "de": {
        "currency": "EUR",
        "symbol": "€",
        "default_loan": 400_000,
        "default_rate_pct": 3.50,
        "default_years": 30,
        "default_brokerage_pct": 3.57,
        "default_brokerage_flat": 0,
        "consumption_tax_mult": 1.19,
    },
    "pl": {
        "currency": "PLN",
        "symbol": "zł",
        "default_loan": 550_000,
        "default_rate_pct": 7.20,
        "default_years": 30,
        "default_brokerage_pct": 2.0,
        "default_brokerage_flat": 0,
        "consumption_tax_mult": 1.23,
    },
}


def load_household_profile(channel_id: str = "hokai_keizai_jp") -> dict[str, Any]:
    """Load market/currency household-sim parameters from `config/channels/<channel_id>.json`."""
    cid = (channel_id or "hokai_keizai_jp").strip()
    cfg_path = CONFIG_CHANNELS_DIR / f"{cid}.json"
    cfg: dict[str, Any] = {}
    if cfg_path.is_file():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    market = str(cfg.get("target_market") or "ja").strip().lower()
    base = dict(MARKET_HOUSEHOLD_PROFILES.get(market, MARKET_HOUSEHOLD_PROFILES["ja"]))
    overrides = cfg.get("household_sim_profile") if isinstance(cfg.get("household_sim_profile"), dict) else {}
    base.update(overrides)
    base["channel_id"] = cid
    base["target_market"] = market
    base["db_path"] = str(ROOT / "data" / f"{cid}_household_sim.db") if cid != "hokai_keizai_jp" else str(DEFAULT_DB_PATH)
    return base

# Verified against https://www.netbk.co.jp/contents/company/info/2026/1207_003047.html (updated 2026-12-21)
# Scope: 対面相談コース · 変動金利（通期引下げプラン） · 新規借入 (2027年1月1日以降借入 vs 2026年12月適用)
DOCOMO_SMTB_LTV_RATES: tuple[dict[str, Any], ...] = (
    {
        "tier_id": "le_80",
        "label_ja": "80％以下",
        "min_exclusive_pct": -1.0,
        "max_inclusive_pct": 80.0,
        "rate_2026_12_pct": 1.600,
        "discount_2026_12_pct": -2.425,
        "rate_2027_01_pct": 1.750,
        "discount_2027_01_pct": -2.525,
    },
    {
        "tier_id": "gt_80_le_90",
        "label_ja": "80％超90％以下",
        "min_exclusive_pct": 80.0,
        "max_inclusive_pct": 90.0,
        "rate_2026_12_pct": 1.700,
        "discount_2026_12_pct": -2.325,
        "rate_2027_01_pct": 2.000,
        "discount_2027_01_pct": -2.275,
    },
    {
        "tier_id": "gt_90_le_100",
        "label_ja": "90％超100％以下",
        "min_exclusive_pct": 90.0,
        "max_inclusive_pct": 100.0,
        "rate_2026_12_pct": 1.700,
        "discount_2026_12_pct": -2.325,
        "rate_2027_01_pct": 2.250,
        "discount_2027_01_pct": -2.025,
    },
    {
        "tier_id": "gt_100",
        "label_ja": "100％超",
        "min_exclusive_pct": 100.0,
        "max_inclusive_pct": float("inf"),
        "rate_2026_12_pct": 1.700,
        "discount_2026_12_pct": -2.325,
        "rate_2027_01_pct": 2.500,
        "discount_2027_01_pct": -1.775,
    },
)

VERIFIED_PRIMARY_SOURCES: tuple[dict[str, str], ...] = (
    {
        "source_key": "boj_2026_12_18_mpm",
        "issuer": "日本銀行（BOJ）",
        "published_date": "2026-12-18",
        "effective_date": "2026-12-19",
        "url": "https://www.boj.or.jp/mopo/mpmdeci/mpr_2026/k261218a.pdf",
        "summary_ja": "無担保コール翌日物金利の誘導目標を1.25％程度から1.5％程度へ0.25％引き上げ（政策金利であり住宅ローン適用金利と直接同一ではない）",
        "exceptions_ja": "民間銀行の変動金利は短期プライムレート・基準金利および各行の優遇幅見直し時期に依存する",
    },
    {
        "source_key": "docomo_smtb_2026_12_21_ltv",
        "issuer": "ドコモSMTBネット銀行（旧：住信SBIネット銀行）",
        "published_date": "2026-12-21",
        "effective_date": "2027-01-01",
        "url": "https://www.netbk.co.jp/contents/company/info/2026/1207_003047.html",
        "summary_ja": "対面相談コース・変動金利（通期引下げプラン）新規借入の参考適用金利：融資比率80％以下 年1.750％、80％超90％以下 年2.000％、90％超100％以下 年2.250％、100％超 年2.500％",
        "exceptions_ja": "WEB申込コース（2026年10月30日新規受付終了）および既借入は対象外。2026年12月31日までに契約手続き完了かつ優遇幅縮小ケースは2026年12月時点の優遇幅を適用。審査結果により年0.10〜0.55％上乗せの場合あり",
    },
    {
        "source_key": "mlit_condo_repair_guideline",
        "issuer": "国土交通省（MLIT）",
        "published_date": "2024-06-07",
        "effective_date": "2024-06-07",
        "url": "https://www.mlit.go.jp/jutakukentiku/house/content/001747010.pdf",
        "summary_ja": "マンションの修繕積立金に関するガイドライン（段階増額積立方式と均等積立方式の目安単価および不足リスク）",
        "exceptions_ja": "階数・延床面積・機械式駐車場の有無により専有面積あたり必要額が変動",
    },
    {
        "source_key": "jhf_danshin_notice",
        "issuer": "住宅金融支援機構（JHF）",
        "published_date": "2026-04-01",
        "effective_date": "2026-04-01",
        "url": "https://www.jhf.go.jp/files/topics/5432_ext_99_1.pdf",
        "summary_ja": "団体信用生命保険およびフラット35関連の契約条項・保障範囲に関する公表資料",
        "exceptions_ja": "特約内容・加入年齢・告知条件により保障範囲と上乗せ金利が異なる",
    },
)


@dataclass(frozen=True)
class AmortizationResult:
    principal_yen: int
    annual_rate_pct: float
    months: int
    monthly_payment_exact: float
    monthly_payment_yen: int
    total_payment_exact: float
    total_payment_yen: int
    total_interest_exact: float
    total_interest_yen: int


def amortize_equal_payment(principal_yen: int, annual_rate_pct: float, months: int) -> AmortizationResult:
    """Calculate equal monthly payment (元利均等返済) without intermediate rounding."""
    if principal_yen < 0:
        raise ValueError("principal_yen must be >= 0")
    if months <= 0:
        raise ValueError("months must be > 0")
    if annual_rate_pct < 0:
        raise ValueError("annual_rate_pct must be >= 0")

    if principal_yen == 0:
        return AmortizationResult(0, annual_rate_pct, months, 0.0, 0, 0.0, 0, 0.0, 0)

    if math.isclose(annual_rate_pct, 0.0, abs_tol=1e-12):
        monthly_exact = principal_yen / months
    else:
        r = (annual_rate_pct / 100.0) / 12.0
        monthly_exact = principal_yen * r / (1.0 - (1.0 + r) ** (-months))

    total_payment_exact = monthly_exact * months
    total_interest_exact = total_payment_exact - principal_yen
    return AmortizationResult(
        principal_yen=principal_yen,
        annual_rate_pct=annual_rate_pct,
        months=months,
        monthly_payment_exact=monthly_exact,
        monthly_payment_yen=round(monthly_exact),
        total_payment_exact=total_payment_exact,
        total_payment_yen=round(total_payment_exact),
        total_interest_exact=total_interest_exact,
        total_interest_yen=round(total_interest_exact),
    )


def balance_after_months(
    principal_yen: int,
    annual_rate_pct: float,
    total_months: int,
    elapsed_months: int,
) -> dict[str, Any]:
    """Return exact remaining balance, principal paid, and interest paid after `elapsed_months`."""
    if elapsed_months < 0 or elapsed_months > total_months:
        raise ValueError("elapsed_months must be within [0, total_months]")
    base = amortize_equal_payment(principal_yen, annual_rate_pct, total_months)
    if elapsed_months == 0 or principal_yen == 0:
        return {
            "elapsed_months": 0,
            "remaining_balance_yen": principal_yen,
            "principal_paid_yen": 0,
            "interest_paid_yen": 0,
            "cumulative_payment_yen": 0,
        }
    if elapsed_months == total_months:
        return {
            "elapsed_months": elapsed_months,
            "remaining_balance_yen": 0,
            "principal_paid_yen": principal_yen,
            "interest_paid_yen": base.total_interest_yen,
            "cumulative_payment_yen": base.total_payment_yen,
        }

    if math.isclose(annual_rate_pct, 0.0, abs_tol=1e-12):
        rem_exact = principal_yen * (1.0 - elapsed_months / total_months)
    else:
        r = (annual_rate_pct / 100.0) / 12.0
        factor_n = (1.0 + r) ** total_months
        factor_k = (1.0 + r) ** elapsed_months
        rem_exact = principal_yen * (factor_n - factor_k) / (factor_n - 1.0)

    cum_pay_exact = base.monthly_payment_exact * elapsed_months
    principal_paid_exact = principal_yen - rem_exact
    interest_paid_exact = cum_pay_exact - principal_paid_exact
    return {
        "elapsed_months": elapsed_months,
        "remaining_balance_exact": rem_exact,
        "remaining_balance_yen": round(rem_exact),
        "principal_paid_yen": round(principal_paid_exact),
        "interest_paid_yen": round(interest_paid_exact),
        "cumulative_payment_yen": round(cum_pay_exact),
    }


def lookup_docomo_smtb_rate(ltv_pct: float, period: str = "2027_01") -> dict[str, Any]:
    """Lookup the applicable reference rate tier for a given LTV percentage."""
    if ltv_pct < 0:
        raise ValueError("ltv_pct must be >= 0")
    key = "rate_2027_01_pct" if period == "2027_01" else "rate_2026_12_pct"
    for tier in DOCOMO_SMTB_LTV_RATES:
        if tier["min_exclusive_pct"] < ltv_pct <= tier["max_inclusive_pct"]:
            return {
                "tier_id": tier["tier_id"],
                "label_ja": tier["label_ja"],
                "annual_rate_pct": tier[key],
                "period": period,
            }
    raise RuntimeError(f"Unmatched LTV {ltv_pct}")


def compare_ltv_cliff(
    property_price_yen: int = 80_000_000,
    down_payment_a_yen: int = 16_000_000,
    down_payment_b_yen: int = 15_900_000,
    years: int = 35,
    period: str = "2027_01",
    rate_a_override_pct: float | None = None,
    rate_b_override_pct: float | None = None,
) -> dict[str, Any]:
    """Compare two down-payment profiles straddling an LTV rate cliff (e.g. 80.000% vs 80.125%)."""
    if property_price_yen <= 0:
        raise ValueError("property_price_yen must be > 0")
    months = years * 12
    loan_a = property_price_yen - down_payment_a_yen
    loan_b = property_price_yen - down_payment_b_yen
    ltv_a = (loan_a / property_price_yen) * 100.0
    ltv_b = (loan_b / property_price_yen) * 100.0

    tier_a = lookup_docomo_smtb_rate(ltv_a, period=period)
    tier_b = lookup_docomo_smtb_rate(ltv_b, period=period)
    rate_a = tier_a["annual_rate_pct"] if rate_a_override_pct is None else rate_a_override_pct
    rate_b = tier_b["annual_rate_pct"] if rate_b_override_pct is None else rate_b_override_pct

    res_a = amortize_equal_payment(loan_a, rate_a, months)
    res_b = amortize_equal_payment(loan_b, rate_b, months)
    # Counterfactual: what if Case B had the same interest rate as Case A?
    res_b_same_rate = amortize_equal_payment(loan_b, rate_a, months)

    diff_interest_exact = res_b.total_interest_exact - res_a.total_interest_exact
    pure_principal_interest_exact = res_b_same_rate.total_interest_exact - res_a.total_interest_exact
    rate_jump_penalty_exact = res_b.total_interest_exact - res_b_same_rate.total_interest_exact

    checkpoints = {}
    for yr in (5, 10, 15, 20):
        if yr < years:
            m = yr * 12
            bal_a = balance_after_months(loan_a, rate_a, months, m)
            bal_b = balance_after_months(loan_b, rate_b, months, m)
            checkpoints[f"year_{yr}"] = {
                "months": m,
                "interest_diff_so_far_yen": bal_b["interest_paid_yen"] - bal_a["interest_paid_yen"],
                "remaining_balance_diff_yen": bal_b["remaining_balance_yen"] - bal_a["remaining_balance_yen"],
                "case_a": bal_a,
                "case_b": bal_b,
            }

    return {
        "property_price_yen": property_price_yen,
        "years": years,
        "months": months,
        "period": period,
        "down_payment_gap_yen": down_payment_a_yen - down_payment_b_yen,
        "case_a": {
            "down_payment_yen": down_payment_a_yen,
            "loan_yen": loan_a,
            "ltv_pct": round(ltv_a, 6),
            "tier_label_ja": tier_a["label_ja"],
            "annual_rate_pct": rate_a,
            **asdict(res_a),
        },
        "case_b": {
            "down_payment_yen": down_payment_b_yen,
            "loan_yen": loan_b,
            "ltv_pct": round(ltv_b, 6),
            "tier_label_ja": tier_b["label_ja"],
            "annual_rate_pct": rate_b,
            **asdict(res_b),
        },
        "counterfactual_same_rate": {
            "annual_rate_pct": rate_a,
            "loan_yen": loan_b,
            "total_interest_yen": res_b_same_rate.total_interest_yen,
            "interest_diff_from_100k_principal_only_yen": round(pure_principal_interest_exact),
            "interest_diff_from_rate_cliff_yen": round(rate_jump_penalty_exact),
        },
        "comparison": {
            "monthly_payment_diff_yen": res_b.monthly_payment_yen - res_a.monthly_payment_yen,
            "monthly_payment_diff_exact": res_b.monthly_payment_exact - res_a.monthly_payment_exact,
            "total_interest_diff_exact": diff_interest_exact,
            "total_interest_diff_yen": round(diff_interest_exact),
            "total_repayment_diff_yen": round(res_b.total_payment_exact - res_a.total_payment_exact),
        },
        "early_exit_checkpoints": checkpoints,
        "mandatory_disclaimer_ja": (
            "2027年1月の参考金利が35年間変わらないと仮定した試算です。"
            "実際の変動金利や返済額は変わる可能性があります。諸費用は含みません。"
        ),
    }


def simulate_five_year_rule(
    principal_yen: int = 50_000_000,
    total_years: int = 35,
    rate_schedule_by_half_year: list[float] | None = None,
    has_5y_125_rule: bool = True,
) -> dict[str, Any]:
    """Simulate Japanese variable mortgage 5年ルール & 125%ルール over semi-annual rate revisions.

    `rate_schedule_by_half_year`: annual rate (%) for each 6-month block (block 0 = months 1..6, etc.).
    If omitted, uses a realistic 10-year (20 half-years) step-up from 0.475% to 2.475% (+2.00% cumulative).
    """
    total_months = total_years * 12
    if rate_schedule_by_half_year is None:
        # Year 1: 0.475%, Year 2: 0.975%/1.225%, Year 3: 1.475%/1.725%, Year 4: 1.975%/2.225%, Year 5..10: 2.475%
        rate_schedule_by_half_year = [
            0.475, 0.475,
            0.975, 1.225,
            1.475, 1.725,
            1.975, 2.225,
            2.475, 2.475,
        ] + [2.475] * 10

    sim_months = min(total_months, len(rate_schedule_by_half_year) * 6)
    init_rate = rate_schedule_by_half_year[0]
    init_amort = amortize_equal_payment(principal_yen, init_rate, total_months)
    current_payment = float(init_amort.monthly_payment_yen)
    initial_payment_yen = init_amort.monthly_payment_yen

    balance = float(principal_yen)
    unpaid_interest = 0.0
    cum_interest_paid = 0.0
    cum_principal_paid = 0.0
    unpaid_interest_months = 0

    yearly_snapshots: list[dict[str, Any]] = []
    year6_payment_yen: int | None = None
    uncapped_year6_payment_yen: int | None = None

    for m in range(1, sim_months + 1):
        half_idx = (m - 1) // 6
        cur_rate = rate_schedule_by_half_year[half_idx]
        rem_months = total_months - (m - 1)

        # Recalculate payment either every 6 months (no 5y rule) or every 60 months (5y + 125% rule)
        if m > 1:
            if not has_5y_125_rule and (m - 1) % 6 == 0:
                re_amort = amortize_equal_payment(round(balance + unpaid_interest), cur_rate, rem_months)
                current_payment = float(re_amort.monthly_payment_yen)
            elif has_5y_125_rule and (m - 1) % 60 == 0:
                re_amort = amortize_equal_payment(round(balance), cur_rate, rem_months)
                uncapped = re_amort.monthly_payment_yen
                capped = min(uncapped, math.floor(current_payment * 1.25))
                if m == 61:
                    uncapped_year6_payment_yen = uncapped
                    year6_payment_yen = capped
                current_payment = float(capped)

        monthly_interest = balance * ((cur_rate / 100.0) / 12.0)
        if monthly_interest > current_payment:
            # 未払利息 (unpaid interest) accrues when monthly interest exceeds frozen payment
            unpaid_interest += monthly_interest - current_payment
            cum_interest_paid += current_payment
            principal_Portion = 0.0
            unpaid_interest_months += 1
        else:
            avail_after_int = current_payment - monthly_interest
            cum_interest_paid += monthly_interest
            # Settle any accrued unpaid interest before reducing principal
            if unpaid_interest > 0:
                used_for_unpaid = min(unpaid_interest, avail_after_int)
                unpaid_interest -= used_for_unpaid
                cum_interest_paid += used_for_unpaid
                avail_after_int -= used_for_unpaid
            principal_Portion = min(balance, avail_after_int)
            balance -= principal_Portion
            cum_principal_paid += principal_Portion

        if m % 12 == 0:
            yr = m // 12
            yearly_snapshots.append(
                {
                    "year": yr,
                    "month": m,
                    "applied_rate_pct": cur_rate,
                    "monthly_payment_yen": round(current_payment),
                    "last_month_interest_yen": round(monthly_interest),
                    "last_month_principal_yen": round(principal_Portion),
                    "interest_share_of_payment_pct": round(min(100.0, monthly_interest * 100.0 / current_payment), 2)
                    if current_payment > 0
                    else 0.0,
                    "remaining_balance_yen": round(balance),
                    "accrued_unpaid_interest_yen": round(unpaid_interest),
                    "cumulative_interest_paid_yen": round(cum_interest_paid),
                    "cumulative_principal_paid_yen": round(cum_principal_paid),
                }
            )

    # Exact threshold annual rate at which Year-1 monthly interest exceeds initial frozen payment:
    # P * (R_thresh / 100 / 12) = initial_payment_yen
    unpaid_interest_trigger_rate_pct = round((initial_payment_yen * 12.0 / principal_yen) * 100.0, 3)

    return {
        "principal_yen": principal_yen,
        "total_years": total_years,
        "has_5y_125_rule": has_5y_125_rule,
        "initial_rate_pct": init_rate,
        "initial_monthly_payment_yen": initial_payment_yen,
        "unpaid_interest_trigger_rate_on_initial_balance_pct": unpaid_interest_trigger_rate_pct,
        "year6_uncapped_payment_yen": uncapped_year6_payment_yen,
        "year6_capped_125_payment_yen": year6_payment_yen,
        "unpaid_interest_months_count": unpaid_interest_months,
        "yearly_snapshots": yearly_snapshots,
    }


def simulate_pair_loan_single_income_shock(
    loan_a_yen: int = 40_000_000,
    loan_b_yen: int = 40_000_000,
    annual_rate_pct: float = 1.75,
    loan_years: int = 35,
    net_monthly_income_a_yen: int = 385_000,
    net_monthly_income_b_yen: int = 325_000,
    monthly_condo_and_tax_yen: int = 42_000,
    monthly_living_cost_yen: int = 275_000,
    initial_savings_yen: int = 3_600_000,
    shock_income_b_ratio: float = 0.0,
    living_cost_cut_after_shock_yen: int = 35_000,
    max_months: int = 120,
) -> dict[str, Any]:
    """Simulate monthly cashflow & savings depletion when one earner in an 80M JPY pair-loan drops out.

    Models dual-income household (e.g. gross 6.0M + 5.0M = 11.0M JPY -> net ~38.5万 + ~32.5万 = 71.0万/月).
    Shows exact pre-shock monthly surplus vs post-shock monthly deficit and exact month savings hit zero.
    """
    months = loan_years * 12
    amort_a = amortize_equal_payment(loan_a_yen, annual_rate_pct, months)
    amort_b = amortize_equal_payment(loan_b_yen, annual_rate_pct, months)
    total_mortgage_m = amort_a.monthly_payment_yen + amort_b.monthly_payment_yen
    total_housing_m = total_mortgage_m + monthly_condo_and_tax_yen

    pre_shock_income_m = net_monthly_income_a_yen + net_monthly_income_b_yen
    pre_shock_outflow_m = total_housing_m + monthly_living_cost_yen
    pre_shock_surplus_m = pre_shock_income_m - pre_shock_outflow_m

    post_shock_income_b_m = round(net_monthly_income_b_yen * shock_income_b_ratio)
    post_shock_income_m = net_monthly_income_a_yen + post_shock_income_b_m
    post_shock_living_m = max(120_000, monthly_living_cost_yen - living_cost_cut_after_shock_yen)
    post_shock_outflow_m = total_housing_m + post_shock_living_m
    post_shock_net_m = post_shock_income_m - post_shock_outflow_m

    cash = initial_savings_yen
    depletion_month: int | None = None
    timeline: list[dict[str, int]] = []
    for m in range(1, max_months + 1):
        cash += post_shock_net_m
        if cash <= 0 and depletion_month is None:
            depletion_month = m
        if m in (1, 3, 6, 12, 18, 24, 36, 60) or m == depletion_month:
            timeline.append({"month": m, "savings_balance_yen": cash})

    return {
        "loan_total_yen": loan_a_yen + loan_b_yen,
        "loan_a_yen": loan_a_yen,
        "loan_b_yen": loan_b_yen,
        "annual_rate_pct": annual_rate_pct,
        "loan_years": loan_years,
        "monthly_mortgage_a_yen": amort_a.monthly_payment_yen,
        "monthly_mortgage_b_yen": amort_b.monthly_payment_yen,
        "monthly_mortgage_total_yen": total_mortgage_m,
        "monthly_condo_and_tax_yen": monthly_condo_and_tax_yen,
        "monthly_housing_total_yen": total_housing_m,
        "pre_shock": {
            "net_monthly_income_yen": pre_shock_income_m,
            "monthly_outflow_yen": pre_shock_outflow_m,
            "monthly_surplus_yen": pre_shock_surplus_m,
            "housing_ratio_of_net_pct": round(total_housing_m * 100.0 / pre_shock_income_m, 2),
        },
        "post_shock": {
            "shock_income_b_ratio": shock_income_b_ratio,
            "net_monthly_income_yen": post_shock_income_m,
            "monthly_living_after_cut_yen": post_shock_living_m,
            "monthly_outflow_yen": post_shock_outflow_m,
            "monthly_deficit_or_surplus_yen": post_shock_net_m,
            "housing_ratio_of_single_net_pct": round(total_housing_m * 100.0 / post_shock_income_m, 2),
        },
        "initial_savings_yen": initial_savings_yen,
        "savings_depletion_month": depletion_month,
        "timeline_checkpoints": timeline,
    }


def statutory_brokerage_fee_yen(sale_price_yen: int, consumption_tax_pct: float = 10.0) -> int:
    """Japanese宅建業法 upper-limit brokerage fee for sale_price > 4,000,000 JPY."""
    if sale_price_yen <= 0:
        return 0
    tax_mult = 1.0 + consumption_tax_pct / 100.0
    if sale_price_yen > 4_000_000:
        base = sale_price_yen * 0.03 + 60_000
    elif sale_price_yen > 2_000_000:
        base = 2_000_000 * 0.05 + (sale_price_yen - 2_000_000) * 0.04
    else:
        base = sale_price_yen * 0.05
    return round(base * tax_mult)


def calc_early_sale_net(
    loan_yen: int = 80_000_000,
    annual_rate_pct: float = 1.75,
    loan_years: int = 50,
    sale_after_years: int = 10,
    sale_price_yen: int = 64_000_000,
    other_closing_costs_yen: int = 150_000,
) -> dict[str, Any]:
    """Calculate net cash or underwater debt when selling after `sale_after_years`."""
    total_months = loan_years * 12
    elapsed_months = sale_after_years * 12
    bal = balance_after_months(loan_yen, annual_rate_pct, total_months, elapsed_months)
    rem = bal["remaining_balance_yen"]
    broker_fee = statutory_brokerage_fee_yen(sale_price_yen)
    total_selling_cost = broker_fee + other_closing_costs_yen
    net_cash_yen = sale_price_yen - rem - total_selling_cost

    # Solve breakeven sale price S > 4,000,000 where S - (0.033 * S + 66,000) - other - rem = 0
    tax_mult = 1.10
    breakeven_price = math.ceil((rem + other_closing_costs_yen + 60_000 * tax_mult) / (1.0 - 0.03 * tax_mult))
    return {
        "loan_yen": loan_yen,
        "annual_rate_pct": annual_rate_pct,
        "loan_years": loan_years,
        "sale_after_years": sale_after_years,
        "sale_price_yen": sale_price_yen,
        "remaining_balance_yen": rem,
        "principal_paid_yen": bal["principal_paid_yen"],
        "interest_paid_yen": bal["interest_paid_yen"],
        "brokerage_fee_yen": broker_fee,
        "other_closing_costs_yen": other_closing_costs_yen,
        "net_cash_after_sale_yen": net_cash_yen,
        "is_underwater": net_cash_yen < 0,
        "breakeven_sale_price_yen": breakeven_price,
    }


def simulate_10k_households(
    count: int = 10_000,
    seed: int = 20261222,
    annual_rate_pct: float = 3.0,
    horizon_years: int = 35,
    insolvency_consecutive_months: int = 6,
) -> dict[str, Any]:
    """Fixed-seed 10,000-household simulation separating deficit, buffer depletion, and insolvency.

    Never labels a single cashflow-negative month as bankruptcy (Section 4.2 rule).
    """
    if count <= 0:
        raise ValueError("count must be > 0")
    rng = random.Random(seed)
    months = horizon_years * 12

    ever_deficit = 0
    ever_buffer_depleted = 0
    ever_insolvent = 0
    protected_by_6m_buffer = 0
    had_6m_buffer_total = 0

    grid_states: list[int] = []  # 0=healthy, 1=cashflow_deficit_only, 2=buffer_depleted, 3=payment_insolvency

    for _ in range(count):
        # Realistic Japanese mortgage household distribution (JPY)
        gross_income = max(4_200_000, min(18_000_000, rng.gauss(8_200_000, 2_400_000)))
        net_monthly_income = (gross_income * 0.77) / 12.0
        loan_multiple = rng.uniform(5.0, 8.8)
        loan_yen = round(gross_income * loan_multiple)
        loan_years = 50 if rng.random() < 0.28 else 35
        loan_months = loan_years * 12
        amort = amortize_equal_payment(loan_yen, annual_rate_pct, loan_months)
        mortgage_m = amort.monthly_payment_exact

        # Non-housing baseline living cost + condo maintenance/tax
        base_living_m = net_monthly_income * rng.uniform(0.46, 0.62)
        housing_tax_repair_m = rng.uniform(22_000.0, 48_000.0)
        initial_buffer_months = max(1.0, rng.lognormvariate(math.log(5.0), 0.65))
        cash_buffer = initial_buffer_months * (base_living_m + mortgage_m)
        has_6m_buffer = initial_buffer_months >= 6.0
        if has_6m_buffer:
            had_6m_buffer_total += 1

        # Pre-sample household shock window (temporary job loss / parental leave / illness)
        shock_start = rng.randint(12, max(13, months - 24)) if rng.random() < 0.34 else -1
        shock_len = rng.randint(3, 14) if shock_start > 0 else 0
        shock_drop_ratio = rng.uniform(0.25, 0.48) if shock_start > 0 else 0.0

        hh_deficit = False
        hh_depleted = False
        hh_insolvent = False
        unpaid_streak = 0

        for m in range(months):
            yr = m // 12
            # Step-up condo repair reserve after years 10 and 20, plus modest net wage/cost drift
            repair_step = 12_000.0 * (1 if yr >= 10 else 0) + 15_000.0 * (1 if yr >= 20 else 0)
            wage_drift = (1.008) ** yr
            cost_drift = (1.011) ** yr

            cur_income = net_monthly_income * wage_drift
            if shock_start <= m < shock_start + shock_len:
                cur_income *= 1.0 - shock_drop_ratio
            if 32 + yr >= 65:
                cur_income *= 0.58  # Pension transition at age 65

            cur_outflow = (
                (mortgage_m if m < loan_months else 0.0)
                + base_living_m * cost_drift
                + housing_tax_repair_m
                + repair_step
            )
            net_cf = cur_income - cur_outflow
            if net_cf < 0:
                hh_deficit = True
                cash_buffer += net_cf
                if cash_buffer <= 0:
                    hh_depleted = True
                    cash_buffer = 0.0
                    unpaid_streak += 1
                    if unpaid_streak >= insolvency_consecutive_months:
                        hh_insolvent = True
                        break
            else:
                unpaid_streak = 0
                # Save 35% of monthly surplus back into household buffer
                cash_buffer += net_cf * 0.35

        if hh_deficit:
            ever_deficit += 1
        if hh_depleted:
            ever_buffer_depleted += 1
        if hh_insolvent:
            ever_insolvent += 1
        elif has_6m_buffer:
            protected_by_6m_buffer += 1

        if hh_insolvent:
            grid_states.append(3)
        elif hh_depleted:
            grid_states.append(2)
        elif hh_deficit:
            grid_states.append(1)
        else:
            grid_states.append(0)

    state_digest = hashlib.sha256(bytes(grid_states)).hexdigest()[:16]
    assumptions = {
        "count": count,
        "seed": seed,
        "annual_rate_pct": annual_rate_pct,
        "horizon_years": horizon_years,
        "insolvency_consecutive_months": insolvency_consecutive_months,
        "gross_income_dist": "TruncatedNormal(mean=8.2M, sd=2.4M, min=4.2M, max=18.0M)",
        "loan_multiple_dist": "Uniform(5.0x, 8.8x), 28% 50-year / 72% 35-year",
        "shock_model": "34% experience 3-14 month income drop of 25-48%; age 65 pension factor 0.58",
        "definitions_ja": {
            "cashflow_deficit": "単月の手取り収入を返済＋生活費が上回った状態（貯蓄で補填可能）",
            "buffer_depleted": "手元予備資金がゼロに達した状態",
            "payment_insolvency": f"予備資金枯渇後に{insolvency_consecutive_months}か月連続で不足が続いた返済不能リスク状態",
        },
    }
    results = {
        "total_households": count,
        "healthy_no_deficit_count": count - ever_deficit,
        "ever_cashflow_deficit_count": ever_deficit,
        "ever_cashflow_deficit_pct": round(ever_deficit * 100.0 / count, 2),
        "buffer_depleted_count": ever_buffer_depleted,
        "buffer_depleted_pct": round(ever_buffer_depleted * 100.0 / count, 2),
        "payment_insolvency_count": ever_insolvent,
        "payment_insolvency_pct": round(ever_insolvent * 100.0 / count, 2),
        "had_6m_buffer_count": had_6m_buffer_total,
        "survived_with_6m_buffer_pct": round(
            (protected_by_6m_buffer * 100.0 / had_6m_buffer_total) if had_6m_buffer_total else 0.0,
            2,
        ),
        "grid_100x100_counts": {
            "0_healthy": grid_states.count(0),
            "1_deficit_buffered": grid_states.count(1),
            "2_buffer_depleted": grid_states.count(2),
            "3_insolvent": grid_states.count(3),
        },
        "grid_sha256_16": state_digest,
    }
    return {"assumptions": assumptions, "results": results}


_QUESTION_PATTERNS = re.compile(
    r"(もし.{1,40}なら|比較してほしい|実際いくら|次は|どうなる|試算して|検証して|"
    r"what\s+if|can\s+you\s+try|i\s+wish\s+someone|what\s+happens\s+when)",
    re.IGNORECASE,
)
_PII_SCRUB = re.compile(
    r"(@[\w.\-]+|[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}|\b\d{2,4}-\d{2,4}-\d{3,4}\b)"
)


def mine_viewer_questions(comments: Iterable[str]) -> list[str]:
    """Extract deduplicated, PII-scrubbed viewer questions matching Hokai Radar patterns."""
    seen: set[str] = set()
    extracted: list[str] = []
    for raw in comments:
        if not raw or not _QUESTION_PATTERNS.search(raw):
            continue
        cleaned = _PII_SCRUB.sub("[REDACTED]", raw)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        norm = re.sub(r"[!！?？。、\s]", "", cleaned.lower())
        if len(cleaned) < 6 or norm in seen:
            continue
        seen.add(norm)
        extracted.append(cleaned)
    return extracted


def evaluate_checkpoint(
    checkpoint_hours: int,
    views: int,
    median_prev5_views: float,
    impressions: int = 0,
    ctr_pct: float | None = None,
    stay_30s_pct: float | None = None,
    avg_view_pct: float | None = None,
) -> dict[str, Any]:
    """Evaluate 6h / 24h / 48h operational decisions from Section 6."""
    actions: list[str] = []
    ratio = (views / median_prev5_views) if median_prev5_views > 0 else 0.0

    if checkpoint_hours <= 6:
        actions.append("verify_sources_and_promise_clarity_only")
    else:
        if impressions >= 250 and ctr_pct is not None and ctr_pct < 4.0:
            actions.append("test_alternate_title_or_thumbnail")
        if stay_30s_pct is not None and stay_30s_pct < 60.0:
            actions.append("lead_with_numeric_result_in_first_5s")
        if avg_view_pct is not None and avg_view_pct < 35.0:
            actions.append("trim_mid_video_explanation_drop")
        if checkpoint_hours >= 48 and median_prev5_views > 0:
            if ratio >= 10.0:
                actions.append("breakout_10x_prioritize_3_new_angles")
            elif ratio >= 3.0:
                actions.append("breakout_3x_prepare_followup_within_24h")

    if not actions:
        actions.append("hold_packaging_and_continue_schedule")

    return {
        "checkpoint_hours": checkpoint_hours,
        "views": views,
        "median_prev5_views": median_prev5_views,
        "views_to_median_ratio": round(ratio, 2),
        "recommended_actions": actions,
    }


def init_db(db_path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS policy_sources (
            source_key TEXT PRIMARY KEY,
            issuer TEXT NOT NULL,
            published_date TEXT NOT NULL,
            effective_date TEXT NOT NULL,
            url TEXT NOT NULL,
            summary_ja TEXT NOT NULL,
            exceptions_ja TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS simulation_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scenario_type TEXT NOT NULL,
            seed INTEGER,
            assumptions_json TEXT NOT NULL,
            results_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS checkpoint_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            episode_slug TEXT NOT NULL,
            checkpoint_hours INTEGER NOT NULL,
            metrics_json TEXT NOT NULL,
            decision_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    now_iso = datetime.now(timezone.utc).isoformat()
    for src in VERIFIED_PRIMARY_SOURCES:
        conn.execute(
            """
            INSERT INTO policy_sources (
                source_key, issuer, published_date, effective_date, url, summary_ja, exceptions_ja, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_key) DO UPDATE SET
                issuer=excluded.issuer,
                published_date=excluded.published_date,
                effective_date=excluded.effective_date,
                url=excluded.url,
                summary_ja=excluded.summary_ja,
                exceptions_ja=excluded.exceptions_ja,
                updated_at=excluded.updated_at
            """,
            (
                src["source_key"],
                src["issuer"],
                src["published_date"],
                src["effective_date"],
                src["url"],
                src["summary_ja"],
                src["exceptions_ja"],
                now_iso,
            ),
        )
    conn.commit()
    return conn


def save_simulation_run(
    scenario_type: str,
    assumptions: dict[str, Any],
    results: dict[str, Any],
    seed: int | None = None,
    db_path: Path = DEFAULT_DB_PATH,
) -> int:
    conn = init_db(db_path)
    try:
        cur = conn.execute(
            """
            INSERT INTO simulation_runs (scenario_type, seed, assumptions_json, results_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                scenario_type,
                seed,
                json.dumps(assumptions, ensure_ascii=False),
                json.dumps(results, ensure_ascii=False),
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Multi-Market Household Finance Simulator (channel-config driven)")
    parser.add_argument("--channel", default="hokai_keizai_jp", help="Channel ID in config/channels/*.json")
    parser.add_argument("--db", type=Path, default=None, help="Override SQLite DB path")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ltv = sub.add_parser("calc-ltv", help="Calculate LTV 80% / 90% / 100% cliff scenario")
    p_ltv.add_argument("--property-price", type=int, default=80_000_000)
    p_ltv.add_argument("--down-a", type=int, default=16_000_000)
    p_ltv.add_argument("--down-b", type=int, default=15_900_000)
    p_ltv.add_argument("--years", type=int, default=35)
    p_ltv.add_argument("--period", choices=("2026_12", "2027_01"), default="2027_01")
    p_ltv.add_argument("--save", action="store_true")

    p_sale = sub.add_parser("calc-sale", help="Calculate early home sale net proceeds & breakeven")
    p_sale.add_argument("--loan", type=int, default=80_000_000)
    p_sale.add_argument("--rate", type=float, default=1.75)
    p_sale.add_argument("--loan-years", type=int, default=50)
    p_sale.add_argument("--sale-year", type=int, default=10)
    p_sale.add_argument("--sale-price", type=int, default=64_000_000)
    p_sale.add_argument("--save", action="store_true")

    p_sim = sub.add_parser("sim-10k", help="Run fixed-seed 10,000-household grid simulation")
    p_sim.add_argument("--count", type=int, default=10_000)
    p_sim.add_argument("--seed", type=int, default=20261222)
    p_sim.add_argument("--rate", type=float, default=3.0)
    p_sim.add_argument("--years", type=int, default=35)
    p_sim.add_argument("--save", action="store_true")

    sub.add_parser("list-sources", help="Init DB and dump verified primary sources")
    sub.add_parser("show-profile", help="Show resolved channel household simulation profile")

    args = parser.parse_args(argv)
    profile = load_household_profile(args.channel)
    if args.db is None:
        args.db = Path(profile["db_path"])
    if args.cmd == "show-profile":
        print(json.dumps(profile, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "calc-ltv":
        payload = compare_ltv_cliff(
            property_price_yen=args.property_price,
            down_payment_a_yen=args.down_a,
            down_payment_b_yen=args.down_b,
            years=args.years,
            period=args.period,
        )
        if args.save:
            payload["saved_run_id"] = save_simulation_run(
                "ltv_cliff",
                {
                    "property_price_yen": args.property_price,
                    "down_a": args.down_a,
                    "down_b": args.down_b,
                    "years": args.years,
                    "period": args.period,
                },
                payload,
                db_path=args.db,
            )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "calc-sale":
        payload = calc_early_sale_net(
            loan_yen=args.loan,
            annual_rate_pct=args.rate,
            loan_years=args.loan_years,
            sale_after_years=args.sale_year,
            sale_price_yen=args.sale_price,
        )
        if args.save:
            payload["saved_run_id"] = save_simulation_run("early_sale", payload, payload, db_path=args.db)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "sim-10k":
        payload = simulate_10k_households(
            count=args.count,
            seed=args.seed,
            annual_rate_pct=args.rate,
            horizon_years=args.years,
        )
        if args.save:
            payload["saved_run_id"] = save_simulation_run(
                "household_10k_grid",
                payload["assumptions"],
                payload["results"],
                seed=args.seed,
                db_path=args.db,
            )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "list-sources":
        conn = init_db(args.db)
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute("SELECT * FROM policy_sources ORDER BY published_date DESC")]
        conn.close()
        print(json.dumps({"db_path": str(args.db), "sources": rows}, ensure_ascii=False, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
