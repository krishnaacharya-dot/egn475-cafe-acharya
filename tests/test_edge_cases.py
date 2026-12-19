"""Edge-case pytest coverage, kept separate from happy-path tests."""

import re
import sqlite3

from conftest import CUSTOMER_A, CUSTOMER_B, STAFF
from test_happy_paths import (
    connect,
    item_id_by_name,
    place_order,
    rows,
    scalar,
)


def register(client, username, password, confirm=None):
    body = client.get("/register").get_data(as_text=True)
    token = re.search(
        r'name="_csrf_token"\s+value="([^"]+)"', body).group(1)
    return client.post("/register", data={
        "_csrf_token": token,
        "username": username,
        "password": password,
        "confirm_password": confirm or password,
    })


def attempt_login(client, username, password):
    body = client.get("/login").get_data(as_text=True)
    token = re.search(
        r'name="_csrf_token"\s+value="([^"]+)"', body).group(1)
    return client.post("/login", data={
        "_csrf_token": token,
        "username": username,
        "password": password,
    })


# EDGE CASE (mine): orders take the customer identity from the session, so a
# blank/whitespace name must be impossible at both ends: registration rejects
# whitespace-only usernames, and a client-submitted blank name never overrides
# the authenticated account on the stored order.
def test_blank_customer_identity_cannot_create_unowned_orders(
        customer_client, get_form_token, available_menu_item, db_path):
    rejected = register(customer_client, "   ", "long-enough-pass")
    assert rejected.status_code == 302
    assert scalar(db_path, "SELECT COUNT(*) FROM users "
                  "WHERE username = '   '") == 0

    token = get_form_token(customer_client, "/order/new")
    response = customer_client.post("/order/new", data={
        "_csrf_token": token,
        "customer_name": "   ",
        "menu_item": str(available_menu_item["id"]),
        "quantity": "1",
        "special_instructions": "",
    })
    assert response.status_code == 302

    order = rows(db_path, "SELECT * FROM orders ORDER BY id DESC")[0]
    assert order["customer_name"] == CUSTOMER_A[0]
    assert order["user_id"] == scalar(
        db_path, "SELECT id FROM users WHERE username = ?",
        (CUSTOMER_A[0],))


# EDGE CASE (mine): zero quantity must never create an order or charge the
# customer; validation must explain the problem and keep SQLite unchanged.
def test_quantity_zero_is_rejected(
        customer_client, get_form_token, available_menu_item, db_path):
    before = scalar(db_path, "SELECT COUNT(*) FROM orders")

    response = place_order(customer_client, get_form_token,
                           available_menu_item["id"], quantity="0")
    assert response.status_code == 302
    assert scalar(db_path, "SELECT COUNT(*) FROM orders") == before

    body = customer_client.get("/order/new").get_data(as_text=True)
    assert "Quantity must be a whole number" in body


# EDGE CASE (mine): malformed quantities (negative, decimal, text, oversized)
# are a classic form-tampering vector and must all be rejected server-side.
def test_malformed_quantities_are_rejected(
        customer_client, get_form_token, available_menu_item, db_path):
    before = scalar(db_path, "SELECT COUNT(*) FROM orders")

    for quantity in ("-2", "2.5", "abc", "1000", "1e3"):
        response = place_order(customer_client, get_form_token,
                               available_menu_item["id"], quantity=quantity)
        assert response.status_code == 302, quantity

    assert scalar(db_path, "SELECT COUNT(*) FROM orders") == before


# EDGE CASE (mine): ordering an item marked sold out must be refused even by
# a direct POST with the item id, so unavailable products cannot be ordered.
def test_unavailable_menu_item_cannot_be_ordered(
        customer_client, get_form_token, unavailable_menu_item, db_path):
    before = scalar(db_path, "SELECT COUNT(*) FROM orders")

    response = place_order(customer_client, get_form_token,
                           unavailable_menu_item["id"], quantity="1")
    assert response.status_code == 302
    assert scalar(db_path, "SELECT COUNT(*) FROM orders") == before

    body = customer_client.get("/order/new").get_data(as_text=True)
    assert "currently unavailable" in body


# EDGE CASE (mine): a nonexistent or tampered menu item id must fail cleanly
# without inserting a partial order.
def test_nonexistent_menu_item_order_is_rejected(
        customer_client, get_form_token, db_path):
    before = scalar(db_path, "SELECT COUNT(*) FROM orders")

    response = place_order(customer_client, get_form_token,
                           item_id=999999, quantity="1")
    assert response.status_code == 302
    assert scalar(db_path, "SELECT COUNT(*) FROM orders") == before


# EDGE CASE (mine): role confusion must fail closed on the server: customers
# receive 403 on the kitchen page and on direct staff-only POST actions.
def test_customer_cannot_reach_staff_routes_by_url_or_post(
        customer_client, db_path):
    dashboard = customer_client.get("/kitchen")
    assert dashboard.status_code == 403
    assert "do not have permission" in dashboard.get_data(as_text=True)

    status_post = customer_client.post("/kitchen/order/1/status",
                                       data={"status": "Preparing"})
    assert status_post.status_code == 403
    assert scalar(db_path, "SELECT COUNT(*) FROM orders WHERE "
                  "status = 'Preparing'") >= 1


# EDGE CASE (mine): workflow integrity must reject backwards and skipped
# transitions (Ready -> Received, Received -> Ready) while keeping SQLite
# unchanged, so queue state cannot be corrupted by crafted requests.
def test_invalid_status_transitions_are_rejected(
        staff_client, get_form_token, ready_order_id, received_order_id,
        db_path):
    token = get_form_token(staff_client, "/kitchen")

    backwards = staff_client.post(
        f"/kitchen/order/{ready_order_id}/status",
        data={"_csrf_token": token, "status": "Received"})
    assert backwards.status_code == 302
    assert scalar(db_path, "SELECT status FROM orders WHERE id = ?",
                  (ready_order_id,)) == "Ready"

    skipped = staff_client.post(
        f"/kitchen/order/{received_order_id}/status",
        data={"_csrf_token": token, "status": "Ready"})
    assert skipped.status_code == 302
    assert scalar(db_path, "SELECT status FROM orders WHERE id = ?",
                  (received_order_id,)) == "Received"


# EDGE CASE (mine): logged-out users must not be able to submit protected
# forms directly; the request must redirect to login and insert nothing.
def test_logged_out_order_submission_is_redirect_and_saved_nowhere(
        client, db_path):
    before = scalar(db_path, "SELECT COUNT(*) FROM orders")

    response = client.post("/order/new", data={
        "menu_item": "1",
        "quantity": "1",
        "special_instructions": "",
    })
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]
    assert scalar(db_path, "SELECT COUNT(*) FROM orders") == before


# EDGE CASE (mine): duplicate usernames must be handled without crashing or
# creating a second account, with the assignment-required message shown.
def test_duplicate_username_registration_is_rejected(
        client, db_path):
    first = register(client, CUSTOMER_A[0], "some-long-password")
    assert first.status_code == 302
    assert scalar(db_path, "SELECT COUNT(*) FROM users WHERE username = ?",
                  (CUSTOMER_A[0],)) == 1

    body = client.get("/register").get_data(as_text=True)
    assert "That username is taken." in body


# EDGE CASE (mine): an incorrect password must fail with the same safe
# message as an unknown username and must not authenticate the session.
def test_wrong_password_login_fails_safely(client):
    response = attempt_login(client, CUSTOMER_A[0], "definitely-wrong")
    assert response.status_code == 302

    body = client.get("/login").get_data(as_text=True)
    assert "Incorrect username or password." in body
    assert client.get("/my-orders").status_code == 302


# EDGE CASE (mine): state-changing posts without a valid CSRF token must be
# rejected without side effects, blocking forged cross-site submissions.
def test_order_post_without_csrf_token_is_rejected(
        customer_client, available_menu_item, db_path):
    before = scalar(db_path, "SELECT COUNT(*) FROM orders")

    response = customer_client.post("/order/new", data={
        "menu_item": str(available_menu_item["id"]),
        "quantity": "1",
        "special_instructions": "",
    })
    assert response.status_code == 302
    assert scalar(db_path, "SELECT COUNT(*) FROM orders") == before


# EDGE CASE (mine): one customer must not be able to open another
# customer's order by changing the URL id; staff access remains allowed.
def test_customer_cannot_open_another_customers_order(
        customer_client, staff_client, staff_accessible_order_id):
    foreign = customer_client.get(
        f"/order/confirmation/{staff_accessible_order_id}")
    assert foreign.status_code == 403
    assert "do not have permission" in foreign.get_data(as_text=True)

    staff_view = staff_client.get(
        f"/order/confirmation/{staff_accessible_order_id}")
    assert staff_view.status_code == 200


# EDGE CASE (mine): deletion must never happen through a GET request; only
# the confirmed POST may remove an unreferenced record.
def test_get_request_cannot_delete_menu_item(
        staff_client, db_path):
    token_body = staff_client.get("/admin/menu/new").get_data(as_text=True)
    token = re.search(
        r'name="_csrf_token"\s+value="([^"]+)"', token_body).group(1)

    created = staff_client.post("/admin/menu/new", data={
        "_csrf_token": token,
        "name": "Edge Delete Target",
        "category": "Tests",
        "description": "",
        "price": "1.00",
        "available": "1",
    })
    assert created.status_code == 302

    item_id = item_id_by_name(db_path, "Edge Delete Target")
    confirmation = staff_client.get(f"/admin/menu/{item_id}/delete")
    assert confirmation.status_code == 200
    assert scalar(db_path, "SELECT COUNT(*) FROM menu_items "
                  "WHERE id = ?", (item_id,)) == 1


# EDGE CASE (mine): user-supplied HTML must render as escaped plain text,
# never as live markup, on both staff-managed content and navigation output.
def test_html_markup_is_escaped_not_interpreted(
        staff_client, get_form_token, db_path):
    token = get_form_token(staff_client, "/admin/menu/new")
    created = staff_client.post("/admin/menu/new", data={
        "_csrf_token": token,
        "name": "Escaped Item",
        "category": "Tests",
        "description": "<b>hello</b>",
        "price": "2.00",
        "available": "1",
    })
    assert created.status_code == 302

    menu_body = staff_client.get("/menu").get_data(as_text=True)
    assert "<b>hello</b>" not in menu_body
    assert "&lt;b&gt;hello&lt;/b&gt;" in menu_body


# EDGE CASE (mine): classic SQL injection payloads in the login username must
# fail exactly like any wrong credential, without errors or data exposure.
def test_sql_injection_login_payload_fails_gracefully(client, db_path):
    response = attempt_login(client, "' OR '1'='1' --", "anything")
    assert response.status_code == 302

    body = client.get("/login").get_data(as_text=True)
    assert "Incorrect username or password." in body
    assert client.get("/my-orders").status_code == 302
