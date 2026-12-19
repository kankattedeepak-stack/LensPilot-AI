"""Trusted complete stock and delivery CSV integration. No network or merchant data."""
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from eyewear.db import connect
from eyewear.engine import reserve, shop
from eyewear.simulate import DEMO_TIME as NOW, PROFILE, QUERY, seed_catalog, seed_live
from eyewear.snapshot_feed import SnapshotFeed


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.stock, self.routes = root/"stock.csv", root/"routes.csv"
        self.feed = SnapshotFeed(self.stock, self.routes)
        self.db = connect()
        self.addCleanup(self.db.close)
        seed_catalog(self.db, 2)
        seed_live(self.db, NOW)
        self.stamp = int(NOW.timestamp())
        self.write()

    def write(self, qty=1, delta=0):
        self.stock.write_text(f"product_id,node,qty,asof\nDEMO00000,LOCAL-1,{qty},{self.stamp+delta}\n",encoding="utf-8-sig")
        self.routes.write_text(f"node,city,days,fee_paise,asof\nLOCAL-1,Pune,1,1500,{self.stamp+delta}\n",encoding="utf-8")

    def refresh(self, seconds=0, initial=False):
        return self.feed.refresh(self.db, NOW+timedelta(seconds=seconds), initial=initial)

    def search(self, seconds=0):
        return shop(self.db,QUERY,PROFILE,now=NOW+timedelta(seconds=seconds))

    def test_replaces_synthetic_snapshot_then_reloads_only_when_changed(self):
        self.assertTrue(self.refresh(initial=True))
        self.assertEqual(self.db.execute("SELECT count(*) FROM stock").fetchone()[0],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM capabilities").fetchone()[0],2)
        self.assertEqual(self.search()["cart"]["node"], "LOCAL-1")
        self.assertEqual(self.search()["cart"]["pricing"]["delivery_paise"],1500)
        with patch.object(Path, "open", side_effect=AssertionError("unexpected CSV scan")):
            self.assertFalse(self.refresh(1))
        rev=self.feed.revision
        self.write(0,2)
        self.assertTrue(self.refresh(2))
        self.assertGreater(self.feed.revision,rev)
        self.assertEqual(self.search(2)["status"],"no_match")

    def test_bad_initial_files_fail_before_synthetic_rows_change(self):
        old=[tuple(row) for row in self.db.execute("SELECT * FROM stock")]
        for bad in ("SOMEONE-ELSE,WH-01,1,", "DEMO00000,WH-01,-1,","DEMO00000,WH-01,1.5,",
                    "DEMO00000,WH-01,1,extra,", "DEMO00000,,1,"):
            self.write()
            with self.stock.open("a",encoding="utf-8") as f:
                f.write(f"{bad}{self.stamp}\n")
            with self.assertRaises(ValueError):
                self.refresh(initial=True)
            self.assertEqual(old,[tuple(row) for row in self.db.execute("SELECT * FROM stock")])
        self.assertFalse(self.feed.available)

    def test_full_file_invalidates_omitted_nodes_without_deleting_hold(self):
        self.refresh(initial=True)
        q=self.search()
        self.assertEqual(reserve(self.db,QUERY,PROFILE,q,"feed-hold",now=NOW)["status"],"held")
        self.stock.write_text("product_id,node,qty,asof\n",encoding="utf-8")
        self.refresh(1)
        self.assertTrue(self.feed.available)
        self.assertEqual(self.search(1)["status"],"no_match")
        self.assertEqual(self.db.execute("SELECT qty FROM stock").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM holds").fetchone()[0],1)
        self.db.execute("DELETE FROM holds")
        self.assertEqual(self.search(2)["status"],"no_match")
        self.write(1,3)
        self.refresh(3)
        self.assertEqual(self.search(3)["status"],"cart")

    def test_invalid_file_disables_both_sources_then_recovers(self):
        self.refresh(initial=True)
        for bad in (f"LOCAL-1,pune,366,0,{self.stamp+1}", f"LOCAL-1,pune,2,-1,{self.stamp+1}",
                    f"LOCAL-1,pune,1,0,{self.stamp+1}\nLOCAL-1,Pune,1,0,{self.stamp+1}"):
            self.write(2,1)
            self.routes.write_text("node,city,days,fee_paise,asof\n"+bad+"\n",encoding="utf-8")
            self.refresh(1)
            self.assertFalse(self.feed.available)
            self.assertEqual(self.search(1)["status"],"no_match")
            self.assertTrue(self.feed.error)
        self.write(2,1)
        self.refresh(1)
        self.assertTrue(self.feed.available)
        self.assertEqual(self.feed.error,"")
        self.assertEqual(self.search(1)["status"],"cart")
        self.stock.unlink()
        self.refresh(2)
        self.assertFalse(self.feed.available)
        self.assertEqual(self.search(2)["status"],"no_match")

    def test_duplicate_stale_future_and_conflicting_versions(self):
        self.refresh(initial=True)
        with self.stock.open("a",encoding="utf-8") as f:
            f.write(f"DEMO00000,LOCAL-1,1,{self.stamp}\n")
        self.refresh(1)
        self.assertFalse(self.feed.available)
        for qty,delta in [(1,2), (2,0), (1,-1), (1,-400)]:
            self.write(qty,delta)
            self.refresh(1)
            self.assertFalse(self.feed.available)
            self.assertEqual(self.search(1)["status"],"no_match")
        self.write(2,1)
        self.refresh(1)
        self.assertTrue(self.feed.available)

    def test_no_automatic_feed_heartbeat(self):
        self.refresh(initial=True)
        self.refresh(300)
        self.assertTrue(self.feed.available)
        self.refresh(301)
        self.assertFalse(self.feed.available)
        self.assertEqual(self.search(301)["status"],"no_match")
        self.write(1,302)
        self.refresh(302)
        self.assertTrue(self.feed.available)
        self.assertEqual(self.search(302)["status"],"cart")

    def test_removed_key_cannot_reappear_via_same_source_version(self):
        self.refresh(initial=True)
        self.routes.write_text("node,city,days,fee_paise,asof\n",encoding="utf-8")
        self.refresh(1)
        self.assertEqual(self.search(1)["status"],"no_match")
        self.write(1,0)
        self.refresh(2)
        self.assertFalse(self.feed.available)
        self.write(1,2)
        self.refresh(2)
        self.assertTrue(self.feed.available)

    def test_failed_publish_disables_new_quotes_and_preserves_existing_hold(self):
        self.refresh(initial=True)
        q=self.search()
        self.assertEqual(reserve(self.db,QUERY,PROFILE,q,"test-hold",now=NOW)["status"],"held")
        self.db.execute("""CREATE TRIGGER fail_route BEFORE INSERT ON routes
                         BEGIN SELECT RAISE(ABORT, 'private secret'); END""")
        self.write(2,1)
        self.refresh(1)
        self.assertFalse(self.feed.available)
        self.assertNotIn("secret",self.feed.error)
        self.assertEqual(self.db.execute("SELECT count(*) FROM holds").fetchone()[0],1)
        self.assertEqual(self.search(1)["status"],"no_match")
        self.db.execute("DROP TRIGGER fail_route")
        self.refresh(2)
        self.assertTrue(self.feed.available)
        self.assertEqual(self.search(2)["status"],"cart")

    def test_invalid_scan_is_bounded_and_changed_file_is_seen_immediately(self):
        self.refresh(initial=True)
        self.write(-1,1)
        self.refresh(1)
        with patch.object(Path, "open", side_effect=AssertionError("repeated failed scan")):
            self.assertFalse(self.refresh(1))
        self.write(0,1)
        self.assertTrue(self.refresh(1))
        self.assertTrue(self.feed.available)
