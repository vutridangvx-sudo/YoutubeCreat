import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import growth_review as g

NOW = datetime.now(timezone.utc)


class Growth(unittest.TestCase):
    def test_public_only(self):
        def item(privacy, channel, age):
            return dict(id="v", snippet=dict(title="x", channelId=channel,
                        publishedAt=(NOW-timedelta(hours=age)).isoformat()),
                        status=dict(privacyStatus=privacy), statistics=dict(viewCount="0"),
                        contentDetails=dict(duration="PT5M"))
        items = [item("private","a",1), item("unlisted","a",1), item("public","b",1),
                 item("public","a",-2), item("public","a",49)]
        rows = list(g.public_rows(items, "a", {}, NOW))
        self.assertEqual([(x["format"], x["views"]) for x in rows], [("long",0)])

    def test_snapshots(self):
        db = sqlite3.connect(":memory:")
        def at(hours):
            return g.checkpoints(db, "c", [dict(id="v", published="date", age_h=hours, views=hours)], NOW)
        self.assertEqual(at(47), [])
        at(49)
        self.assertEqual(at(54)[0]["views"], 49)
        self.assertEqual(len(at(168)), 2)
        self.assertEqual(len(at(300)), 2)
        self.assertEqual(g.checkpoints(db, "b", [dict(id="v",published="date",age_h=300)], NOW), [])
        db.close()

    def test_diagnosis(self):
        self.assertEqual(g.diagnose(dict(format="short",views=200), {}), [])
        self.assertEqual(g.diagnose(dict(format="short",owner_views=400,stay=35,avg=87), {}), ["opening"])
        self.assertEqual(g.diagnose(dict(format="long",impressions=1000,ctr=1,avg=15,owner_views=58), {}),
                         ["thumbnail","retention"])
        self.assertEqual(g.diagnose(dict(format="long",impressions=10,ctr=1), {}), [])

    def test_cohort(self):
        cfg = dict(mix={"a":5,"b":5})
        rows = [dict(format="long",hours=48,id=str(n),views=n,pillar="b",title="test") for n in (5,10,100)]
        self.assertEqual(g.recommend(cfg, [], rows)[0], "b")
        rows[0]["format"] = "short"
        self.assertEqual(g.recommend(cfg, [], rows)[1], [])
        rows[0].update(format="long", hours=168)
        self.assertEqual(g.recommend(cfg, [], rows)[1], [])

    def test_studio_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"test.csv"
            path.write_text("Content,Stayed to watch (%),Views,Subscribers\nv,47.6,200,1\n",encoding="utf8")
            rows = [dict(id="v",format="short",published=(NOW-timedelta(days=2)).isoformat())]
            g.studio_csv(path,rows,datetime.now(timezone.utc))
            self.assertEqual(g.diagnose(rows[0],{}),["opening"])
            self.assertEqual(rows[0]["subs_per_1k"],5)

    def test_profiles(self):
        self.assertEqual(next(iter(g.profiles())), "hokai_keizai_jp")
        for cid, cfg in g.profiles().items():
            dna = json.loads((g.ROOT / f"config/channels/{cid}.json").read_text(encoding="utf8"))
            self.assertFalse(set(cfg["mix"]) - dna["content_pillars"].keys())
            self.assertEqual(sum(cfg["mix"].values()),10)

    def test_failure_isolation(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(g,"OUT",Path(tmp)), \
             patch.object(g,"collect",side_effect=[ValueError("secret"),([], "ok"),([], "ok")]):
            report = g.run()
            self.assertEqual(report["hokai_keizai_jp"], {"error":"ValueError"})
            self.assertEqual(report["rozsadny_portfel_pl"]["public"], 0)
            self.assertTrue((Path(tmp)/"latest.json").exists())
