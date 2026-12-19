"""Happy-path pytest coverage for Café Calle Ocho."""

import re
import sqlite3

from conftest import CUSTOMER_A


def connect(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def scalar(db_path, sql, params=()):
    conn = connect(db_path)
    try:
        return conn.execute(sql, params).fetchone()[0]
    finally:
        conn.close()


def rows(db_path, sql, params=()):
    conn = connect(db_path)
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def place_order(client, token_for, item_id, quantity="2",
                instructions=""):
    token = token_for(client, "/order/new")
    return client.post("/order/new", data={
        "_csrf_token": token,
        "menu_item": str(item_id),
        "quantity": quantity,
        "special_instructions": instructions,
    })


def item_id_by_name(db_path, name):
    return scalar(db_path, "SELECT id FROM menu_items WHERE name = ?",
                  (name,))


def test_home_page_loads(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Café Calle Ocho" in response.get_data(as_text=True)


def test_menu_page_lists_sqlite_items(client, db_path):
    body = client.get("/menu").get_data(as_text=True)

    assert "Café con Leche" in body
    assert "Cortadito" in body
    assert "Pastelito de Guava" in body

    # Only available rows from SQLite are offered to customers.
    assert "Sold Out Sammie" not in body

    available_names = {
        r["name"] for r in rows(
            db_path,
            "SELECT name FROM menu_items WHERE available = 1")
    }
    assert {"Café con Leche", "Cortadito"} <= available_names


def test_customer_login_authenticates_session(customer_client, db_path):
    alice_id = scalar(db_path, "SELECT id FROM users WHERE username = ?",
                      (CUSTOMER_A[0],))

    with customer_client.session_transaction() as session:
        assert session.get("user_id") == alice_id

    page = customer_client.get("/order/new")
    assert page.status_code == 200
    assert CUSTOMER_A[0] in page.get_data(as_text=True)


def test_order_creation_persists_with_owner_and_pricing(
        customer_client, get_form_token, available_menu_item, db_path):
    response = place_order(customer_client, get_form_token,
                           available_menu_item["id"], quantity="2")
    assert response.status_code == 302

    alice_id = scalar(db_path, "SELECT id FROM users WHERE username = ?",
                      (CUSTOMER_A[0],))
    order = rows(db_path, "SELECT * FROM orders ORDER BY id DESC")[0]
    assert order["user_id"] == alice_id
    assert order["customer_name"] == CUSTOMER_A[0]
    assert order["status"] == "Received"

    line = rows(
        db_path,
        "SELECT menu_item_id, quantity, unit_price_cents "
        "FROM order_items WHERE order_id = ?", (order["id"],))[0]
    assert line["menu_item_id"] == available_menu_item["id"]
    assert line["quantity"] == 2
    assert line["unit_price_cents"] == available_menu_item["price_cents"]


def test_order_redirect_target_refresh_does_not_duplicate(
        customer_client, get_form_token, available_menu_item, db_path):
    before = scalar(db_path, "SELECT COUNT(*) FROM orders")

    response = place_order(customer_client, get_form_token,
                           available_menu_item["id"], quantity="1")
    assert response.status_code == 302
    location = response.headers["Location"]
    assert re.search(r"/order/confirmation/\d+$", location)

    order_id = int(location.rsplit("/", 1)[1])
    for _ in range(2):
        page = customer_client.get(f"/order/confirmation/{order_id}")
        assert page.status_code == 200

    after = scalar(db_path, "SELECT COUNT(*) FROM orders")
    assert after == before + 1


def test_my_orders_shows_only_own_orders(
        customer_client, second_customer_client, get_form_token, db_path):
    alice_item = item_id_by_name(db_path, "Café con Leche")
    bob_item = item_id_by_name(db_path, "Guava Pastry")

    place_order(customer_client, get_form_token, alice_item, quantity="1")
    place_order(second_customer_client, get_form_token, bob_item,
                quantity="1")

    alice_page = customer_client.get("/my-orders").get_data(as_text=True)
    assert "Café con Leche" in alice_page
    assert "Guava Pastry" not in alice_page

    bob_page = (
        second_customer_client.get("/my-orders").get_data(as_text=True))
    assert "Guava Pastry" in bob_page
    assert "Café con Leche" not in bob_page


def test_staff_can_open_kitchen_dashboard(
        staff_client, preparing_order_id, received_order_id):
    response = staff_client.get("/kitchen")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Kitchen Order Dashboard" in body
    assert "Mark Ready" in body        # Preparing fixture order
    assert "Start Preparing" in body  # Received fixture order


def test_staff_menu_admin_create_and_edit(
        staff_client, get_form_token, db_path):
    token = get_form_token(staff_client, "/admin/menu/new")
    created = staff_client.post("/admin/menu/new", data={
        "_csrf_token": token,
        "name": "Tostada Cubana",
        "category": "Breakfast",
        "description": "Buttered Cuban toast.",
        "price": "6.75",
        "available": "1",
    })
    assert created.status_code == 302

    item_id = item_id_by_name(db_path, "Tostada Cubana")
    assert scalar(db_path, "SELECT price_cents FROM menu_items "
                  "WHERE id = ?", (item_id,)) == 675

    edit_page = staff_client.get(f"/admin/menu/{item_id}/edit")
    assert edit_page.status_code == 200
    assert "6.75" in edit_page.get_data(as_text=True)

    token = get_form_token(staff_client, f"/admin/menu/{item_id}/edit")
    updated = staff_client.post(f"/admin/menu/{item_id}/edit", data={
        "_csrf_token": token,
        "name": "Tostada Cubana",
        "category": "Breakfast",
        "description": "Buttered Cuban toast, updated.",
        "price": "7.25",
        "available": "1",
    })
    assert updated.status_code == 302
    row = rows(db_path, "SELECT name, price_cents FROM menu_items "
              "WHERE id = ?", (item_id,))[0]
    assert row["name"] == "Tostada Cubana"
    assert row["price_cents"] == 725


def test_status_workflow_persists_in_sqlite(
        staff_client, get_form_token, received_order_id, db_path):
    token = get_form_token(staff_client, "/kitchen")

    first = staff_client.post(
        f"/kitchen/order/{received_order_id}/status",
        data={"_csrf_token": token, "status": "Preparing"})
    assert first.status_code == 302
    assert scalar(db_path, "SELECT status FROM orders WHERE id = ?",
                  (received_order_id,)) == "Preparing"

    second = staff_client.post(
        f"/kitchen/order/{received_order_id}/status",
        data={"_csrf_token": token, "status": "Ready"})
    assert second.status_code == 302
    assert scalar(db_path, "SELECT status FROM orders WHERE id = ?",
                  (received_order_id,)) == "Ready"
