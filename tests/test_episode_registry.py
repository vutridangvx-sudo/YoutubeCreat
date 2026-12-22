from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import episode_registry as er
import youtube_publisher as yp


class TestEpisodeRegistry(unittest.TestCase):
    def test_slug_normalization_and_no_prefix_collision(self) -> None:
        self.assertEqual(er.parse_run_slug("ep01_loan__long"), ("ep01_loan", "long"))
        self.assertEqual(er.parse_run_slug("ep01_loan__short"), ("ep01_loan", "short"))
        self.assertEqual(er.parse_run_slug("ep01_loan_short"), ("ep01_loan", "short"))
        self.assertEqual(er.parse_run_slug("ep01_loan"), ("ep01_loan", "long"))

        prods = {
            "ep01_bonus__long": {"publish_status": "published", "youtube_url": "https://youtu.be/bonus"},
            "ep02_tax__short_b": {"publish_status": "published", "youtube_url": "https://youtu.be/taxb"},
        }
        # `ep01` must NOT falsely match `ep01_bonus__long`
        self.assertIsNone(er.match_production_record("ep01", prods))
        self.assertIsNone(er.match_production_record("ep01", prods, stream_type="long"))
        # Variant short `<slug>__short_b` belongs to `ep02_tax`
        hit = er.match_production_record("ep02_tax", prods)
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertEqual(hit["youtube_url"], "https://youtu.be/taxb")

    def test_load_channel_productions_merges_publish_hub_over_minimal_channel_db(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            ch_db = data_dir / "hokai_keizai_jp.db"
            con_ch = sqlite3.connect(str(ch_db))
            try:
                # Minimal 3-column test schema (as used by test_codebase_gardener.py)
                con_ch.execute(
                    "CREATE TABLE productions (run_slug TEXT PRIMARY KEY, publish_status TEXT, youtube_url TEXT)"
                )
                con_ch.execute(
                    "INSERT INTO productions VALUES (?, ?, ?)",
                    ("ep01_loan__long", "draft_ready", ""),
                )
                con_ch.commit()
            finally:
                con_ch.close()

            pub_db = data_dir / "publish_hub.db"
            con_pub = yp.get_publish_db(pub_db)
            try:
                con_pub.execute(
                    """
                    INSERT INTO episode_publications (
                        episode_key, channel_id, episode_slug, stream_type,
                        publish_status, youtube_video_id, youtube_url,
                        scheduled_publish_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "hokai_keizai_jp::ep01_loan::long",
                        "hokai_keizai_jp",
                        "ep01_loan",
                        "long",
                        "scheduled",
                        "vid12345678",
                        "https://youtu.be/vid12345678",
                        "2026-12-25T17:30:00+07:00",
                        "2026-12-23T06:00:00",
                    ),
                )
                con_pub.commit()
            finally:
                con_pub.close()

            reg = er.EpisodeRegistry(data_dir=data_dir, publish_db_path=pub_db)
            merged = reg.load_channel_productions("hokai_keizai_jp")
            self.assertIn("ep01_loan__long", merged)
            self.assertEqual(merged["ep01_loan__long"]["publish_status"], "scheduled")
            self.assertEqual(merged["ep01_loan__long"]["youtube_url"], "https://youtu.be/vid12345678")
            self.assertEqual(merged["ep01_loan__long"]["source"], "publish_hub")

    def test_import_from_channel_db_preserves_scheduled_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            ch_db = data_dir / "hokai_keizai_jp.db"
            con_ch = sqlite3.connect(str(ch_db))
            try:
                con_ch.execute(
                    """
                    CREATE TABLE productions (
                        run_slug TEXT PRIMARY KEY,
                        publish_status TEXT,
                        youtube_url TEXT,
                        published_at TEXT
                    )
                    """
                )
                con_ch.execute(
                    "INSERT INTO productions VALUES (?, ?, ?, ?)",
                    ("ep01_loan__long", "published", "https://youtu.be/sched111111", "2026-12-28T17:30:00+07:00"),
                )
                con_ch.execute(
                    "INSERT INTO productions VALUES (?, ?, ?, ?)",
                    ("ep02_old__long", "published", "https://youtu.be/oldpub22222", "2026-12-10T17:30:00+07:00"),
                )
                con_ch.commit()
            finally:
                con_ch.close()

            pub_db = data_dir / "publish_hub.db"
            con_pub = yp.get_publish_db(pub_db)
            try:
                con_pub.execute(
                    """
                    INSERT INTO episode_publications (
                        episode_key, channel_id, episode_slug, stream_type,
                        publish_status, youtube_video_id, youtube_url,
                        scheduled_publish_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "hokai_keizai_jp::ep01_loan::long",
                        "hokai_keizai_jp",
                        "ep01_loan",
                        "long",
                        "scheduled",
                        "sched111111",
                        "https://youtu.be/sched111111",
                        "2026-12-28T17:30:00+07:00",
                        "2026-12-23T06:00:00",
                    ),
                )
                con_pub.commit()

                def _open_ch(cid: str) -> sqlite3.Connection:
                    c = sqlite3.connect(str(data_dir / f"{cid}.db"))
                    c.row_factory = sqlite3.Row
                    return c

                reg = er.EpisodeRegistry(data_dir=data_dir, publish_db_path=pub_db, runs_dir=Path(tmp) / "runs")
                imported = reg.import_published_from_channel_dbs(
                    con_pub,
                    ["hokai_keizai_jp"],
                    get_channel_conn_fn=_open_ch,
                    get_pub_fn=yp.get_publication_record,
                    upsert_pub_fn=yp.upsert_publication_record,
                    audit_fn=yp.log_audit_event,
                )
                self.assertEqual(imported, 1)
                # Scheduled episode MUST NOT be collapsed into `published`
                rec_sched = yp.get_publication_record(con_pub, "hokai_keizai_jp::ep01_loan::long")
                self.assertEqual(rec_sched["publish_status"], "scheduled")
                # Legacy published episode IS imported cleanly
                rec_old = yp.get_publication_record(con_pub, "hokai_keizai_jp::ep02_old::long")
                self.assertEqual(rec_old["publish_status"], "published")
                self.assertEqual(rec_old["youtube_url"], "https://youtu.be/oldpub22222")
            finally:
                con_pub.close()

    def test_reset_episode_publication_resets_both_dbs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            ch_db = data_dir / "map_keizai_jp.db"
            con_ch = sqlite3.connect(str(ch_db))
            try:
                con_ch.execute(
                    """
                    CREATE TABLE productions (
                        run_slug TEXT PRIMARY KEY,
                        publish_status TEXT,
                        youtube_url TEXT,
                        published_at TEXT
                    )
                    """
                )
                con_ch.execute(
                    "INSERT INTO productions VALUES (?, ?, ?, ?)",
                    ("ep05_elec__short", "published", "https://youtu.be/deadbeef001", "2026-12-23T10:30:00"),
                )
                con_ch.commit()
            finally:
                con_ch.close()

            pub_db = data_dir / "publish_hub.db"
            con_pub = yp.get_publish_db(pub_db)
            try:
                ep_key = "map_keizai_jp::ep05_elec::short"
                con_pub.execute(
                    """
                    INSERT INTO episode_publications (
                        episode_key, channel_id, episode_slug, stream_type,
                        publish_status, youtube_video_id, youtube_url,
                        scheduled_publish_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ep_key,
                        "map_keizai_jp",
                        "ep05_elec",
                        "short",
                        "scheduled",
                        "deadbeef001",
                        "https://youtu.be/deadbeef001",
                        "2026-12-23T10:30:00+07:00",
                        "2026-12-23T06:00:00",
                    ),
                )
                con_pub.commit()

                reg = er.EpisodeRegistry(data_dir=data_dir, publish_db_path=pub_db)
                res = reg.reset_episode_publication(
                    con_pub,
                    channel_id="map_keizai_jp",
                    episode_key=ep_key,
                    episode_slug="ep05_elec",
                    stream_type="short",
                    youtube_video_id="deadbeef001",
                    db_status="scheduled",
                    detail="video_deleted",
                    audit_fn=yp.log_audit_event,
                )
                con_pub.commit()
                self.assertEqual(res["channel_db_rows_reset"], 1)

                rec_pub = yp.get_publication_record(con_pub, ep_key)
                self.assertEqual(rec_pub["publish_status"], "ready")
                self.assertEqual(rec_pub["youtube_video_id"], "")
                self.assertEqual(rec_pub["youtube_url"], "")
            finally:
                con_pub.close()

            con_ch2 = sqlite3.connect(str(ch_db))
            try:
                row = con_ch2.execute(
                    "SELECT publish_status, youtube_url, published_at FROM productions WHERE run_slug = ?",
                    ("ep05_elec__short",),
                ).fetchone()
                self.assertEqual(row, ("draft_ready", "", ""))
            finally:
                con_ch2.close()

    def test_in_memory_list_runway_and_cache_safety_predicate(self) -> None:
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        try:
            yp.ensure_publish_schema(con)
            for ep_key, status, sched in (
                ("c1::ep1::long", "scheduled", "2026-12-25T17:30:00+07:00"),
                ("c1::ep2::long", "ready", ""),
                ("c1::ep3::long", "published", ""),
            ):
                cid, slug, st = ep_key.split("::")
                con.execute(
                    """
                    INSERT INTO episode_publications (
                        episode_key, channel_id, episode_slug, stream_type,
                        publish_status, scheduled_publish_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (ep_key, cid, slug, st, status, sched, "2026-12-23T06:00:00"),
                )
            con.commit()
            runway = er.EpisodeRegistry().list_runway(con, channel_id="c1")
            self.assertEqual(len(runway["scheduled"]), 1)
            self.assertEqual(len(runway["ready"]), 1)
            self.assertEqual(len(runway["published"]), 1)
        finally:
            con.close()

        self.assertTrue(er.is_production_published({"publish_status": "published", "youtube_url": ""}))
        self.assertFalse(er.is_production_published({"publish_status": "draft_ready", "youtube_url": "https://youtu.be/x"}))
        self.assertFalse(er.is_production_published({"publish_status": "ready", "youtube_url": ""}))
        self.assertFalse(er.is_production_published({"publish_status": "failed", "youtube_url": "https://youtu.be/x"}))


if __name__ == "__main__":
    unittest.main()
