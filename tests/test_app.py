
"""Focused end-to-end tests for the Café Calle Ocho prototype."""

import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import app as app_module   # noqa: E402
import db as db_module     # noqa: E402


class CafeTestCase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "cafe_test.sqlite")
        app_module.app.config.update(
            DATABASE=self.db_path,
            TESTING=True,
        )
        with app_module.app.app_context():
            db_module.init_db()
        self.client = app_module.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    # -- helpers ----------------------------------------------------------

    def csrf(self):
        with self.client.session_transaction() as s:
            s["_csrf_token"] = "test-csrf-token"
        return {"_csrf_token": "test-csrf-token"}

    def query(self, sql, params=()):
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def scalar(self, sql, params=()):
        rows = self.query(sql, params)
        return rows[0][0] if rows else None

    def order_count(self):
        return self.scalar("SELECT COUNT(*) FROM orders")

    def menu_row(self, name):
        rows = self.query(
            "SELECT id, name, price_cents, available FROM menu_items "
            "WHERE name = ?", (name,)
        )
        return rows[0] if rows else None

    # -- menu read / filtering -------------------------------------------

    def test_menu_lists_available_items(self):
        response = self.client.get("/menu")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("Café con Leche", body)
        self.assertIn("Media Noche Sandwich", body)

    def test_category_filtering(self):
        body = self.client.get(
            "/menu?category=Coffee").get_data(as_text=True)
        self.assertIn("Iced Cuban Coffee", body)
        self.assertNotIn("Cuban Sandwich", body)

    def test_all_categories_returns_everything(self):
        body = self.client.get("/menu?category=").get_data(as_text=True)
        self.assertIn("Café con Leche", body)
        self.assertIn("Guava Pastry", body)

    def test_filter_with_no_matches_shows_message(self):
        body = self.client.get(
            "/menu?category=Coffee&q=zzz").get_data(as_text=True)
        self.assertIn("No menu items match your filters", body)

    def test_item_detail_and_404(self):
        self.assertEqual(
            self.client.get("/menu/1").status_code, 200)
        self.assertEqual(
            self.client.get("/menu/9999").status_code, 404)

    # -- menu create ------------------------------------------------------

    def create_item(self, name="Test Pastry", category="Bakery",
                    price="4.25", available="1"):
        data = self.csrf()
        data.update({
            "name": name,
            "category": category,
            "description": "A test description",
            "price": price,
            "available": available,
        })
        return self.client.post("/admin/menu/new", data=data)

    def test_create_valid_menu_item(self):
        response = self.create_item()
        self.assertEqual(response.status_code, 302)
        row = self.menu_row("Test Pastry")
        self.assertIsNotNone(row)
        self.assertEqual(row[2], 425)  # price stored in cents

    def test_create_rejects_blank_name(self):
        self.assertEqual(self.create_item(name="   ").status_code, 302)
        self.assertIsNone(self.menu_row("   "))

    def test_create_rejects_blank_category(self):
        self.assertEqual(
            self.create_item(category="").status_code, 302)
        self.assertIsNone(self.menu_row("Test Pastry"))

    def test_create_rejects_invalid_prices(self):
        for price in ("abc", "-1", "1.234", "nan", "inf", "1e3", ""):
            response = self.create_item(price=price)
            self.assertEqual(response.status_code, 302, price)
        self.assertIsNone(self.menu_row("Test Pastry"))

    def test_create_preserves_values_after_failure(self):
        self.create_item(name="")
        page = self.client.get("/admin/menu/new")
        body = page.get_data(as_text=True)
        self.assertIn("Menu item name is required.", body)
        self.assertIn('value="4.25"', body)

    # -- menu update ------------------------------------------------------

    def test_edit_page_loads_existing_values(self):
        body = self.client.get("/admin/menu/1/edit").get_data(as_text=True)
        self.assertIn("Cuban Sandwich", body)
        self.assertIn("12.99", body)

    def test_edit_persists_changes(self):
        data = self.csrf()
        data.update({
            "name": "Updated Sandwich",
            "category": "Sandwiches",
            "description": "Updated description",
            "price": "13.50",
            "available": "1",
        })
        response = self.client.post("/admin/menu/1/edit", data=data)
        self.assertEqual(response.status_code, 302)
        row = self.query(
            "SELECT name, price_cents FROM menu_items WHERE id = 1")[0]
        self.assertEqual(row[0], "Updated Sandwich")
        self.assertEqual(row[1], 1350)

    def test_edit_missing_item_returns_404(self):
        self.assertEqual(
            self.client.get("/admin/menu/9999/edit").status_code, 404)

    # -- menu delete ------------------------------------------------------

    def delete_item(self, item_id):
        data = self.csrf()
        return self.client.post(
            f"/admin/menu/{item_id}/delete", data=data)

    def test_delete_unreferenced_item_after_confirmation(self):
        self.create_item(name="Disposable Item")
        item_id = self.menu_row("Disposable Item")[0]

        confirmation = self.client.get(f"/admin/menu/{item_id}/delete")
        self.assertEqual(confirmation.status_code, 200)
        self.assertIn("Disposable Item", confirmation.get_data(as_text=True))

        response = self.delete_item(item_id)
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(self.menu_row("Disposable Item"))

    def test_get_request_cannot_delete(self):
        self.create_item(name="Survivor Item")
        item_id = self.menu_row("Survivor Item")[0]
        self.client.get(f"/admin/menu/{item_id}/delete")
        self.assertIsNotNone(self.menu_row("Survivor Item"))

    def test_referenced_item_is_protected(self):
        response = self.delete_item(1)  # referenced by seeded order 1
        self.assertEqual(response.status_code, 302)
        self.assertIsNotNone(self.menu_row("Cuban Sandwich"))

    def test_delete_missing_item_returns_404(self):
        self.assertEqual(
            self.client.get("/admin/menu/9999/delete").status_code, 404)

    # -- availability toggle ----------------------------------------------

    def test_unavailable_item_cannot_be_ordered(self):
        before = self.order_count()
        item_id = self.menu_row("Chicken Empanada")[0]

        # Make the item sold out through the staff availability route.
        self.assertEqual(
            self.client.post(
                f"/admin/menu/{item_id}/availability",
                data=self.csrf()
            ).status_code, 302
        )
        self.assertEqual(self.menu_row("Chicken Empanada")[3], 0)

        order = self.csrf()
        order.update({
            "customer_name": "Blocked Buyer",
            "menu_item": str(item_id),
            "quantity": "1",
            "special_instructions": "",
        })
        self.assertEqual(
            self.client.post("/order/new", data=order).status_code, 302)
        self.assertEqual(self.order_count(), before)

    # -- order submission -------------------------------------------------

    def place_order(self, customer="Test Customer", item="2",
                    quantity="2", instructions="Extra hot"):
        data = self.csrf()
        data.update({
            "customer_name": customer,
            "menu_item": item,
            "quantity": quantity,
            "special_instructions": instructions,
        })
        return self.client.post("/order/new", data=data)

    def test_successful_order_creates_records(self):
        before = self.order_count()
        response = self.place_order()
        self.assertEqual(response.status_code, 302)
        self.assertIn("/order/confirmation/", response.headers["Location"])

        order_id = self.scalar(
            "SELECT id FROM orders WHERE customer_name = 'Test Customer'")
        self.assertIsNotNone(order_id)

        row = self.query(
            "SELECT menu_item_id, quantity, unit_price_cents "
            "FROM order_items WHERE order_id = ?", (order_id,))[0]
        self.assertEqual(row[0], 2)
        self.assertEqual(row[1], 2)
        self.assertEqual(row[2], 399)  # authoritative SQLite price

        status = self.scalar(
            "SELECT status FROM orders WHERE id = ?", (order_id,))
        self.assertEqual(status, "Received")
        self.assertEqual(self.order_count(), before + 1)

    def test_confirmation_page_shows_details_and_survives_refresh(self):
        self.place_order()
        order_id = self.scalar(
            "SELECT id FROM orders WHERE customer_name = 'Test Customer'")

        for _ in range(2):
            page = self.client.get(f"/order/confirmation/{order_id}")
            self.assertEqual(page.status_code, 200)
            body = page.get_data(as_text=True)
            self.assertIn("Test Customer", body)
            self.assertIn("Received", body)
            self.assertIn("$7.98", body)  # 2 x $3.99

        self.assertEqual(self.order_count(), 4)  # three seeds + one

    def test_invalid_orders_are_rejected(self):
        before = self.order_count()
        cases = [
            {"customer_name": "", "menu_item": "2", "quantity": "1"},
            {"customer_name": "X", "menu_item": "999", "quantity": "1"},
            {"customer_name": "X", "menu_item": "2", "quantity": "0"},
            {"customer_name": "X", "menu_item": "2", "quantity": "-2"},
            {"customer_name": "X", "menu_item": "2", "quantity": "2.5"},
            {"customer_name": "X", "menu_item": "2", "quantity": "abc"},
        ]
        for case in cases:
            data = self.csrf()
            data.update(case)
            response = self.client.post("/order/new", data=data)
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.order_count(), before)

    def test_order_totals_survive_later_price_edits(self):
        self.place_order()
        order_id = self.scalar(
            "SELECT id FROM orders WHERE customer_name = 'Test Customer'")
        total_before = self.scalar(
            "SELECT quantity * unit_price_cents FROM order_items "
            "WHERE order_id = ?", (order_id,))

        data = self.csrf()
        data.update({
            "name": "Café con Leche",
            "category": "Coffee",
            "description": "Repriced",
            "price": "9.99",
            "available": "1",
        })
        self.client.post("/admin/menu/2/edit", data=data)

        total_after = self.scalar(
            "SELECT quantity * unit_price_cents FROM order_items "
            "WHERE order_id = ?", (order_id,))
        self.assertEqual(total_before, total_after)

        body = self.client.get("/orders").get_data(as_text=True)
        self.assertIn("$7.98", body)

    def test_kitchen_and_history_show_new_orders(self):
        self.place_order()
        kitchen = self.client.get("/kitchen").get_data(as_text=True)
        self.assertIn("Test Customer", kitchen)
        self.assertIn("Start Preparing", kitchen)

        history = self.client.get("/orders").get_data(as_text=True)
        self.assertIn("Test Customer", history)

    # -- status workflow ---------------------------------------------------

    def order_status(self, order_id):
        return self.scalar(
            "SELECT status FROM orders WHERE id = ?", (order_id,))

    def status_post(self, order_id, status):
        data = self.csrf()
        data["status"] = status
        return self.client.post(
            f"/kitchen/order/{order_id}/status", data=data)

    def test_status_workflow_received_to_ready(self):
        self.assertEqual(self.order_status(2), "Preparing")  # seed
        self.assertEqual(self.status_post(2, "Ready").status_code, 302)
        self.assertEqual(self.order_status(2), "Ready")

        self.assertEqual(self.order_status(1), "Received")  # seed
        self.assertEqual(
            self.status_post(1, "Preparing").status_code, 302)
        self.assertEqual(self.order_status(1), "Preparing")
        self.assertEqual(self.status_post(1, "Ready").status_code, 302)
        self.assertEqual(self.order_status(1), "Ready")

    def test_invalid_transitions_rejected(self):
        # Skipping Received -> Ready is not allowed.
        self.assertEqual(self.status_post(1, "Ready").status_code, 302)
        self.assertEqual(self.order_status(1), "Received")

        # Bogus status values are rejected.
        self.assertEqual(
            self.status_post(1, "Completed").status_code, 302)
        self.assertEqual(self.order_status(1), "Received")

        # Ready is terminal.
        self.assertEqual(self.status_post(3, "Preparing").status_code, 302)
        self.assertEqual(self.order_status(3), "Ready")

    def test_kitchen_refresh_does_not_repeat_updates(self):
        self.status_post(1, "Preparing")
        self.client.get("/kitchen")
        self.client.get("/kitchen")
        self.assertEqual(self.order_status(1), "Preparing")

    def test_status_update_for_missing_order_returns_404(self):
        self.assertEqual(
            self.status_post(9999, "Preparing").status_code, 404)

    # -- CSRF --------------------------------------------------------------

    def test_csrf_rejected_for_state_changing_posts(self):
        response = self.client.post("/admin/menu/new", data={
            "name": "No Token", "category": "X",
            "description": "", "price": "1.00", "available": "1",
        })
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(self.menu_row("No Token"))

        response = self.client.post("/kitchen/order/1/status",
                                    data={"status": "Preparing"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.order_status(1), "Received")

    # -- misc pages --------------------------------------------------------

    def test_all_pages_render(self):
        for path in ("/", "/menu", "/menu/1", "/order/new",
                     "/order/confirmation/1", "/kitchen", "/orders",
                     "/admin/menu", "/admin/menu/new",
                     "/admin/menu/1/edit", "/admin/menu/1/delete"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200, path)

    def test_history_seeded_totals_are_correct(self):
        body = self.client.get("/orders").get_data(as_text=True)
        self.assertIn("$16.98", body)  # seeded order 1 total


class LegacyMigrationTestCase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "legacy.sqlite")
        conn = sqlite3.connect(self.db_path)
        conn.executescript("""
            CREATE TABLE menu_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                price_cents INTEGER NOT NULL,
                available INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_name TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Pending',
                notes TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL,
                menu_item_id INTEGER NOT NULL,
                quantity INTEGER NOT NULL DEFAULT 1
            );
            INSERT INTO menu_items (name, category, description,
                price_cents, available)
                VALUES ('Legacy Item', 'Coffee', '', 500, 1);
            INSERT INTO orders (customer_name, status, notes)
                VALUES ('Pending Person', 'Pending', NULL),
                       ('Completed Person', 'Completed', NULL);
            INSERT INTO order_items (order_id, menu_item_id, quantity)
                VALUES (1, 1, 2);
        """)
        conn.commit()
        conn.close()

        app_module.app.config.update(DATABASE=self.db_path, TESTING=True)
        self.client = app_module.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_migration_renames_statuses_and_backfills_prices(self):
        with app_module.app.app_context():
            db_module.ensure_schema()

        rows = {row[0]: row[1] for row in self.query(
            "SELECT id, status FROM orders")}
        self.assertEqual(rows[1], "Received")
        self.assertEqual(rows[2], "Ready")

        columns = {row[1] for row in self.query(
            "PRAGMA table_info(order_items)")}
        self.assertIn("unit_price_cents", columns)

        price = self.query(
            "SELECT unit_price_cents FROM order_items WHERE order_id = 1")
        self.assertEqual(price[0][0], 500)

        body = self.client.get("/orders").get_data(as_text=True)
        self.assertIn("$10.00", body)  # 2 x $5.00 backfilled total

    def query(self, sql, params=()):
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
