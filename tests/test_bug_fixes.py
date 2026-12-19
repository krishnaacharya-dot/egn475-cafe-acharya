"""Regression tests for bugs confirmed during the Week 7 bug bash."""

import re

from conftest import CUSTOMER_A
from test_edge_cases import attempt_login, register
from test_happy_paths import item_id_by_name, place_order, scalar


# BUG #1: a failed submission left its validation state in the session
# forever, so the same form later showed stale errors after success.
def test_successful_submission_clears_stale_validation_state(
        customer_client, get_form_token, available_menu_item, db_path):
    # One token fetch only: no form GET may run between the failed and
    # successful submissions, otherwise it would consume the stale state
    # and hide the defect this regression test exists to capture.
    token = get_form_token(customer_client, "/order/new")

    invalid = customer_client.post("/order/new", data={
        "_csrf_token": token,
        "menu_item": "",
        "quantity": "2",
        "special_instructions": "",
    })
    assert invalid.status_code == 302

    valid = customer_client.post("/order/new", data={
        "_csrf_token": token,
        "menu_item": str(available_menu_item["id"]),
        "quantity": "2",
        "special_instructions": "",
    })
    assert valid.status_code == 302

    fresh_form = customer_client.get("/order/new").get_data(as_text=True)
    assert "Please select a menu item." not in fresh_form
    assert 'value="0"' in fresh_form  # quantity default restored


# BUG #2: an incorrect password wiped the typed username and showed no
# field-level error, forcing retyping of the whole login form.
def test_failed_login_preserves_username_and_field_error(client):
    response = attempt_login(client, CUSTOMER_A[0], "definitely-wrong")
    assert response.status_code == 302

    body = client.get("/login").get_data(as_text=True)
    assert f'value="{CUSTOMER_A[0]}"' in body
    assert "Incorrect username or password." in body


# BUG #3: GET /logout (and any other unsupported method) returned the raw
# server error page instead of the application's friendly error styling.
def test_get_logout_returns_friendly_405(customer_client):
    response = customer_client.get("/logout")
    assert response.status_code == 405
    body = response.get_data(as_text=True)
    assert "405" in body
    assert "Return to Home" in body


# BUG #4: the item detail page of a sold-out product still offered the
# "Place an Order" call to action, sending customers to an item they cannot
# select in the order form.
def test_sold_out_item_detail_hides_order_call_to_action(
        staff_client, unavailable_menu_item):
    detail = staff_client.get(
        f"/menu/{unavailable_menu_item['id']}")
    assert detail.status_code == 200

    body = detail.get_data(as_text=True)
    assert "sold out" in body
    assert 'href="/order/new"' not in body


# BUG #5: registration accepted arbitrarily long passwords, passing giant
# inputs into scrypt hashing; login could be stalled the same way.
def test_registration_rejects_oversized_password(client, db_path):
    response = register(client, "hugepassuser", "x" * 200)
    assert response.status_code == 302

    assert scalar(db_path, "SELECT COUNT(*) FROM users "
                  "WHERE username = 'hugepassuser'") == 0

    body = client.get("/register").get_data(as_text=True)
    assert "128 characters or fewer" in body


# BUG #5 (companion): an oversized password at login must fail fast with the
# standard credential error instead of hashing the huge input.
def test_login_rejects_oversized_password_safely(client):
    response = attempt_login(client, CUSTOMER_A[0], "y" * 200)
    assert response.status_code == 302
    assert client.get("/my-orders").status_code == 302
