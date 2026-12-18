
import sqlite3
import click
from flask import current_app, g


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


def init_db():
    """Create database tables and seed data using schema.sql."""
    db = get_db()

    with current_app.open_resource("schema.sql") as f:
        db.executescript(f.read().decode("utf8"))


@click.command("init-db")
def init_db_command():
    """Initialize the database."""
    init_db()
    click.echo("Initialized the database.")


def _table_names(db):
    rows = db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    return {row["name"] for row in rows}


def _column_names(db, table):
    rows = db.execute(f"PRAGMA table_info({table})").fetchall()
    return {row["name"] for row in rows}


def ensure_schema():
    """
    Make sure the database is usable without destroying data.

    - A brand-new or empty database is initialized from schema.sql.
    - An existing database is migrated in place:
      * order_items gains a unit_price_cents column (purchase-time pricing)
        and existing rows are backfilled from the menu prices.
      * legacy order statuses (Pending/Completed) are renamed to the
        final workflow values (Received/Ready).
    """
    db = get_db()

    try:
        tables = _table_names(db)

        if "menu_items" not in tables or "orders" not in tables:
            # Fresh (or empty) database file: safe to create everything.
            init_db()
            return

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
