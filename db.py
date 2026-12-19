
import os
import sqlite3

import click
from flask import current_app, g
from werkzeug.security import generate_password_hash

# Menu items required for the Week 6 usability tasks. They are seeded into
# existing databases only when missing, never over existing rows.
USABILITY_MENU_SEEDS = [
    (
        "Cortadito",
        "Coffee",
        "Cuban espresso cut with a splash of steamed milk.",
        275,
    ),
    (
        "Pastelito de Guava",
        "Bakery",
        "Sweet flaky pastelito filled with guava.",
        150,
    ),
]

USERS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('customer', 'staff'))
)
"""


def get_db():
    """Open a database connection for the current request."""
    if "db" not in g:
        g.db = sqlite3.connect(
            current_app.config["DATABASE"]
        )
        g.db.row_factory = sqlite3.Row

        # Enable foreign key enforcement
        g.db.execute("PRAGMA foreign_keys = ON")

    return g.db


def close_db(e=None):
    """Close the database connection after each request."""
    db = g.pop("db", None)

    if db is not None:
        db.close()


def create_staff_account(database, username, password):
    """
    Insert a staff account with a scrypt password hash.

    Returns True when created, False when the username already exists,
    and None when the credentials were not supplied.
    """
    if not username or not password:
        return None

    try:
        with database:
            database.execute(
                """
                INSERT INTO users (username, password_hash, role)
                VALUES (?, ?, 'staff')
                """,
                (
                    username,
                    generate_password_hash(password, method="scrypt"),
                )
            )
        return True
    except sqlite3.IntegrityError:
        return False


def _staff_credentials():
    """Read staff credentials from the environment, if configured."""
    username = os.environ.get("CAFE_STAFF_USERNAME")
    password = os.environ.get("CAFE_STAFF_PASSWORD")
    return username, password


def init_db():
    """Create database tables and seed data using schema.sql."""
    db = get_db()

    with current_app.open_resource("schema.sql") as f:
        db.executescript(f.read().decode("utf8"))

    # Optional staff seeding from the environment for fresh databases.
    create_staff_account(db, *_staff_credentials())


@click.command("init-db")
def init_db_command():
    """Initialize the database and create the staff account."""
    username, password = _staff_credentials()

    if username and password:
        init_db()
        created = create_staff_account(get_db(), username, password)
        if created:
            click.echo("Initialized the database with the staff account.")
        else:
            click.echo(
                "Initialized the database. Staff username already exists; "
                "no new account was created."
            )
        return

    # No environment credentials: prompt securely instead of hardcoding.
    username = click.prompt("Staff username")
    password = click.prompt(
        "Staff password", hide_input=True, confirmation_prompt=True
    )

    init_db()
    created = create_staff_account(get_db(), username, password)

    if created:
        click.echo("Initialized the database with the staff account.")
    else:
        click.echo(
            "Initialized the database. Staff username already exists; "
            "no new account was created."
        )


def _table_names(db):
    rows = db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    return {row["name"] for row in rows}


def _column_names(db, table):
    rows = db.execute(f"PRAGMA table_info({table})").fetchall()
    return {row["name"] for row in rows}


def _migrate_users_table(db, tables):
    """
    Guarantee a users table with the customer/staff role model.

    Existing rows are preserved; unknown roles are normalized to the
    closest final role. The rebuild enforces the role CHECK constraint.
    """
    required_columns = {"id", "username", "password_hash", "role"}

    if "users" not in tables:
        db.execute(USERS_TABLE_SQL)
        return

    ddl_row = db.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'users'"
    ).fetchone()
    ddl = (ddl_row["sql"] or "").lower() if ddl_row else ""
    columns = _column_names(db, "users")

    has_role_check = "role in" in ddl and "'customer'" in ddl
    rebuild = not required_columns <= columns or not has_role_check

    if rebuild:
        db.execute(
            """
            CREATE TABLE users_v2 (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('customer', 'staff'))
            )
            """
        )
        db.execute(
            """
            INSERT INTO users_v2 (id, username, password_hash, role)
            SELECT id, username, password_hash,
                   CASE WHEN LOWER(role) IN ('staff', 'admin', 'manager')
                        THEN 'staff' ELSE 'customer' END
            FROM users
            """
        )
        db.execute("DROP TABLE users")
        db.execute("ALTER TABLE users_v2 RENAME TO users")
    else:
        db.execute(
            "UPDATE users SET role = 'staff' "
            "WHERE role NOT IN ('customer', 'staff')"
        )


def _migrate_orders_table(db):
    """Add the user_id ownership column when it is missing."""
    columns = _column_names(db, "orders")

    if "user_id" not in columns:
        db.execute(
            "ALTER TABLE orders "
            "ADD COLUMN user_id INTEGER REFERENCES users(id)"
        )


def _seed_usability_menu_items(db):
    """Add usability-task menu items only when they do not exist yet."""
    for name, category, description, price_cents in USABILITY_MENU_SEEDS:
        existing = db.execute(
            "SELECT id FROM menu_items WHERE name = ?", (name,)
        ).fetchone()

        if existing is None:
            db.execute(
                """
                INSERT INTO menu_items
                (name, category, description, price_cents, available)
                VALUES (?, ?, ?, ?, 1)
                """,
                (name, category, description, price_cents)
            )


def ensure_schema():
    """
    Make sure the database is usable without destroying data.

    - A brand-new or empty database is initialized from schema.sql.
    - An existing database is migrated in place:
      * the users table is rebuilt into the customer/staff role model
        while preserving rows;
      * orders gains a user_id ownership column;
      * order_items gains a unit_price_cents column (purchase-time
        pricing) and existing rows are backfilled from the menu prices;
      * legacy order statuses (Pending/Completed) are renamed to the
        final workflow values (Received/Ready);
      * usability-test menu items are added only when missing.
    """
    db = get_db()

    try:
        tables = _table_names(db)
        core_tables = {"menu_items", "orders", "order_items"}

        if not core_tables <= tables:
            # Fresh (or empty) database file: safe to create everything.
            init_db()
            return

        _migrate_users_table(db, tables)

        if "order_items" in tables:
            columns = _column_names(db, "order_items")

            if "unit_price_cents" not in columns:
                db.execute(
                    "ALTER TABLE order_items "
                    "ADD COLUMN unit_price_cents INTEGER"
                )

            # Backfill purchase prices for rows saved before the column
            # existed so historical totals stay accurate.
            db.execute(
                """
                UPDATE order_items
                SET unit_price_cents = (
                    SELECT price_cents
                    FROM menu_items
                    WHERE menu_items.id = order_items.menu_item_id
                )
                WHERE unit_price_cents IS NULL
                """
            )

        _migrate_orders_table(db)
        _seed_usability_menu_items(db)

        # Reconcile legacy status names with the final workflow.
        db.execute(
            "UPDATE orders SET status = 'Received' "
            "WHERE LOWER(status) IN ('pending', 'received')"
        )
        db.execute(
            "UPDATE orders SET status = 'Preparing' "
            "WHERE LOWER(status) = 'preparing'"
        )
        db.execute(
            "UPDATE orders SET status = 'Ready' "
            "WHERE LOWER(status) IN ('completed', 'complete', 'ready')"
        )
        db.execute(
            "UPDATE orders SET status = 'Picked Up' "
            "WHERE LOWER(status) IN ('picked up', 'picked_up', 'picked-up')"
        )

        # Optional staff seeding for migrated databases when the
        # environment carries credentials and no staff account exists.
        staff_exists = db.execute(
            "SELECT id FROM users WHERE role = 'staff' LIMIT 1"
        ).fetchone()

        if staff_exists is None:
            create_staff_account(db, *_staff_credentials())

        db.commit()

    except sqlite3.Error:
        # Never crash the app because of a migration problem; reads still work.
        db.rollback()


def init_app(app):
    """Register database functions with Flask."""
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)

    # Non-destructive startup migration for existing database files.
    with app.app_context():
        ensure_schema()
