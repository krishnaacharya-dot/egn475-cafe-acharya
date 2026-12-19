"""Shared pytest fixtures for the Café Calle Ocho test suite."""

import re
import sqlite3

import pytest

from werkzeug.security import generate_password_hash

import app as app_module
import db as db_module

CUSTOMER_A = ("alice", "alice-password-1")
CUSTOMER_B = ("bob", "bob-password-123")
STAFF = ("staffuser", "staff-password-1")

UNAVAILABLE_ITEM = {
    "name": "Sold Out Sammie",
    "category": "Sandwiches",
    "description": "Reserved sold-out item used by tests.",
    "price_cents": 525,
}


def _connect(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _seed_accounts(conn):
    for username, password, role in (
        (CUSTOMER_A[0], CUSTOMER_A[1], "customer"),
        (CUSTOMER_B[0], CUSTOMER_B[1], "customer"),
        (STAFF[0], STAFF[1], "staff"),
    ):
        conn.execute(
            "INSERT INTO users (username, password_hash, role) "
            "VALUES (?, ?, ?)",
            (username, generate_password_hash(password, method="scrypt"),
             role)
        )


def _user_id(conn, username):
    return conn.execute(
        "SELECT id FROM users WHERE username = ?", (username,)
    ).fetchone()["id"]


def _seed_orders(conn):
    """Seed one order per workflow status plus a staff-accessible order."""
    cortadito = conn.execute(
        "SELECT id, price_cents FROM menu_items WHERE name = 'Cortadito'"
    ).fetchone()
    alice = _user_id(conn, CUSTOMER_A[0])
    bob = _user_id(conn, CUSTOMER_B[0])

    seeds = [
        # (owner username, status, notes)
        (CUSTOMER_A[0], "Received", "Received fixture order"),
        (CUSTOMER_B[0], "Preparing", "Preparing fixture order"),
        (CUSTOMER_A[0], "Ready", "Ready fixture order"),
    ]

    for username, status, notes in seeds:
        cursor = conn.execute(
            "INSERT INTO orders (user_id, customer_name, status, notes) "
            "VALUES (?, ?, ?, ?)",
            (_user_id(conn, username), username, status, notes)
        )
        conn.execute(
            "INSERT INTO order_items "
            "(order_id, menu_item_id, quantity, unit_price_cents) "
            "VALUES (?, ?, 1, ?)",
            (cursor.lastrowid, cortadito["id"], cortadito["price_cents"])
        )


@pytest.fixture()
def db_path(tmp_path):
    return str(tmp_path / "cafe_pytest.sqlite")


@pytest.fixture()
def app(db_path):
    app_module.app.config.update(
        TESTING=True,
        DATABASE=db_path,
    )

    with app_module.app.app_context():
        db_module.init_db()
        conn = db_module.get_db()

        conn.execute(
            "INSERT INTO menu_items "
            "(name, category, description, price_cents, available) "
            "VALUES (?, ?, ?, ?, 0)",
            (UNAVAILABLE_ITEM["name"], UNAVAILABLE_ITEM["category"],
             UNAVAILABLE_ITEM["description"], UNAVAILABLE_ITEM["price_cents"])
        )

        _seed_accounts(conn)
        _seed_orders(conn)
        conn.commit()

    yield app_module.app


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def login_as():
    return login


@pytest.fixture()
def logout_as():
    return logout


@pytest.fixture()
def get_form_token():
    return form_token


@pytest.fixture()
def guest_client(client):
    return client


def login(client, username, password):
    """Authenticate through the real /login route and CSRF token."""
    body = client.get("/login").get_data(as_text=True)
    token = re.search(
        r'name="_csrf_token"\s+value="([^"]+)"', body).group(1)
    return client.post("/login", data={
        "_csrf_token": token,
        "username": username,
        "password": password,
    })


def logout(client):
    body = client.get("/").get_data(as_text=True)
    token = re.search(
        r'action="/logout".*?name="_csrf_token"\s+value="([^"]+)"',
        body, re.S).group(1)
    return client.post("/logout", data={"_csrf_token": token})


def form_token(client, path):
    """Read a CSRF token from any page that renders a POST form."""
    body = client.get(path).get_data(as_text=True)
    return re.search(
        r'name="_csrf_token"\s+value="([^"]+)"', body).group(1)


@pytest.fixture()
def customer_client(app):
    client = app.test_client()
    response = login(client, *CUSTOMER_A)
    assert response.status_code == 302
    return client


@pytest.fixture()
def second_customer_client(app):
    client = app.test_client()
    response = login(client, *CUSTOMER_B)
    assert response.status_code == 302
    return client


@pytest.fixture()
def staff_client(app):
    client = app.test_client()
    response = login(client, *STAFF)
    assert response.status_code == 302
    return client


@pytest.fixture()
def available_menu_item(db_path):
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT id, name, price_cents FROM menu_items "
            "WHERE available = 1 AND name = 'Cortadito'"
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


@pytest.fixture()
def unavailable_menu_item(db_path):
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT id, name, price_cents FROM menu_items "
            "WHERE available = 0"
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def _order_id_by_status(db_path, status):
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT id FROM orders WHERE status = ?", (status,)
        ).fetchone()
        return row["id"]
    finally:
        conn.close()


@pytest.fixture()
def received_order_id(db_path):
    return _order_id_by_status(db_path, "Received")


@pytest.fixture()
def preparing_order_id(db_path):
    return _order_id_by_status(db_path, "Preparing")


@pytest.fixture()
def ready_order_id(db_path):
    return _order_id_by_status(db_path, "Ready")


@pytest.fixture()
def customer_order_id(received_order_id):
    """An order owned by customer A."""
    return received_order_id


@pytest.fixture()
def staff_accessible_order_id(preparing_order_id):
    """An order owned by customer B but reachable through staff views."""
    return preparing_order_id
