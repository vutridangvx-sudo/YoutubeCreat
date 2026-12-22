from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import shot_asset_hunter  # noqa: E402
import trend_forecaster  # noqa: E402


class TestMultiMarketVisualGrounding(unittest.TestCase):
    def test_vietnam_domestic_grounding_and_queries(self) -> None:
        geo = shot_asset_hunter.resolve_beat_geography(
            "Bỏ bốn năm thanh xuân lấy tấm bằng đại học, vậy mà cử nhân thất nghiệp 3,07%.",
            episode_context="Cử nhân thất nghiệp cao hơn người không bằng cấp",
            target_market="vi",
        )
        self.assertEqual(geo, "vn")

        qs = shot_asset_hunter.derive_beat_queries(
            "Người thợ điện, thợ máy đứng xưởng sửa máy thật.",
            episode_context="Cử nhân thất nghiệp cao hơn người không bằng cấp",
            target_market="vi",
        )
        self.assertEqual(len(qs), 2)
        self.assertIn("Việt Nam", qs[0])
        self.assertTrue(qs[1].startswith("Vietnam "))

        rel = trend_forecaster.compute_query_relevance(
            qs[0],
            "Bên trong nhà xưởng cơ khí chính xác tại Việt Nam - Kỹ thuật viên vận hành máy CNC 4K",
        )
        self.assertGreaterEqual(rel["relevance_score"], 55.0)

    def test_polish_korea_inflections_ground_to_korea_not_home_market(self) -> None:
        ctx = "Dlaczego Korea Północna była bogatsza od Południowej"
        geo_kp = shot_asset_hunter.resolve_beat_geography(
            "W 1973 roku statystyczny mieszkaniec Korei Północnej był bogatszy.",
            episode_context=ctx,
            target_market="pl",
        )
        self.assertEqual(geo_kp, "kp")
        geo_kr = shot_asset_hunter.resolve_beat_geography(
            "Dziś, według szacunków Banku Korei, dochód na mieszkańca jest 28 razy niższy.",
            episode_context=ctx,
            target_market="pl",
        )
        self.assertEqual(geo_kr, "kr")
        geo_ctx = shot_asset_hunter.resolve_beat_geography(
            "Ten sam półwysep, ten sam język.",
            episode_context=ctx,
            target_market="pl",
        )
        self.assertEqual(geo_ctx, "kp")

    def test_japan_domestic_grounding_and_cjk_relevance(self) -> None:
        geo = shot_asset_hunter.resolve_beat_geography(
            "大卒の就職率は高い一方で、現場の技術者が深刻に不足しています。",
            episode_context="なぜ日本の雇用構造は逆転しているのか",
            target_market="ja",
        )
        self.assertEqual(geo, "jp")

        qs = shot_asset_hunter.derive_beat_queries(
            "町工場で働く熟練の技術者が機械加工を支えています。",
            target_market="ja",
        )
        self.assertEqual(len(qs), 2)
        self.assertIn("日本", qs[0])
        self.assertTrue(qs[1].startswith("Japan "))

        rel_match = trend_forecaster.compute_query_relevance(
            "日本の町工場 製造業 技術者 機械加工",
            "【4K】日本の町工場・製造業の現場 熟練技術者による精密機械加工",
        )
        rel_mismatch = trend_forecaster.compute_query_relevance(
            "日本の町工場 製造業 技術者 機械加工",
            "Cute puppies playing in American backyard",
        )
        self.assertGreater(rel_match["relevance_score"], 65.0)
        self.assertLess(rel_mismatch["relevance_score"], 20.0)

    def test_poland_domestic_grounding_and_polish_l_stroke_and_substring_safety(self) -> None:
        # Must NOT false-trigger 'esa' from 'prezesa' or 'mit' from 'limit'!
        geo = shot_asset_hunter.resolve_beat_geography(
            "Decyzja prezesa banku o zmianie limitu kredytowego uderza w młodych pracowników.",
            episode_context="Rynek pracy i finanse nad Wisłą",
            target_market="pl",
        )
        self.assertEqual(geo, "pl")

        qs_uni = shot_asset_hunter.derive_beat_queries(
            "Młodzi absolwenci odbierają dyplom na uczelni, ale rynek się zmienia.",
            target_market="pl",
        )
        self.assertEqual(len(qs_uni), 2)
        self.assertIn("Polska", qs_uni[0])
        self.assertTrue(qs_uni[1].startswith("Poland "))

        # Polish ł -> l normalization in compute_query_relevance
        rel_pl = trend_forecaster.compute_query_relevance(
            "szkoła przemysł złoty Wrocław",
            "Nowoczesny przemysł i szkoła techniczna — Wrocław 4K",
            description="Polski przemysł maszynowy oraz szkoła zawodowa we Wrocławiu.",
        )
        self.assertGreaterEqual(rel_pl["relevance_score"], 60.0)
        self.assertIn("szkola", rel_pl["matched_tokens"])
        self.assertIn("przemysl", rel_pl["matched_tokens"])
        self.assertIn("wroclaw", rel_pl["matched_tokens"])

    def test_indonesia_domestic_grounding_and_binasa_safety(self) -> None:
        # 'binasa' must NOT trigger 'nasa' universal space keyword
        geo = shot_asset_hunter.resolve_beat_geography(
            "Banyak usaha kecil hampir binasa, namun teknisi bengkel mesin tetap dicari.",
            target_market="id",
        )
        self.assertEqual(geo, "id")
        qs = shot_asset_hunter.derive_beat_queries(
            "Teknisi mekanik bekerja di bengkel mesin pabrik.",
            target_market="id",
        )
        self.assertEqual(len(qs), 2)
        self.assertIn("Indonesia", qs[0])
        self.assertTrue(qs[1].startswith("Indonesia "))

    def test_explicit_foreign_country_overrides_home_market(self) -> None:
        # Mentioning MIT / USA on a Vietnamese channel -> 'us'
        geo_us = shot_asset_hunter.resolve_beat_geography(
            "Nghiên cứu mới nhất của Viện Công nghệ MIT tại Hoa Kỳ chỉ ra nghịch lý.",
            target_market="vi",
        )
        self.assertEqual(geo_us, "us")
        qs_us = shot_asset_hunter.derive_beat_queries(
            "Các sinh viên tốt nghiệp tại MIT bước ra thị trường lao động Hoa Kỳ.",
            target_market="vi",
        )
        self.assertTrue(any("USA" in q for q in qs_us), f"Expected USA anchor in {qs_us}")

        # Mentioning Germany / Volkswagen on a Polish channel -> 'de'
        geo_de = shot_asset_hunter.resolve_beat_geography(
            "Fabryki koncernu Volkswagen w Niemczech ograniczają zmiany produkcyjne.",
            target_market="pl",
        )
        self.assertEqual(geo_de, "de")
        qs_de = shot_asset_hunter.derive_beat_queries(
            "Fabryka samochodów i linia produkcyjna Volkswagen w Niemczech.",
            target_market="pl",
        )
        self.assertTrue(any("Germany" in q for q in qs_de), f"Expected Germany anchor in {qs_de}")

        # Mentioning Shenzhen / China on a Japanese channel -> 'cn'
        geo_cn = shot_asset_hunter.resolve_beat_geography(
            "中国の深圳にある巨大工場では自動化が急速に進んでいます。",
            target_market="ja",
        )
        self.assertEqual(geo_cn, "cn")

    def test_universal_space_science_exemption_for_kosmos_pl(self) -> None:
        geo_space = shot_asset_hunter.resolve_beat_geography(
            "Supermasywna czarna dziura w centrum odległej galaktyki pochłania materię.",
            episode_context="Kosmos do snu: Tajemnice czarnych dziur",
            target_market="pl",
        )
        self.assertEqual(geo_space, "universal")

        qs_space = shot_asset_hunter.derive_beat_queries(
            "Teleskop Hubble uchwycił narodziny gwiazd w mgławicy.",
            episode_context="Kosmos do snu: Tajemnice wszechświata",
            target_market="pl",
        )
        for q in qs_space:
            self.assertNotIn("Poland", q)
            self.assertNotIn("Polska", q)

    def test_decompose_emits_beat_geography_across_markets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan_pl.json"
            p.write_text(
                json.dumps(
                    {
                        "channel_id": "mapa_ekonomii_pl",
                        "target_market": "pl",
                        "title": "Dlaczego młodzi programiści szukają pracy dłużej?",
                        "scenes": [
                            {
                                "scene_id": "s01",
                                "narration": "Młodzi studenci w Polsce kończą studia wyższe i przez wiele miesięcy szukają pierwszej stabilnej pracy biurowej. Tymczasem ogromne fabryki motoryzacyjne w Niemczech ograniczają zmiany produkcyjne oraz zwalniają tysiące doświadczonych pracowników.",
                                "visual_intent": "Studenci na uniwersytecie oraz zakład przemysłowy",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            sheet = shot_asset_hunter.decompose_plan_to_shot_sheet(p, max_beat_sec=4.0)
            geos = [b["beat_geography"] for b in sheet["beats"]]
            self.assertIn("pl", geos)
            self.assertIn("de", geos)


if __name__ == "__main__":
    unittest.main()
