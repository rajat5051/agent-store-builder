"""Run: python -m unittest discover -s tests"""

import json
import os
import sqlite3
import tempfile
import unittest
import urllib.error
import urllib.request
from contextlib import closing
from pathlib import Path
from unittest import mock

from shop_server.backup import backup
from shop_server.client import ApiClient
from shop_server.config import DB_NAME
from shop_server.db import Store
from shop_server.server import VastraServer

GOOD = "correct-horse-battery"


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ)
        self.env.start()
        os.environ.pop("VASTRA_OWNER_PASSCODE", None)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def server(self, **kwargs):
        server = VastraServer(data_dir=self.dir, host="127.0.0.1", port=0, passcode=GOOD, **kwargs).start()
        self.addCleanup(server.stop)
        return server, ApiClient(server.url)

    def test_login_is_rate_limited(self):
        _, client = self.server()
        codes = [client.login("wrong")[0] for _ in range(6)]
        self.assertEqual(codes, [401] * 5 + [429])
        self.assertEqual(client.login(GOOD)[0], 429)

    def test_success_resets_the_counter(self):
        _, client = self.server()
        for _ in range(4):
            client.login("wrong")
        self.assertEqual(client.login(GOOD)[0], 200)
        self.assertEqual(client.login("wrong")[0], 401)

    def test_orders_are_rate_limited(self):
        _, client = self.server(order_limit=2)
        codes = [client.post("/api/orders", {"items": []})[0] for _ in range(3)]
        self.assertEqual(codes[-1], 429)

    def test_headers_and_video_ranges(self):
        _, client = self.server(production=True)
        status, headers, body = client.request("GET", "/assets/brand-film.mp4", headers={"Range": "bytes=0-99"})
        self.assertEqual((status, len(body)), (206, 100))
        self.assertIn("script-src 'self'", headers["content-security-policy"])
        self.assertIn("strict-transport-security", headers)

    def test_compression_and_revalidation(self):
        _, client = self.server()
        status, headers, body = client.request("GET", "/script.js", headers={"Accept-Encoding": "gzip"})
        self.assertEqual((status, headers["content-encoding"]), (200, "gzip"))
        again = client.request("GET", "/script.js", headers={"Accept-Encoding": "gzip", "If-None-Match": headers["etag"]})
        self.assertEqual((again[0], again[2]), (304, b""))

    def test_dashboard_edits_reach_the_shop(self):
        server, client = self.server()
        client.login(GOOD)
        first = server.store.list_products()[0]
        client.patch(f"/api/admin/products/{first['id']}", {"price_paise": 123400, "name": "New <b>name"})
        client.post("/api/admin/products", {"id": "gift-card", "name": "Gift card", "category": "Extras", "price_paise": 50000})
        script = client.request("GET", "/products.js")[2].decode()
        catalogue = {item["id"]: item for item in json.loads(script.split("=", 1)[1].strip().rstrip(";"))}
        self.assertEqual((catalogue[first["id"]]["price"], catalogue[first["id"]]["name"]), (1234, "New bname"))
        self.assertTrue(catalogue["gift-card"]["colors"] and catalogue["gift-card"]["sizes"])

    def test_photo_upload(self):
        server, client = self.server()
        jpg = b"\xff\xd8\xff\xe0" + b"photo" * 50
        def post(data):
            return self.upload(client, data)

        self.assertEqual(post(jpg)[0], 401)
        client.login(GOOD)
        for bad in (b"<svg onload=alert(1)>", b"<html>", b"", b"\xff\xd8\xff" + b"x" * 3_000_001):
            self.assertIn(post(bad)[0], (400, 413, 415), bad[:10])
        status, payload = post(jpg)
        self.assertEqual(status, 201)
        image = payload["image"]
        first = server.store.list_products()[0]
        colors = [{"name": "Red", "hex": "#ff0000", "image": image}, {"name": "Blue", "hex": "#0000ff"}]
        self.assertEqual(client.patch(f"/api/admin/products/{first['id']}", {"image": image, "colors": colors})[0], 200)
        status, headers, body = client.request("GET", "/" + image, token=None)
        self.assertEqual((status, headers["content-type"], body), (200, "image/jpeg", jpg))
        reopened = Store(server.db_path)  # a restart must keep the owner's photo
        self.assertEqual(reopened.get_product(first["id"])["image"], image)
        for wrong in ("https://example.com/a.jpg", "../secret", "media/../x.jpg"):
            self.assertEqual(client.patch(f"/api/admin/products/{first['id']}", {"image": wrong})[0], 400)

    @staticmethod
    def upload(client, data):
        request = urllib.request.Request(client.base_url + "/api/admin/images", data=data, method="POST",
                                         headers={"Authorization": f"Bearer {client.token}", "Content-Type": "image/jpeg"})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, None
        except OSError:  # an oversized upload may be cut off while it is still being sent
            return 413, None

    def test_colour_is_ordered_and_stock_is_shared(self):
        server, client = self.server()
        product = next(item for item in server.store.list_products() if len(item["colors"]) > 1)
        one, two = (color["name"] for color in product["colors"][:2])
        line = {"product_id": product["id"], "size": product["sizes"][0]}
        status, payload = client.post("/api/orders", {"items": [{**line, "color": one, "qty": 1}, {**line, "color": two, "qty": 2}]})
        self.assertEqual(status, 201)
        self.assertEqual([(item["color"], item["qty"]) for item in payload["invoice"]["items"]], [(one, 1), (two, 2)])
        self.assertEqual(client.post("/api/orders", {"items": [{**line, "color": "Nope", "qty": 1}]})[0], 422)
        server.store.adjust_stock(product["id"], set_to=5)
        both = {"items": [{**line, "color": one, "qty": 3}, {**line, "color": two, "qty": 3}]}
        self.assertEqual(client.post("/api/orders", both)[0], 409)  # 6 wanted, 5 left
        self.assertEqual(server.store.get_product(product["id"])["stock"], 5)

    def test_older_database_is_upgraded(self):
        path = self.dir / "old.db"
        Store(path)
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("ALTER TABLE invoice_items DROP COLUMN color")
            conn.execute("DROP TABLE images")
            conn.commit()
        store = Store(path)
        product = store.list_products()[0]
        order = store.create_order({"items": [{"product_id": product["id"], "qty": 1}]})
        self.assertEqual(order["invoice"]["items"][0]["color"], "")

    def test_path_traversal_is_blocked(self):
        _, client = self.server()
        self.assertEqual(client.request("GET", "/..%2fREADME.md")[0], 404)

    def test_production_needs_a_strong_passcode(self):
        with self.assertRaises(ValueError):
            Store(self.dir / "a.db", passcode="123456", production=True)

    def test_production_rotates_passcode_and_writes_no_file(self):
        first = Store(self.dir / "a.db", passcode=GOOD, production=True)
        token = first.login(GOOD)["token"]
        second = Store(self.dir / "a.db", passcode=GOOD + "-new", production=True)
        self.assertFalse(second.verify_passcode(GOOD))
        self.assertIsNone(second.session_info(token))
        self.assertFalse((self.dir / "owner-passcode.txt").exists())

    def test_backup(self):
        Store(self.dir / DB_NAME, passcode=GOOD)
        self.assertGreater(backup(self.dir).stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
