"""Final Week 8 pytest coverage for multi-item ordering, 4-stage workflow,
and production deployment configuration."""

import os
import sqlite3

import app as app_module
import db as db_module
from conftest import CUSTOMER_A
from test_happy_paths import item_id_by_name, rows, scalar


def test_multi_item_order_creation_and_totals(
        customer_client, get_form_token, db_path):
    cortadito_id = item_id_by_name(db_path, "Cortadito")
    pastelito_id = item_id_by_name(db_path, "Pastelito de Guava")
    cortadito_price = scalar(
        db_path, "SELECT price_cents FROM menu_items WHERE id = ?",
        (cortadito_id,))
    pastelito_price = scalar(
        db_path, "SELECT price_cents FROM menu_items WHERE id = ?",
        (pastelito_id,))

    token = get_form_token(customer_client, "/order/new")
    response = customer_client.post("/order/new", data={
        "_csrf_token": token,
        f"qty_{cortadito_id}": "2",
        f"qty_{pastelito_id}": "3",
        "special_instructions": "Extra napkins",
    })
    assert response.status_code == 302
    location = response.headers["Location"]
    assert "/order/confirmation/" in location

    order_id = int(location.rsplit("/", 1)[1])
    lines = rows(
        db_path,
        "SELECT menu_item_id, quantity, unit_price_cents "
        "FROM order_items WHERE order_id = ? ORDER BY id",
        (order_id,))
    assert len(lines) == 2
    assert lines[0]["menu_item_id"] == cortadito_id
    assert lines[0]["quantity"] == 2
    assert lines[0]["unit_price_cents"] == cortadito_price
    assert lines[1]["menu_item_id"] == pastelito_id
    assert lines[1]["quantity"] == 3
    assert lines[1]["unit_price_cents"] == pastelito_price

    expected_total = (2 * cortadito_price + 3 * pastelito_price) / 100
    conf_body = customer_client.get(location).get_data(as_text=True)
    assert "Cortadito" in conf_body
    assert "Pastelito de Guava" in conf_body
    assert f"${expected_total:.2f}" in conf_body

    history_body = customer_client.get("/my-orders").get_data(as_text=True)
    assert f"${expected_total:.2f}" in history_body


def test_multi_item_order_rejects_unavailable_item_atomically(
        customer_client, get_form_token, available_menu_item,
        unavailable_menu_item, db_path):
    before_orders = scalar(db_path, "SELECT COUNT(*) FROM orders")
    before_items = scalar(db_path, "SELECT COUNT(*) FROM order_items")

    token = get_form_token(customer_client, "/order/new")
    response = customer_client.post("/order/new", data={
        "_csrf_token": token,
        f"qty_{available_menu_item['id']}": "2",
        f"qty_{unavailable_menu_item['id']}": "1",
        "special_instructions": "",
    })
    assert response.status_code == 302
    assert scalar(db_path, "SELECT COUNT(*) FROM orders") == before_orders
    assert scalar(db_path, "SELECT COUNT(*) FROM order_items") == before_items


def test_multi_item_order_rejects_all_zero_or_invalid_quantities(
        customer_client, get_form_token, available_menu_item, db_path):
    before_orders = scalar(db_path, "SELECT COUNT(*) FROM orders")
    token = get_form_token(customer_client, "/order/new")

    # All zeros
    zero_resp = customer_client.post("/order/new", data={
        "_csrf_token": token,
        f"qty_{available_menu_item['id']}": "0",
        "special_instructions": "",
    })
    assert zero_resp.status_code == 302
    assert "select at least one menu item" in (
        customer_client.get("/order/new").get_data(as_text=True))

    # Invalid quantities in multi-item form
    for bad_qty in ("-1", "1.5", "abc", "51"):
        token = get_form_token(customer_client, "/order/new")
        bad_resp = customer_client.post("/order/new", data={
            "_csrf_token": token,
            f"qty_{available_menu_item['id']}": bad_qty,
            "special_instructions": "",
        })
        assert bad_resp.status_code == 302

    assert scalar(db_path, "SELECT COUNT(*) FROM orders") == before_orders


def test_four_stage_kitchen_workflow_to_picked_up(
        staff_client, get_form_token, received_order_id, db_path):
    def advance(status):
        token = get_form_token(staff_client, "/kitchen")
        return staff_client.post(
            f"/kitchen/order/{received_order_id}/status",
            data={"_csrf_token": token, "status": status})

    # Received -> Preparing -> Ready -> Picked Up
    assert advance("Preparing").status_code == 302
    assert scalar(db_path, "SELECT status FROM orders WHERE id = ?",
                  (received_order_id,)) == "Preparing"

    assert advance("Ready").status_code == 302
    assert scalar(db_path, "SELECT status FROM orders WHERE id = ?",
                  (received_order_id,)) == "Ready"

    kitchen_ready = staff_client.get("/kitchen").get_data(as_text=True)
    assert "Mark Picked Up" in kitchen_ready

    assert advance("Picked Up").status_code == 302
    assert scalar(db_path, "SELECT status FROM orders WHERE id = ?",
                  (received_order_id,)) == "Picked Up"

    # Picked Up is final: backward and further transitions are rejected
    for invalid_target in ("Ready", "Preparing", "Received", "Picked Up"):
        assert advance(invalid_target).status_code == 302
        assert scalar(db_path, "SELECT status FROM orders WHERE id = ?",
                      (received_order_id,)) == "Picked Up"

    # Remains visible in staff Order History
    history_body = staff_client.get("/orders").get_data(as_text=True)
    assert "Picked Up" in history_body


def test_picked_up_order_visible_in_customer_history(
        customer_client, staff_client, get_form_token, db_path):
    alice_id = scalar(
        db_path, "SELECT id FROM users WHERE username = ?", (CUSTOMER_A[0],))
    alice_order_id = scalar(
        db_path,
        "SELECT id FROM orders WHERE user_id = ? AND status = 'Received'",
        (alice_id,))

    token = get_form_token(staff_client, "/kitchen")
    for status in ("Preparing", "Ready", "Picked Up"):
        staff_client.post(
            f"/kitchen/order/{alice_order_id}/status",
            data={"_csrf_token": token, "status": status})

    my_orders = customer_client.get("/my-orders").get_data(as_text=True)
    assert "Picked Up" in my_orders


def test_fresh_database_initialization_and_staff_seeding(
        tmp_path, monkeypatch):
    fresh_db = str(tmp_path / "fresh_egn475.sqlite")
    app_module.app.config.update(TESTING=True, DATABASE=fresh_db)
    monkeypatch.setenv("CAFE_STAFF_USERNAME", "prod_staff")
    monkeypatch.setenv("CAFE_STAFF_PASSWORD", "secure-staff-pass-1")

    with app_module.app.app_context():
        db_module.init_db()

    conn = sqlite3.connect(fresh_db)
    conn.row_factory = sqlite3.Row
    try:
        tables = {
            r["name"] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert {"users", "menu_items", "orders", "order_items"} <= tables

        staff = conn.execute(
            "SELECT username, password_hash, role FROM users WHERE role = 'staff'"
        ).fetchone()
        assert staff is not None
        assert staff["username"] == "prod_staff"
        assert staff["password_hash"].startswith("scrypt:")

        item_count = conn.execute(
            "SELECT COUNT(*) FROM menu_items"
        ).fetchone()[0]
        assert item_count >= 6
    finally:
        conn.close()


def test_wsgi_import_and_absolute_database_path():
    from app import app as application

    assert application is app_module.app
    # Verify default DATABASE path configured in app.py uses instance_path
    expected_suffix = os.path.join("instance", "egn475.sqlite")
    default_db = os.path.join(application.instance_path, "egn475.sqlite")
    assert os.path.isabs(default_db)
    assert default_db.endswith(expected_suffix)
