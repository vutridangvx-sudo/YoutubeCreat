"""Unit tests for src/hokai_household_sim.py verifying Hokai-Studio-30-Ngay.md math & edge cases."""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import hokai_household_sim as sim


class HokaiHouseholdSimTests(unittest.TestCase):
    def test_zero_interest_amortization(self) -> None:
        res = sim.amortize_equal_payment(42_000_000, 0.0, 420)
        self.assertEqual(res.monthly_payment_yen, 100_000)
        self.assertEqual(res.total_payment_yen, 42_000_000)
        self.assertEqual(res.total_interest_yen, 0)

        bal_mid = sim.balance_after_months(42_000_000, 0.0, 420, 120)
        self.assertEqual(bal_mid["remaining_balance_yen"], 30_000_000)
        self.assertEqual(bal_mid["interest_paid_yen"], 0)

    def test_opening_episode_80pct_ltv_cliff_matches_spec(self) -> None:
        """Verify exact Section 3 table numbers from Hokai-Studio-30-Ngay.md."""
        out = sim.compare_ltv_cliff(
            property_price_yen=80_000_000,
            down_payment_a_yen=16_000_000,
            down_payment_b_yen=15_900_000,
            years=35,
            period="2027_01",
        )
        self.assertEqual(out["case_a"]["loan_yen"], 64_000_000)
        self.assertEqual(out["case_a"]["ltv_pct"], 80.0)
        self.assertEqual(out["case_a"]["annual_rate_pct"], 1.75)
        self.assertEqual(out["case_a"]["monthly_payment_yen"], 203_890)
        self.assertEqual(out["case_a"]["total_interest_yen"], 21_633_658)

        self.assertEqual(out["case_b"]["loan_yen"], 64_100_000)
        self.assertEqual(out["case_b"]["ltv_pct"], 80.125)
        self.assertEqual(out["case_b"]["annual_rate_pct"], 2.00)
        self.assertEqual(out["case_b"]["monthly_payment_yen"], 212_339)
        self.assertEqual(out["case_b"]["total_interest_yen"], 25_082_563)

        self.assertEqual(out["comparison"]["total_interest_diff_yen"], 3_448_905)
        self.assertEqual(sim.lookup_docomo_smtb_rate(80.0, "2027_01")["annual_rate_pct"], 1.75)
        self.assertEqual(sim.lookup_docomo_smtb_rate(80.01, "2027_01")["annual_rate_pct"], 2.00)
        self.assertEqual(sim.lookup_docomo_smtb_rate(90.0, "2027_01")["annual_rate_pct"], 2.00)
        self.assertEqual(sim.lookup_docomo_smtb_rate(95.0, "2027_01")["annual_rate_pct"], 2.25)
        self.assertEqual(sim.lookup_docomo_smtb_rate(105.0, "2027_01")["annual_rate_pct"], 2.50)

    def test_early_sale_and_breakeven(self) -> None:
        sale = sim.calc_early_sale_net(
            loan_yen=80_000_000,
            annual_rate_pct=1.75,
            loan_years=50,
            sale_after_years=10,
            sale_price_yen=64_000_000,
        )
        self.assertGreater(sale["remaining_balance_yen"], 64_000_000)
        self.assertTrue(sale["is_underwater"])
        self.assertGreater(sale["breakeven_sale_price_yen"], sale["remaining_balance_yen"])

        be = sim.calc_early_sale_net(
            loan_yen=80_000_000,
            annual_rate_pct=1.75,
            loan_years=50,
            sale_after_years=10,
            sale_price_yen=sale["breakeven_sale_price_yen"],
        )
        self.assertGreaterEqual(be["net_cash_after_sale_yen"], 0)
        self.assertLessEqual(be["net_cash_after_sale_yen"], 10)

    def test_10k_simulation_reproducibility_and_sqlite_persistence(self) -> None:
        run1 = sim.simulate_10k_households(count=1_000, seed=20261222, annual_rate_pct=3.0)
        run2 = sim.simulate_10k_households(count=1_000, seed=20261222, annual_rate_pct=3.0)
        self.assertEqual(run1["results"], run2["results"])
        res = run1["results"]
        self.assertGreaterEqual(res["ever_cashflow_deficit_count"], res["buffer_depleted_count"])
        self.assertGreaterEqual(res["buffer_depleted_count"], res["payment_insolvency_count"])
        self.assertEqual(sum(res["grid_100x100_counts"].values()), 1_000)

        with tempfile.TemporaryDirectory() as td:
            db_file = Path(td) / "sim_test.db"
            row_id = sim.save_simulation_run(
                "household_10k_grid",
                run1["assumptions"],
                run1["results"],
                seed=20261222,
                db_path=db_file,
            )
            self.assertEqual(row_id, 1)
            self.assertTrue(db_file.exists())

    def test_five_year_and_125pct_rule_erosion_and_unpaid_interest(self) -> None:
        # Baseline constant rate 0.475% vs step-up to 2.475% & extreme 3.60% unpaid-interest trigger
        flat = sim.simulate_five_year_rule(
            principal_yen=50_000_000,
            total_years=35,
            rate_schedule_by_half_year=[0.475] * 20,
            has_5y_125_rule=True,
        )
        rising = sim.simulate_five_year_rule(
            principal_yen=50_000_000,
            total_years=35,
            has_5y_125_rule=True,
        )
        # Monthly payment stays identical for years 1..5, yet Year-5 remaining balance is much higher
        self.assertEqual(rising["yearly_snapshots"][0]["monthly_payment_yen"], rising["yearly_snapshots"][4]["monthly_payment_yen"])
        self.assertGreater(
            rising["yearly_snapshots"][4]["remaining_balance_yen"],
            flat["yearly_snapshots"][4]["remaining_balance_yen"] + 2_000_000,
        )
        # Year 6 hits 125% cap when uncapped exceeds 1.25x
        extreme = sim.simulate_five_year_rule(
            principal_yen=50_000_000,
            total_years=35,
            rate_schedule_by_half_year=[0.475, 0.475, 2.0, 2.5, 3.2, 3.6, 3.6, 3.6, 3.6, 3.6] + [3.6] * 10,
            has_5y_125_rule=True,
        )
        self.assertGreater(extreme["unpaid_interest_months_count"], 0)
        self.assertLessEqual(
            extreme["year6_capped_125_payment_yen"],
            int(extreme["initial_monthly_payment_yen"] * 1.25),
        )

    def test_pair_loan_single_income_depletion(self) -> None:
        res35 = sim.simulate_pair_loan_single_income_shock(loan_years=35, initial_savings_yen=3_600_000)
        res50 = sim.simulate_pair_loan_single_income_shock(loan_years=50, initial_savings_yen=3_600_000)
        self.assertGreater(res35["pre_shock"]["monthly_surplus_yen"], 100_000)
        self.assertLess(res35["post_shock"]["monthly_deficit_or_surplus_yen"], -100_000)
        self.assertIsNotNone(res35["savings_depletion_month"])
        self.assertIsNotNone(res50["savings_depletion_month"])
        # 35-year higher monthly obligation depletes savings faster than 50-year, while 50-year keeps higher debt
        self.assertLess(res35["savings_depletion_month"], res50["savings_depletion_month"])

    def test_question_miner_and_checkpoint_rules(self) -> None:
        qs = sim.mine_viewer_questions(
            [
                "もし金利が3%なら50年ローンはどうなる？ @taro_123",
                "もし金利が3%なら50年ローンはどうなる？   @taro_123",
                "勉強になりました！",
                "賃貸と持ち家を比較してほしい user@example.com",
            ]
        )
        self.assertEqual(len(qs), 2)
        self.assertNotIn("@taro_123", qs[0])
        self.assertNotIn("user@example.com", qs[1])

        cp = sim.evaluate_checkpoint(
            checkpoint_hours=48,
            views=4500,
            median_prev5_views=300.0,
            impressions=1200,
            ctr_pct=3.2,
            stay_30s_pct=58.0,
        )
        self.assertIn("test_alternate_title_or_thumbnail", cp["recommended_actions"])
        self.assertIn("lead_with_numeric_result_in_first_5s", cp["recommended_actions"])
        self.assertIn("breakout_10x_prioritize_3_new_angles", cp["recommended_actions"])


if __name__ == "__main__":
    unittest.main()
