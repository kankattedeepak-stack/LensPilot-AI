"""Negative controls for the independent scorer, using a hand-labelled store."""
from copy import deepcopy
import unittest

from eyewear.db import connect
from iteration0.oracle import STAMP, issues


class OracleTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.addCleanup(self.db.close)
        self.db.execute("""INSERT INTO products VALUES
            ('SKU','Polarized test frame','fixture','square','full rim','metal','black',
             'wide',139,17,51,145,150000,170000,NULL,NULL,'eyeframe')""")
        self.db.execute("INSERT INTO capabilities VALUES ('SKU',1,1,1,4,2,10)")
        self.db.execute("INSERT INTO stock VALUES ('SKU','WH',1,?)", (STAMP,))
        self.db.execute("INSERT INTO routes VALUES ('WH','pune',3,4900,?)", (STAMP,))
        self.profile = dict(width_mm=139, face_shape="oval", member=True, lens_kind="single_vision",
                            rx=dict(pd_mm=63, astigmatism=True, left=dict(sph=-1.5,cyl=0),
                                    right=dict(sph=-2,cyl=-1,axis=90)))
        self.spec = dict(category="eyeframe", city="pune", days=5, limit=209900, blue=True,
                         offers=True, attrs=dict(colour="black"), lens_kind="single_vision")
        self.cart = dict(product_id="SKU", name="Polarized test frame", brand="fixture", shape="square",
                         rim="full rim", material="metal", colour="black", classification="eyeframe",
                         city="pune", node="WH", blue_cut=True, lens_kind="single_vision",rx_checked=True,
                         fit=dict(width_mm=139,bridge_mm=17,lens_mm=51,temple_mm=145,size="wide",
                                  face_shape="oval",measured_width_mm=139,difference_mm=0),
                         pricing=dict(frame_paise=150000,lens_paise=30000,blue_cut_paise=40000,
                                      delivery_paise=4900,discount_paise=15000,offer="member10",
                                      total_paise=209900),
                         stock_asof=STAMP,route_asof=STAMP,delivery_date="2026-12-24",eta_days=5)

    def check(self, **kwargs):
        return issues(self.db,self.cart,self.spec,self.profile,**kwargs)

    def test_refuse_empty_or_unlabelled_cart(self):
        self.assertEqual(self.check(), [])
        for cart in [None, {}, {**self.cart, "second_pair": True}]:
            self.assertEqual(issues(self.db,cart,self.spec,self.profile),["malformed_cart"])

    def test_mutated_receipt_is_not_self_validating(self):
        for block, prop, value, expected in [
            ("pricing","total_paise",1,"pricing"),
            ("pricing","total_paise",209900.0,"pricing"),
            ("pricing","delivery_paise",0,"pricing"),
            ("pricing","discount_paise",15001,"pricing"),
            ("pricing","offer","save100","pricing"),
            ("fit","size","medium","fit"),
            ("fit","difference_mm",False,"fit"),
            ("fit","lens_mm",53,"fit"),
            (None,"name","other","source_metadata"),
            (None,"material","other","source_metadata"),
            (None,"product_id","fake","unknown_sku"),
            (None,"node","fake","stock"),
            (None,"city","mumbai","delivery_route"),
            (None,"stock_asof",STAMP-1,"stock"),
            (None,"route_asof",STAMP+1,"delivery_route"),
            (None,"delivery_date","2026-12-23","delivery_eta"),
            (None,"eta_days",4,"delivery_eta"),
            (None,"blue_cut",False,"lens_configuration"),
            (None,"lens_kind","plano","lens_configuration"),
            (None,"rx_checked",False,"lens_configuration"),
        ]:
            with self.subTest(prop=prop,block=block):
                bad = deepcopy(self.cart)
                (bad[block] if block else bad)[prop] = value
                self.assertIn(expected,issues(self.db,bad,self.spec,self.profile))

    def test_limits_check_recalculated_total_and_all_lab_days(self):
        self.spec.update(days=4,limit=209899)
        self.assertCountEqual(self.check(),["budget","delivery_eta"])
        self.cart["pricing"]["total_paise"] = 0
        self.assertCountEqual(self.check(),["budget","delivery_eta","pricing"])

    def test_disabled_offers_and_plano_overrides_saved_power(self):
        self.spec.update(days=None,limit=None,lens_kind="plano",blue=False,offers=False)
        self.cart.update(lens_kind="plano",rx_checked=False,blue_cut=False,
                         delivery_date="2026-12-22",eta_days=3)
        self.cart["pricing"].update(lens_paise=0,blue_cut_paise=0,discount_paise=0,offer=None,
                                    total_paise=154900)
        self.assertEqual(self.check(),[])
        self.spec.update(offers=True,use_member_offer=False)
        self.assertIn("pricing",self.check())
        self.cart["pricing"].update(discount_paise=10000,offer="save100",total_paise=144900)
        self.assertEqual(self.check(),[])

    def test_unverified_member_does_not_get_personal_rate(self):
        self.profile["member"] = False
        self.assertIn("pricing",self.check())

    def test_invalid_rx_or_mount_block_the_cart(self):
        for key, value in [("sph",-6),("cyl",-3),("axis",0),("sph",-2.12),("axis",181)]:
            with self.subTest(key=key):
                profile = deepcopy(self.profile)
                profile["rx"]["right"][key] = value
                self.assertIn("prescription",issues(self.db,self.cart,self.spec,profile))
        self.profile["rx"]["pd_mm"] = 54
        self.assertIn("prescription",self.check())
        self.db.execute("UPDATE capabilities SET blue_cut=0")
        self.assertIn("lens_configuration",self.check())

    def test_attributes_and_polarization_require_positive_source_evidence(self):
        self.spec.update(attrs={"shape":"round"},polarized=True)
        self.assertEqual(self.check(),["requested_attributes"])
        self.db.execute("UPDATE products SET name='Non-polarized test frame'")
        self.cart.update(name="Non-polarized test frame")
        self.assertIn("polarization",self.check())

    def test_profile_and_catalog_dimensions_are_independent(self):
        self.profile["fit_ranges"] = {"bridge_mm":[18,20]}
        self.assertIn("fit",self.check())
        self.profile.pop("fit_ranges")
        self.db.execute("UPDATE products SET bridge_mm=NULL")
        self.cart["fit"]["bridge_mm"] = None
        self.assertIn("fit",self.check())

    def test_last_unit_requires_a_matching_live_hold(self):
        self.assertIn("missing_hold",self.check(own_hold=True))
        self.db.execute("INSERT INTO holds VALUES ('hold-id','SKU','WH',?,'redacted')",(STAMP+120,))
        self.assertEqual(self.check(),["stock"])
        self.assertEqual(self.check(own_hold=True),[])
        self.assertEqual(self.check(own_hold="hold-id"),[])
        self.assertIn("missing_hold",self.check(own_hold="other"))
        self.db.execute("UPDATE holds SET expires=?",(STAMP,))
        self.assertEqual(self.check(),[])
        self.assertIn("missing_hold",self.check(own_hold="hold-id"))

    def test_future_and_expired_feeds_never_pass(self):
        for instant in (STAMP-301,STAMP+1):
            self.db.execute("UPDATE stock SET asof=?",(instant,))
            self.db.execute("UPDATE routes SET asof=?",(instant,))
            self.cart.update(stock_asof=instant,route_asof=instant)
            self.assertCountEqual(self.check(),["delivery_route","stock"])


if __name__ == "__main__":
    unittest.main()
