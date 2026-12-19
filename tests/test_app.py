
"""Focused tests for Café Calle Ocho Weeks 5 and 6 functionality."""

import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import app as app_module   # noqa: E402
import db as db_module     # noqa: E402

STAFF_USERNAME = "cafestaff"
STAFF_PASSWORD = "staff-secure-pass"


class BaseTestCase(unittest.TestCase):

    def setUp(self):
        os.environ["CAFE_STAFF_USERNAME"] = STAFF_USERNAME
        os.environ["CAFE_STAFF_PASSWORD"] = STAFF_PASSWORD

        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "cafe_test.sqlite")
        app_module.app.config.update(
            DATABASE=self.db_path,
            TESTING=True,
        )
        with app_module.app.app_context():
            db_module.init_db()

        self.client = app_module.app.test_client()      # staff session
        self.guest = app_module.app.test_client()        # anonymous
        self.alice = app_module.app.test_client()        # customer A
        self.bob = app_module.app.test_client()           # customer B

        self.login(self.client, STAFF_USERNAME, STAFF_PASSWORD)
        self.register(self.alice, "alice", "alice-password-1")
        self.login(self.alice, "alice", "alice-password-1")
        self.register(self.bob, "bob", "bob-password-123")
        self.login(self.bob, "bob", "bob-password-123")

    def tearDown(self):
        os.environ.pop("CAFE_STAFF_USERNAME", None)
        os.environ.pop("CAFE_STAFF_PASSWORD", None)
        self.tmp.cleanup()

    # -- helpers ----------------------------------------------------------

    def csrf_for(self, client, token="test-csrf-token"):
        with client.session_transaction() as s:
            s["_csrf_token"] = token
        return {"_csrf_token": token}

    def csrf(self):
        return self.csrf_for(self.client)

    def register(self, client, username, password,
                 confirm=None, token="reg-token", extra=None):
        data = {"_csrf_token": token}
        data.update({
            "username": username,
            "password": password,
            "confirm_password": confirm or password,
        })
        data.update(extra or {})
        with client.session_transaction() as s:
            s["_csrf_token"] = token
        return client.post("/register", data=data)

    def login(self, client, username, password, token="login-token"):
        data = {
            "_csrf_token": token,
            "username": username,
            "password": password,
        }
        with client.session_transaction() as s:
            s["_csrf_token"] = token
        return client.post("/login", data=data)

    def logout(self, client):
        return client.post("/logout", data=self.csrf_for(client))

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

    def place_order(self, client=None, item_name="Café con Leche",
                    quantity="2", instructions="Extra hot"):
        client = client or self.alice
        item_id = self.menu_row(item_name)[0]
        data = self.csrf_for(client, "order-token")
        data.update({
            "menu_item": str(item_id),
            "quantity": quantity,
            "special_instructions": instructions,
        })
        return client.post("/order/new", data=data)

    def order_id_for(self, customer_name):
        return self.scalar(
            "SELECT id FROM orders WHERE customer_name = ?",
            (customer_name,)
        )

    # -- registration ------------------------------------------------------

    def test_staff_seed_account_exists_with_scrypt_hash(self):
        row = self.query(
            "SELECT username, password_hash, role FROM users "
            "WHERE role = 'staff'"
        )[0]
        self.assertEqual(row[0], STAFF_USERNAME)
        self.assertTrue(row[1].startswith("scrypt:"))
        self.assertNotIn(STAFF_PASSWORD, row[1])

    def test_valid_customer_registration(self):
        response = self.register(
            self.guest, "newcustomer", "long-enough-pass")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

        row = self.query(
            "SELECT password_hash, role FROM users "
            "WHERE username = 'newcustomer'"
        )[0]
        self.assertEqual(row[1], "customer")
        self.assertTrue(row[0].startswith("scrypt:"))

        body = self.guest.get("/login").get_data(as_text=True)
        self.assertIn("Account created successfully.", body)

    def test_registration_rejects_blank_username(self):
        self.assertEqual(
            self.register(self.guest, "   ", "long-enough-pass").status_code,
            302
        )
        self.assertIsNone(self.scalar(
            "SELECT id FROM users WHERE username = '   '"))

    def test_registration_rejects_short_password(self):
        self.assertEqual(
            self.register(self.guest, "shortpw", "short").status_code,
            302
        )
        self.assertIsNone(self.scalar(
            "SELECT id FROM users WHERE username = 'shortpw'"))

    def test_registration_rejects_password_mismatch(self):
        self.assertEqual(self.register(
            self.guest, "mismatch", "long-enough-pass",
            confirm="different-pass").status_code, 302)
        self.assertIsNone(self.scalar(
            "SELECT id FROM users WHERE username = 'mismatch'"))

    def test_duplicate_username_is_handled(self):
        first = self.register(self.guest, "taken", "long-enough-pass")
        second = self.register(self.guest, "taken", "another-pass-123")
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)

        self.assertEqual(self.scalar(
            "SELECT COUNT(*) FROM users WHERE username = 'taken'"), 1)

        body = self.guest.get("/register").get_data(as_text=True)
        self.assertIn("That username is taken.", body)

    def test_registration_cannot_create_staff_accounts(self):
        self.register(
            self.guest, "intruder", "long-enough-pass",
            extra={"role": "staff"})
        role = self.scalar(
            "SELECT role FROM users WHERE username = 'intruder'")
        self.assertEqual(role, "customer")

    # -- login / logout ----------------------------------------------------

    def test_correct_login_redirects_by_role(self):
        response = self.login(
            self.guest, "alice", "alice-password-1")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/menu", response.headers["Location"])

        with self.guest.session_transaction() as s:
            self.assertEqual(s.get("user_id"), self.scalar(
                "SELECT id FROM users WHERE username = 'alice'"))

        staff = self.login(
            self.guest, STAFF_USERNAME, STAFF_PASSWORD, token="t2")
        self.assertIn("/kitchen", staff.headers["Location"])

    def test_incorrect_username_and_password_share_one_message(self):
        unknown = self.login(self.guest, "ghost", "whatever-pass")
        wrong = self.login(self.guest, "alice", "not-alice-pass")

        for response in (unknown, wrong):
            self.assertEqual(response.status_code, 302)

        # Both failure causes surface the same message text.
        body = self.guest.get("/login").get_data(as_text=True)
        self.assertIn("Incorrect username or password.", body)
        self.assertNotIn("Incorrect password", body)

        # Failed logins must not authenticate the session.
        protected = self.guest.get("/my-orders")
        self.assertEqual(protected.status_code, 302)

    def test_logout_clears_session(self):
        self.assertEqual(self.logout(self.alice).status_code, 302)

        with self.alice.session_transaction() as s:
            self.assertIsNone(s.get("user_id"))

        self.assertEqual(
            self.alice.get("/my-orders").status_code, 302)

    # -- access matrix -----------------------------------------------------

    def test_guest_access(self):
        self.assertEqual(self.guest.get("/").status_code, 200)
        self.assertEqual(self.guest.get("/menu").status_code, 200)
        self.assertEqual(self.guest.get("/menu/1").status_code, 200)
        self.assertEqual(
            self.guest.get("/register").status_code, 200)
        self.assertEqual(self.guest.get("/login").status_code, 200)

        for path in ("/my-orders", "/order/new", "/kitchen",
                     "/admin/menu"):
            response = self.guest.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertIn("/login", response.headers["Location"])

        missing = self.guest.get("/does-not-exist")
        self.assertEqual(missing.status_code, 404)
        self.assertIn("404 - Page Not Found",
                      missing.get_data(as_text=True))

    def test_customer_access(self):
        self.assertEqual(self.alice.get("/").status_code, 200)
        self.assertEqual(self.alice.get("/my-orders").status_code, 200)
        self.assertEqual(self.alice.get("/order/new").status_code, 200)

        for path in ("/kitchen", "/admin/menu", "/admin/menu/new",
                     "/admin/menu/1/edit", "/admin/menu/1/delete",
                     "/orders"):
            response = self.alice.get(path)
            self.assertEqual(response.status_code, 403, path)
            self.assertIn("403 - Access Denied",
                          response.get_data(as_text=True))

        self.assertEqual(
            self.alice.get("/does-not-exist").status_code, 404)

    def test_staff_access(self):
        self.assertEqual(self.client.get("/kitchen").status_code, 200)
        self.assertEqual(
            self.client.get("/admin/menu").status_code, 200)
        self.assertEqual(
            self.client.get("/orders").status_code, 200)
        self.assertEqual(
            self.client.get("/my-orders").status_code, 200)
        self.assertEqual(
            self.client.get("/does-not-exist").status_code, 404)

    def test_custom_403_returns_forbidden_status(self):
        response = self.alice.get("/kitchen")
        self.assertEqual(response.status_code, 403)
        self.assertIn("do not have permission",
                      response.get_data(as_text=True))

    def test_customer_cannot_post_to_staff_actions(self):
        item_id = self.menu_row("Guava Pastry")[0]

        create = self.alice.post("/admin/menu/new", data={
            "_csrf_token": "x", "name": "Hacked Item",
            "category": "X", "description": "", "price": "1.00",
            "available": "1",
        })
        self.assertEqual(create.status_code, 403)
        self.assertIsNone(self.menu_row("Hacked Item"))

        status = self.alice.post(
            "/kitchen/order/1/status",
            data={"_csrf_token": "x", "status": "Preparing"})
        self.assertEqual(status.status_code, 403)
        self.assertEqual(self.scalar(
            "SELECT status FROM orders WHERE id = 1"), "Received")

        remove = self.alice.post(
            f"/admin/menu/{item_id}/delete",
            data={"_csrf_token": "x"})
        self.assertEqual(remove.status_code, 403)
        self.assertIsNotNone(self.menu_row("Guava Pastry"))

    def test_csrf_rejected_for_state_changing_posts(self):
        response = self.client.post("/admin/menu/new", data={
            "name": "No Token", "category": "X",
            "description": "", "price": "1.00", "available": "1",
        })
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(self.menu_row("No Token"))

        response = self.client.post(
            "/kitchen/order/1/status", data={"status": "Preparing"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.scalar(
            "SELECT status FROM orders WHERE id = 1"), "Received")

    # -- order ownership ---------------------------------------------------

    def test_order_saves_authenticated_user_id(self):
        before = self.order_count()
        response = self.place_order(
            client=self.alice, item_name="Cortadito", quantity="2")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/order/confirmation/",
                      response.headers["Location"])

        alice_id = self.scalar(
            "SELECT id FROM users WHERE username = 'alice'")
        row = self.query(
            "SELECT user_id, customer_name, status FROM orders "
            "WHERE id = ?", (self.order_id_for("alice"),))[0]
        self.assertEqual(row[0], alice_id)
        self.assertEqual(row[1], "alice")
        self.assertEqual(row[2], "Received")
        self.assertEqual(self.order_count(), before + 1)

        lines = self.query(
            "SELECT menu_item_id, quantity, unit_price_cents "
            "FROM order_items WHERE order_id = ?",
            (self.order_id_for("alice"),))
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0][1], 2)
        self.assertEqual(lines[0][2], 275)  # authoritative price

    def test_my_orders_isolated_per_customer(self):
        self.place_order(client=self.alice, item_name="Cortadito")
        self.place_order(client=self.bob, item_name="Guava Pastry")

        alice_page = self.alice.get("/my-orders").get_data(as_text=True)
        self.assertIn("Cortadito", alice_page)
        self.assertNotIn("Guava Pastry", alice_page)

        bob_page = self.bob.get("/my-orders").get_data(as_text=True)
        self.assertIn("Guava Pastry", bob_page)
        self.assertNotIn("Cortadito", bob_page)

        # Historical unowned seed orders stay hidden from customers.
        self.assertNotIn("Maria Lopez", alice_page)

    def test_customer_cannot_open_another_customers_order(self):
        self.place_order(client=self.alice, item_name="Cortadito")
        self.place_order(client=self.bob, item_name="Guava Pastry")

        bob_order = self.order_id_for("bob")
        alice_order = self.order_id_for("alice")

        self.assertEqual(
            self.alice.get(f"/order/confirmation/{bob_order}").status_code,
            403
        )
        self.assertEqual(
            self.bob.get(
                f"/order/confirmation/{alice_order}").status_code, 403)

        # Owners and staff can still open their own records.
        self.assertEqual(
            self.alice.get(
                f"/order/confirmation/{alice_order}").status_code, 200)
        self.assertEqual(
            self.client.get(
                f"/order/confirmation/{bob_order}").status_code, 200)

    def test_customer_cannot_place_order_for_another_account(self):
        bob_id = self.scalar(
            "SELECT id FROM users WHERE username = 'bob'")
        data = self.csrf_for(self.alice, "spoof-token")
        data.update({
            "user_id": str(bob_id),
            "menu_item": str(self.menu_row("Cortadito")[0]),
            "quantity": "1",
            "special_instructions": "",
        })
        self.alice.post("/order/new", data=data)

        row = self.query(
            "SELECT user_id, customer_name FROM orders WHERE id = ?",
            (self.order_id_for("alice"),))[0]
        alice_id = self.scalar(
            "SELECT id FROM users WHERE username = 'alice'")
        self.assertEqual(row[0], alice_id)
        self.assertEqual(row[1], "alice")

    # -- Week 5 regression coverage ---------------------------------------

    def test_menu_lists_available_items(self):
        body = self.guest.get("/menu").get_data(as_text=True)
        self.assertIn("Café con Leche", body)
        self.assertIn("Media Noche Sandwich", body)
        self.assertIn("Cortadito", body)           # usability task item
        self.assertIn("Pastelito de Guava", body)  # usability task item

    def test_category_filtering(self):
        body = self.guest.get(
            "/menu?category=Coffee").get_data(as_text=True)
        self.assertIn("Iced Cuban Coffee", body)
        self.assertNotIn("Cuban Sandwich", body)

    def test_filter_with_no_matches_shows_message(self):
        body = self.guest.get(
            "/menu?category=Coffee&q=zzz").get_data(as_text=True)
        self.assertIn("No menu items match your filters", body)

    def test_item_detail_and_404(self):
        self.assertEqual(self.guest.get("/menu/1").status_code, 200)
        self.assertEqual(
            self.guest.get("/menu/9999").status_code, 404)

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
        self.assertEqual(self.create_item().status_code, 302)
        row = self.menu_row("Test Pastry")
        self.assertIsNotNone(row)
        self.assertEqual(row[2], 425)

    def test_create_rejects_blank_name_and_category(self):
        self.assertEqual(
            self.create_item(name="   ").status_code, 302)
        self.assertEqual(
            self.create_item(category="").status_code, 302)
        self.assertIsNone(self.menu_row("Test Pastry"))

    def test_create_rejects_invalid_prices(self):
        for price in ("abc", "-1", "1.234", "nan", "inf", "1e3", ""):
            self.assertEqual(
                self.create_item(price=price).status_code, 302, price)
        self.assertIsNone(self.menu_row("Test Pastry"))

    def test_edit_persists_changes(self):
        pastelito_id = self.menu_row("Pastelito de Guava")[0]
        data = self.csrf()
        data.update({
            "name": "Pastelito de Guava",
            "category": "Bakery",
            "description": "Sweet flaky pastelito filled with guava.",
            "price": "1.75",  # usability task 4 target price
            "available": "1",
        })
        response = self.client.post(
            f"/admin/menu/{pastelito_id}/edit", data=data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.scalar("SELECT price_cents FROM menu_items "
                        "WHERE id = ?", (pastelito_id,)), 175)

        body = self.guest.get(
            f"/menu/{pastelito_id}").get_data(as_text=True)
        self.assertIn("$1.75", body)

    def test_delete_unreferenced_item_after_confirmation(self):
        self.create_item(name="Disposable Item")
        item_id = self.menu_row("Disposable Item")[0]

        confirmation = self.client.get(f"/admin/menu/{item_id}/delete")
        self.assertEqual(confirmation.status_code, 200)
        self.assertIn("Disposable Item",
                      confirmation.get_data(as_text=True))

        self.assertEqual(self.client.post(
            f"/admin/menu/{item_id}/delete",
            data=self.csrf()).status_code, 302)
        self.assertIsNone(self.menu_row("Disposable Item"))

    def test_referenced_item_is_protected_from_deletion(self):
        self.assertEqual(self.client.post(
            "/admin/menu/1/delete",
            data=self.csrf()).status_code, 302)
        self.assertIsNotNone(self.menu_row("Cuban Sandwich"))

    def test_invalid_orders_are_rejected(self):
        before = self.order_count()
        item_id = self.menu_row("Café con Leche")[0]
        cases = [
            {"menu_item": str(item_id), "quantity": "0"},
            {"menu_item": str(item_id), "quantity": "-2"},
            {"menu_item": str(item_id), "quantity": "2.5"},
            {"menu_item": str(item_id), "quantity": "abc"},
            {"menu_item": "999", "quantity": "1"},
        ]
        for case in cases:
            data = self.csrf_for(self.alice, "bad-order-token")
            data.update(case)
            self.assertEqual(
                self.alice.post("/order/new", data=data).status_code, 302)
        self.assertEqual(self.order_count(), before)

    def test_order_totals_survive_later_price_edits(self):
        self.place_order(client=self.alice, item_name="Café con Leche",
                        quantity="2")
        order_id = self.order_id_for("alice")
        total_before = self.scalar(
            "SELECT quantity * unit_price_cents FROM order_items "
            "WHERE order_id = ?", (order_id,))

        item_id = self.menu_row("Café con Leche")[0]
        data = self.csrf()
        data.update({
            "name": "Café con Leche", "category": "Coffee",
            "description": "Repriced", "price": "9.99",
            "available": "1",
        })
        self.client.post(f"/admin/menu/{item_id}/edit", data=data)

        total_after = self.scalar(
            "SELECT quantity * unit_price_cents FROM order_items "
            "WHERE order_id = ?", (order_id,))
        self.assertEqual(total_before, total_after)

        body = self.alice.get("/my-orders").get_data(as_text=True)
        self.assertIn("$7.98", body)

    def test_kitchen_and_history_show_new_orders(self):
        self.place_order(client=self.alice, item_name="Cortadito")
        kitchen = self.client.get("/kitchen").get_data(as_text=True)
        self.assertIn("alice", kitchen)
        self.assertIn("Start Preparing", kitchen)

        history = self.client.get("/orders").get_data(as_text=True)
        self.assertIn("alice", history)
        self.assertIn("Maria Lopez", history)

    def test_status_workflow_received_to_ready(self):
        self.assertEqual(self.scalar(
            "SELECT status FROM orders WHERE id = 2"), "Preparing")

        def set_status(order_id, status):
            token = self.csrf_for(
                self.client, f"status-token-{order_id}-{status}")
            return self.client.post(
                f"/kitchen/order/{order_id}/status",
                data={"_csrf_token": token["_csrf_token"],
                      "status": status})

        self.assertEqual(
            set_status(2, "Ready").status_code, 302)
        self.assertEqual(self.scalar(
            "SELECT status FROM orders WHERE id = 2"), "Ready")

        self.assertEqual(
            set_status(1, "Ready").status_code, 302)  # skip
        self.assertEqual(self.scalar(
            "SELECT status FROM orders WHERE id = 1"), "Received")

        self.assertEqual(
            set_status(1, "Preparing").status_code, 302)
        self.assertEqual(
            set_status(1, "Ready").status_code, 302)
        self.assertEqual(self.scalar(
            "SELECT status FROM orders WHERE id = 1"), "Ready")

        self.assertEqual(
            set_status(3, "Preparing").status_code, 302)
        self.assertEqual(self.scalar(
            "SELECT status FROM orders WHERE id = 3"), "Ready")

    def test_kitchen_refresh_does_not_repeat_updates(self):
        token = self.csrf_for(self.client, "fresh-token")
        self.client.post("/kitchen/order/1/status", data={
            "_csrf_token": token["_csrf_token"],
            "status": "Preparing"})
        self.client.get("/kitchen")
        self.client.get("/kitchen")
        self.assertEqual(self.scalar(
            "SELECT status FROM orders WHERE id = 1"), "Preparing")

    def test_all_role_pages_render(self):
        for path in ("/", "/menu", "/menu/1", "/register", "/login",
                     "/does-not-exist"):
            with self.subTest(path=path):
                self.assertEqual(
                    self.guest.get(path).status_code,
                    404 if path.endswith("/does-not-exist") else 200)

        for path in ("/order/new", "/my-orders"):
            with self.subTest(path=path):
                self.assertEqual(
                    self.alice.get(path).status_code, 200)

        self.place_order(client=self.alice, item_name="Cortadito")
        own_confirmation = (
            f"/order/confirmation/{self.order_id_for('alice')}")
        # Seeded, unowned historical orders stay staff-only.
        self.assertEqual(
            self.alice.get("/order/confirmation/1").status_code, 403)
        self.assertEqual(
            self.alice.get(own_confirmation).status_code, 200)

        for path in ("/kitchen", "/orders", "/admin/menu",
                     "/admin/menu/new", "/admin/menu/1/edit",
                     "/admin/menu/1/delete", "/my-orders",
                     "/order/confirmation/1"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)

    def test_navigation_varies_by_role(self):
        guest = self.guest.get("/").get_data(as_text=True)
        self.assertIn("Login", guest)
        self.assertIn("Register", guest)
        self.assertNotIn("Kitchen Dashboard", guest)
        self.assertNotIn("My Orders", guest)

        customer = self.alice.get("/").get_data(as_text=True)
        self.assertIn("Place Order", customer)
        self.assertIn("My Orders", customer)
        self.assertIn("alice", customer)
        self.assertNotIn("Kitchen Dashboard", customer)
        self.assertNotIn("Menu Admin", customer)

        staff = self.client.get("/").get_data(as_text=True)
        self.assertIn("Kitchen Dashboard", staff)
        self.assertIn("Menu Admin", staff)
        self.assertIn("All Orders", staff)
        self.assertIn(STAFF_USERNAME, staff)
        self.assertNotIn("My Orders", staff)  # nav hides customer links

    def test_history_seeded_totals_are_correct(self):
        body = self.client.get("/orders").get_data(as_text=True)
        self.assertIn("$16.98", body)


class LegacyMigrationTestCase(unittest.TestCase):

    def setUp(self):
        os.environ["CAFE_STAFF_USERNAME"] = STAFF_USERNAME
        os.environ["CAFE_STAFF_PASSWORD"] = STAFF_PASSWORD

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
        os.environ.pop("CAFE_STAFF_USERNAME", None)
        os.environ.pop("CAFE_STAFF_PASSWORD", None)
        self.tmp.cleanup()

    def query(self, sql, params=()):
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def test_migration_preserves_data_and_adds_auth_columns(self):
        with app_module.app.app_context():
            db_module.ensure_schema()

        statuses = {row[0]: row[1] for row in self.query(
            "SELECT id, status FROM orders")}
        self.assertEqual(statuses[1], "Received")
        self.assertEqual(statuses[2], "Ready")

        order_columns = {row[1] for row in self.query(
            "PRAGMA table_info(orders)")}
        self.assertIn("user_id", order_columns)

        users_ddl = self.query(
            "SELECT sql FROM sqlite_master "
            "WHERE type = 'table' AND name = 'users'")[0][0].lower()
        self.assertIn("role in", users_ddl)
        self.assertIn("'customer'", users_ddl)

        price = self.query(
            "SELECT unit_price_cents FROM order_items "
            "WHERE order_id = 1")
        self.assertEqual(price[0][0], 500)

        # Historical menu data is preserved and usability items added.
        menu_names = {row[0] for row in self.query(
            "SELECT name FROM menu_items")}
        self.assertIn("Legacy Item", menu_names)
        self.assertIn("Cortadito", menu_names)
        self.assertIn("Pastelito de Guava", menu_names)

        # Existing orders were not deleted.
        self.assertEqual(len(self.query("SELECT id FROM orders")), 2)

        # Staff seeding from the environment works on migrated data.
        staff = self.query(
            "SELECT password_hash, role FROM users "
            "WHERE role = 'staff'")
        self.assertEqual(len(staff), 1)
        self.assertTrue(staff[0][0].startswith("scrypt:"))

        # Migrated database serves the staff workflow end to end.
        with self.client.session_transaction() as s:
            s["_csrf_token"] = "migrated-login"
        login = self.client.post("/login", data={
            "_csrf_token": "migrated-login",
            "username": STAFF_USERNAME,
            "password": STAFF_PASSWORD,
        })
        self.assertEqual(login.status_code, 302)

        orders_page = self.client.get("/orders")
        self.assertEqual(orders_page.status_code, 200)
        self.assertIn("$10.00", orders_page.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
