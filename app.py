
import os
import re
import secrets
import shutil
import sqlite3
import functools
from decimal import Decimal, InvalidOperation

import db

from flask import (
    Flask,
    render_template,
    abort,
    flash,
    g,
    request,
    redirect,
    session,
    url_for,
)
from werkzeug.security import (
    check_password_hash,
    generate_password_hash,
)

# ---------------------------------------------------------------------------
# Constants and workflow rules
# ---------------------------------------------------------------------------

MAX_NAME_LENGTH = 100
MAX_CATEGORY_LENGTH = 60
MAX_DESCRIPTION_LENGTH = 500
MAX_PRICE_DOLLARS = Decimal("10000")
MAX_QUANTITY = 50

# Final status workflow: Received -> Preparing -> Ready -> Picked Up
STATUS_FLOW = {
    "Received": "Preparing",
    "Preparing": "Ready",
    "Ready": "Picked Up",
}
FINAL_STATUSES = ("Received", "Preparing", "Ready", "Picked Up")

PRICE_PATTERN = re.compile(r"(?:\d+(?:\.\d{1,2})?|\.\d{1,2})")
QUANTITY_PATTERN = re.compile(r"\d{1,3}")
ID_PATTERN = re.compile(r"\d+")

# ---------------------------------------------------------------------------
# Application setup
# ---------------------------------------------------------------------------

app = Flask(__name__)

# Session/flash secret: production deployments must set SECRET_KEY in the
# environment; "dev" remains the documented development fallback.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev")

# SQLite database configuration
app.config["DATABASE"] = os.path.join(
    app.instance_path, "egn475.sqlite"
)

# Create instance folder
os.makedirs(app.instance_path, exist_ok=True)

# Preserve existing local data if upgrading from cafe.sqlite
_legacy_db_path = os.path.join(app.instance_path, "cafe.sqlite")
if (
    not os.path.exists(app.config["DATABASE"])
    and os.path.exists(_legacy_db_path)
):
    shutil.copy2(_legacy_db_path, app.config["DATABASE"])

# Register database helper (also runs the non-destructive migration)
db.init_app(app)


# ---------------------------------------------------------------------------
# Template helpers
# ---------------------------------------------------------------------------

@app.template_filter("money")
def money(cents):
    """Format an integer number of cents as a dollar string."""
    try:
        cents = int(cents or 0)
    except (TypeError, ValueError):
        cents = 0
    return f"${cents / 100:.2f}"


def csrf_token():
    """Return the per-session token used by state-changing forms."""
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_hex(32)
    return session["_csrf_token"]


app.jinja_env.globals["csrf_token"] = csrf_token


def csrf_ok():
    """Validate the CSRF token submitted with a state-changing request."""
    stored = session.get("_csrf_token", "")
    supplied = request.form.get("_csrf_token", "")
    return bool(
        stored and supplied and secrets.compare_digest(stored, supplied)
    )


# ---------------------------------------------------------------------------
# Authentication: current user loading, registration, login, logout
# ---------------------------------------------------------------------------

@app.before_request
def load_logged_in_user():
    """Load the logged-in user (or None) for every request and template."""
    user_id = session.get("user_id")

    if user_id is None:
        g.user = None
    else:
        g.user = db.get_db().execute(
            "SELECT * FROM users WHERE id = ?",
            (user_id,)
        ).fetchone()

        # A session for a deleted account must not keep working.
        if g.user is None:
            session.clear()
            g.user = None


def _safe_redirect_target(default_endpoint):
    """Only allow relative, in-application redirect destinations."""
    target = (request.form.get("next") or "").strip()

    if (
        target.startswith("/")
        and not target.startswith("//")
        and "\\" not in target
        and ":" not in target
    ):
        return target

    return url_for(default_endpoint)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        if not csrf_ok():
            flash(
                "Your session expired. Please try registering again.",
                "error"
            )
            return redirect(url_for("register"))

        errors = {}

        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirmation = request.form.get("confirm_password") or ""

        if not username:
            errors["username"] = "Username is required."
        elif len(username) > 40 or len(username) < 3:
            errors["username"] = (
                "Username must be between 3 and 40 characters."
            )

        if len(password) > 128:
            errors["password"] = (
                "Password must be 128 characters or fewer."
            )
        elif len(password) < 8:
            errors["password"] = (
                "Password must be at least 8 characters long."
            )

        if confirmation != password:
            errors["confirm_password"] = (
                "Passwords do not match."
            )

        values = {"username": username}

        if errors:
            return redirect_with_form("register", errors, values)

        database = db.get_db()

        try:
            with database:
                database.execute(
                    """
                    INSERT INTO users (username, password_hash, role)
                    VALUES (?, ?, 'customer')
                    """,
                    (
                        username,
                        # Public registration always creates customers;
                        # the role is never taken from the form.
                        generate_password_hash(
                            password, method="scrypt"
                        ),
                    )
                )
        except sqlite3.IntegrityError:
            flash("That username is taken.", "error")
            return redirect_with_form(
                "register",
                {"username": "That username is taken."},
                values,
            )
        except sqlite3.Error:
            flash(
                "The account could not be created. Please try again.",
                "error"
            )
            return redirect(url_for("register"))

        flash(
            "Account created successfully. You can now log in.",
            "success"
        )
        clear_form_stash("register")
        return redirect(url_for("login"))

    errors, values = load_form_context(
        "register", defaults={"username": ""}
    )

    return render_template(
        "register.html", errors=errors, values=values
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if not csrf_ok():
            flash(
                "Your session expired. Please log in again.",
                "error"
            )
            return redirect(url_for("login"))

        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        database = db.get_db()
        user = database.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()

        if user is None or len(password) > 128 or not check_password_hash(
            user["password_hash"], password
        ):
            # Identical message for unknown users and wrong passwords;
            # the typed username survives the failed attempt.
            return redirect_with_form(
                "login",
                {"password": "Incorrect username or password."},
                {"username": username},
                message="Incorrect username or password.",
            )

        # Start a clean session for the newly authenticated user.
        session.clear()
        session["user_id"] = user["id"]

        flash(f"Welcome back, {user['username']}!", "success")

        if user["role"] == "staff":
            return redirect(_safe_redirect_target("kitchen"))

        return redirect(_safe_redirect_target("menu"))

    errors, values = load_form_context(
        "login", defaults={"username": ""}
    )

    return render_template(
        "login.html", errors=errors, values=values
    )


@app.route("/logout", methods=["POST"])
def logout():
    if not csrf_ok():
        flash(
            "Your session expired. You remain logged out.",
            "error"
        )
        return redirect(url_for("home"))

    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("home"))


# ---------------------------------------------------------------------------
# Authorization decorators
# ---------------------------------------------------------------------------

def login_required(view):
    """Redirect unauthenticated visitors to the login page."""
    @functools.wraps(view)
    def wrapped_view(**kwargs):
        if g.user is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view(**kwargs)
    return wrapped_view


def staff_required(view):
    """Return 403 for any authenticated user without the staff role."""
    @functools.wraps(view)
    def wrapped_view(**kwargs):
        if g.user is None or g.user["role"] != "staff":
            abort(403)
        return view(**kwargs)
    return wrapped_view


# ---------------------------------------------------------------------------
# Validation helpers (server-side only, shared by all forms)
# ---------------------------------------------------------------------------

def parse_price_cents(raw):
    """Convert a dollar string to integer cents using Decimal math."""
    raw = (raw or "").strip().lstrip("$").strip()

    if not raw or not PRICE_PATTERN.fullmatch(raw):
        return None, "Please enter a valid price."

    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None, "Please enter a valid price."

    cents = value.scaleb(2)

    if cents != cents.to_integral_value():
        return None, "Price may not have more than two decimal places."

    if value > MAX_PRICE_DOLLARS:
        return None, "Please enter a price of $10,000 or less."

    return int(cents), None


def parse_quantity(raw):
    """Return a positive integer quantity or None."""
    raw = (raw or "").strip()

    if not QUANTITY_PATTERN.fullmatch(raw):
        return None

    quantity = int(raw)
    if not 1 <= quantity <= MAX_QUANTITY:
        return None

    return quantity


def parse_positive_id(raw):
    """Return a positive integer id or None."""
    raw = (raw or "").strip()
    if not ID_PATTERN.fullmatch(raw):
        return None
    value = int(raw)
    return value if value > 0 else None


def validate_menu_form(form):
    """Validate menu item fields; return (errors, values) dictionaries."""
    errors = {}

    name = (form.get("name") or "").strip()
    category = (form.get("category") or "").strip()
    description = (form.get("description") or "").strip()
    price_raw = (form.get("price") or "").strip()
    available = 1 if form.get("available") == "1" else 0

    if not name:
        errors["name"] = "Menu item name is required."
    elif len(name) > MAX_NAME_LENGTH:
        errors["name"] = (
            f"Name must be {MAX_NAME_LENGTH} characters or fewer."
        )

    if not category:
        errors["category"] = "Category is required."
    elif len(category) > MAX_CATEGORY_LENGTH:
        errors["category"] = (
            f"Category must be {MAX_CATEGORY_LENGTH} characters or fewer."
        )

    if len(description) > MAX_DESCRIPTION_LENGTH:
        errors["description"] = (
            f"Description must be {MAX_DESCRIPTION_LENGTH} "
            "characters or fewer."
        )

    price_cents, price_error = parse_price_cents(price_raw)
    if price_error:
        errors["price"] = price_error

    values = {
        "name": name,
        "category": category,
        "description": description,
        "price": price_raw,
        "available": available,
        "price_cents": price_cents,
    }
    return errors, values


# ---------------------------------------------------------------------------
# Flash + Post/Redirect/Get helpers for failed form submissions
# ---------------------------------------------------------------------------

def _form_keys(endpoint):
    """Session keys that scope validation state to a single form."""
    return f"_form_errors:{endpoint}", f"_form_values:{endpoint}"


def redirect_with_form(endpoint, errors, values, message=None, **kwargs):
    """Redirect back to a form while preserving errors and entered values."""
    errors_key, values_key = _form_keys(endpoint)
    session[errors_key] = errors
    session[values_key] = values
    flash(
        message
        or "Please correct the highlighted fields and try again.",
        "error"
    )
    return redirect(url_for(endpoint, **kwargs))


def clear_form_stash(endpoint):
    """Drop a form's stale validation state after a successful submission."""
    errors_key, values_key = _form_keys(endpoint)
    session.pop(errors_key, None)
    session.pop(values_key, None)


def load_form_context(endpoint, defaults=None):
    """Pop endpoint-scoped form errors/values over the given defaults."""
    errors_key, values_key = _form_keys(endpoint)
    errors = session.pop(errors_key, None) or {}
    values = session.pop(values_key, None) or {}
    merged = dict(defaults or {})
    merged.update(values)
    return errors, merged


# ---------------------------------------------------------------------------
# Customer pages
# ---------------------------------------------------------------------------

# Home page
@app.route("/")
def home():
    return render_template("index.html")


# Main menu - read from SQLite, with category filtering and search
@app.route("/menu")
def menu():
    database = db.get_db()

    category = (request.args.get("category") or "").strip()
    search = (request.args.get("q") or "").strip()

    sql = """
        SELECT id, name, category, description, price_cents, available
        FROM menu_items
        WHERE available = 1
    """
    params = []

    if category:
        sql += " AND category = ?"
        params.append(category)

    if search:
        escaped = (
            search.replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        sql += " AND (name LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\')"
        pattern = f"%{escaped}%"
        params.extend([pattern, pattern])

    sql += " ORDER BY category, name"

    items = database.execute(sql, params).fetchall()

    categories = database.execute(
        """
        SELECT DISTINCT category
        FROM menu_items
        WHERE available = 1
        ORDER BY category
        """
    ).fetchall()

    any_available = database.execute(
        "SELECT COUNT(*) AS total FROM menu_items WHERE available = 1"
    ).fetchone()["total"]

    return render_template(
        "menu.html",
        items=items,
        categories=categories,
        selected_category=category,
        search=search,
        has_available_items=any_available > 0,
    )


# Menu item detail - read from SQLite
@app.route("/menu/<int:item_id>")
def item_detail(item_id):
    database = db.get_db()

    item = database.execute(
        """
        SELECT id, name, category, description, price_cents, available
        FROM menu_items
        WHERE id = ?
        """,
        (item_id,)
    ).fetchone()

    if item is None:
        abort(404)

    return render_template("item_detail.html", item=item)


# New order form - now submits real orders to SQLite
@app.route("/order/new", methods=["GET", "POST"])
@login_required
def new_order():
    database = db.get_db()

    if request.method == "POST":
        if not csrf_ok():
            flash(
                "Your session expired. Please submit the order again.",
                "error"
            )
            return redirect(url_for("new_order"))

        errors = {}
        values = {"special_instructions": ""}

        # The order belongs to the authenticated account; never trust a
        # client-submitted user id or name.
        customer_name = g.user["username"]
        instructions = (
            request.form.get("special_instructions") or ""
        ).strip()
        values["special_instructions"] = instructions

        if len(instructions) > MAX_DESCRIPTION_LENGTH:
            errors["special_instructions"] = (
                "Special instructions must be "
                f"{MAX_DESCRIPTION_LENGTH} characters or fewer."
            )

        selected_lines = []
        qty_keys = [k for k in request.form if k.startswith("qty_")]

        if qty_keys:
            # Multi-item form submission: qty_<item_id> per menu item.
            has_qty_error = False
            for key in qty_keys:
                raw_qty = (request.form.get(key) or "").strip()
                values[key] = raw_qty

                if raw_qty == "" or raw_qty == "0":
                    continue

                item_id = parse_positive_id(key[4:])
                quantity = parse_quantity(raw_qty)

                if quantity is None:
                    errors[key] = (
                        "Quantity must be a whole number between "
                        f"1 and {MAX_QUANTITY}."
                    )
                    has_qty_error = True
                    continue

                if item_id is None:
                    errors[key] = (
                        "That menu item no longer exists. "
                        "Please choose another."
                    )
                    has_qty_error = True
                    continue

                # Never trust item or price details sent by the browser.
                item = database.execute(
                    """
                    SELECT id, name, price_cents, available
                    FROM menu_items
                    WHERE id = ?
                    """,
                    (item_id,)
                ).fetchone()

                if item is None:
                    errors[key] = (
                        "That menu item no longer exists. "
                        "Please choose another."
                    )
                    has_qty_error = True
                elif not item["available"]:
                    errors[key] = (
                        f"{item['name']} is currently unavailable. "
                        "Please choose another item."
                    )
                    has_qty_error = True
                else:
                    selected_lines.append((item, quantity))

            if not selected_lines and not has_qty_error:
                errors["selection"] = (
                    "Please select at least one menu item "
                    "with a quantity of 1 or more."
                )
        else:
            # Single-item form payload compatibility.
            menu_item_id = parse_positive_id(request.form.get("menu_item"))
            quantity = parse_quantity(request.form.get("quantity"))

            item = None
            if menu_item_id is None:
                errors["menu_item"] = "Please select a menu item."
            else:
                item = database.execute(
                    """
                    SELECT id, name, price_cents, available
                    FROM menu_items
                    WHERE id = ?
                    """,
                    (menu_item_id,)
                ).fetchone()

                if item is None:
                    errors["menu_item"] = (
                        "That menu item no longer exists. "
                        "Please choose another."
                    )
                elif not item["available"]:
                    errors["menu_item"] = (
                        f"{item['name']} is currently unavailable. "
                        "Please choose another item."
                    )

            if quantity is None:
                errors["quantity"] = (
                    "Quantity must be a whole number between "
                    f"1 and {MAX_QUANTITY}."
                )

            values.update({
                "menu_item": request.form.get("menu_item") or "",
                "quantity": (request.form.get("quantity") or "").strip(),
            })

            if item is not None and quantity is not None:
                selected_lines.append((item, quantity))

        if errors:
            return redirect_with_form("new_order", errors, values)

        try:
            with database:
                cursor = database.execute(
                    """
                    INSERT INTO orders
                        (user_id, customer_name, status, notes)
                    VALUES (?, ?, 'Received', ?)
                    """,
                    (g.user["id"], customer_name, instructions or None)
                )
                order_id = cursor.lastrowid

                for item, quantity in selected_lines:
                    database.execute(
                        """
                        INSERT INTO order_items
                        (order_id, menu_item_id, quantity, unit_price_cents)
                        VALUES (?, ?, ?, ?)
                        """,
                        (
                            order_id,
                            item["id"],
                            quantity,
                            item["price_cents"]
                        )
                    )
        except sqlite3.Error:
            flash(
                "We could not save your order. Please try again.",
                "error"
            )
            return redirect(url_for("new_order"))

        flash("Order placed successfully.", "success")
        clear_form_stash("new_order")
        return redirect(url_for("order_confirmation", order_id=order_id))

    errors, values = load_form_context("new_order")

    items = database.execute(
        """
        SELECT id, name, category, price_cents
        FROM menu_items
        WHERE available = 1
        ORDER BY category, name
        """
    ).fetchall()

    return render_template(
        "order_new.html",
        items=items,
        errors=errors,
        values=values,
        has_available_items=len(items) > 0,
    )


# Order confirmation - safe to refresh; it never resubmits anything
@app.route("/order/confirmation/<int:order_id>")
@login_required
def order_confirmation(order_id):
    database = db.get_db()

    order = database.execute(
        """
        SELECT id, user_id, customer_name, status, notes, created_at
        FROM orders
        WHERE id = ?
        """,
        (order_id,)
    ).fetchone()

    if order is None:
        abort(404)

    # Ownership is enforced server-side: only the ordering customer and
    # staff may see the record. Historical unowned orders are staff-only.
    if (
        g.user["role"] != "staff"
        and order["user_id"] != g.user["id"]
    ):
        abort(403)

    lines = database.execute(
        """
        SELECT
            menu_items.name AS item_name,
            order_items.quantity,
            COALESCE(order_items.unit_price_cents,
                     menu_items.price_cents, 0) AS unit_price_cents
        FROM order_items
        LEFT JOIN menu_items
            ON order_items.menu_item_id = menu_items.id
        WHERE order_items.order_id = ?
        ORDER BY order_items.id
        """,
        (order_id,)
    ).fetchall()

    total_cents = sum(
        line["quantity"] * line["unit_price_cents"] for line in lines
    )

    return render_template(
        "order_confirmation.html",
        order=order,
        lines=lines,
        total_cents=total_cents,
    )


# ---------------------------------------------------------------------------
# Kitchen dashboard and status workflow
# ---------------------------------------------------------------------------

@app.route("/kitchen")
@login_required
@staff_required
def kitchen():
    database = db.get_db()

    orders = database.execute("""
        SELECT
            orders.id,
            orders.customer_name AS customer,
            orders.status,
            orders.notes,
            orders.created_at,
            GROUP_CONCAT(
                menu_items.name || ' ×' || order_items.quantity,
                ', '
            ) AS items
        FROM orders
        LEFT JOIN order_items
            ON orders.id = order_items.order_id
        LEFT JOIN menu_items
            ON order_items.menu_item_id = menu_items.id
        WHERE orders.status IN ('Received', 'Preparing', 'Ready')
        GROUP BY orders.id
        ORDER BY orders.created_at ASC, orders.id ASC
    """).fetchall()

    return render_template("kitchen.html", orders=orders)


@app.route(
    "/kitchen/order/<int:order_id>/status", methods=["POST"]
)
@login_required
@staff_required
def update_order_status(order_id):
    database = db.get_db()

    if not csrf_ok():
        flash(
            "Your session expired. The order status was not changed.",
            "error"
        )
        return redirect(url_for("kitchen"))

    order = database.execute(
        "SELECT id, status FROM orders WHERE id = ?",
        (order_id,)
    ).fetchone()

    if order is None:
        abort(404)

    requested = (request.form.get("status") or "").strip()
    current = order["status"]
    allowed_next = STATUS_FLOW.get(current)

    if allowed_next is None:
        flash(
            f"Order #{order_id} is already {current} and cannot be updated.",
            "warning"
        )
    elif requested not in FINAL_STATUSES:
        flash("Invalid status requested.", "error")
    elif requested != allowed_next:
        flash(
            f"Order #{order_id} cannot move from {current} to {requested}.",
            "error"
        )
    else:
        try:
            with database:
                database.execute(
                    "UPDATE orders SET status = ? WHERE id = ?",
                    (requested, order_id)
                )
        except sqlite3.Error:
            flash(
                "The status change could not be saved. Please try again.",
                "error"
            )
            return redirect(url_for("kitchen"))

        flash(f"Order #{order_id} marked {requested}.", "success")

    return redirect(url_for("kitchen"))


# ---------------------------------------------------------------------------
# Order history
# ---------------------------------------------------------------------------

@app.route("/orders")
@login_required
@staff_required
def order_history():
    database = db.get_db()

    orders = database.execute("""
        SELECT
            orders.id,
            orders.customer_name AS customer,
            orders.status,
            orders.notes,
            orders.created_at,
            GROUP_CONCAT(
                COALESCE(menu_items.name, 'Removed item')
                || ' ×' || order_items.quantity,
                ', '
            ) AS items,
            CAST(COALESCE(SUM(
                order_items.quantity * COALESCE(
                    order_items.unit_price_cents,
                    menu_items.price_cents, 0)
            ), 0) AS INTEGER) AS total_cents
        FROM orders
        LEFT JOIN order_items
            ON orders.id = order_items.order_id
        LEFT JOIN menu_items
            ON order_items.menu_item_id = menu_items.id
        GROUP BY orders.id
        ORDER BY orders.created_at DESC, orders.id DESC
    """).fetchall()

    return render_template("orders.html", orders=orders)


@app.route("/my-orders")
@login_required
def my_orders():
    """Show only the orders that belong to the logged-in account."""
    database = db.get_db()

    orders = database.execute("""
        SELECT
            orders.id,
            orders.customer_name AS customer,
            orders.status,
            orders.notes,
            orders.created_at,
            GROUP_CONCAT(
                COALESCE(menu_items.name, 'Removed item')
                || ' ×' || order_items.quantity,
                ', '
            ) AS items,
            CAST(COALESCE(SUM(
                order_items.quantity * COALESCE(
                    order_items.unit_price_cents,
                    menu_items.price_cents, 0)
            ), 0) AS INTEGER) AS total_cents
        FROM orders
        LEFT JOIN order_items
            ON orders.id = order_items.order_id
        LEFT JOIN menu_items
            ON order_items.menu_item_id = menu_items.id
        WHERE orders.user_id = ?
        GROUP BY orders.id
        ORDER BY orders.created_at DESC, orders.id DESC
    """, (g.user["id"],)).fetchall()

    return render_template("my_orders.html", orders=orders)


# ---------------------------------------------------------------------------
# Staff menu management (create, read, update, delete)
# ---------------------------------------------------------------------------

@app.route("/admin/menu")
@login_required
@staff_required
def menu_admin():
    database = db.get_db()

    items = database.execute(
        """
        SELECT id, name, category, description, price_cents, available
        FROM menu_items
        ORDER BY name
        """
    ).fetchall()

    return render_template("menu_admin.html", items=items)


@app.route("/admin/menu/new", methods=["GET", "POST"])
@login_required
@staff_required
def new_menu_item():
    if request.method == "POST":
        if not csrf_ok():
            flash(
                "Your session expired. Please submit the menu item again.",
                "error"
            )
            return redirect(url_for("new_menu_item"))

        errors, values = validate_menu_form(request.form)

        if errors:
            return redirect_with_form("new_menu_item", errors, values)

        database = db.get_db()

        try:
            with database:
                database.execute(
                    """
                    INSERT INTO menu_items
                    (name, category, description, price_cents, available)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        values["name"],
                        values["category"],
                        values["description"],
                        values["price_cents"],
                        values["available"],
                    )
                )
        except sqlite3.Error:
            flash(
                "The menu item could not be saved. Please try again.",
                "error"
            )
            return redirect(url_for("new_menu_item"))

        flash("Menu item added successfully.", "success")
        clear_form_stash("new_menu_item")
        return redirect(url_for("menu_admin"))

    defaults = {
        "name": "",
        "category": "",
        "description": "",
        "price": "",
        "available": 1,
    }
    errors, values = load_form_context(
        "new_menu_item", defaults=defaults
    )

    return render_template(
        "menu_form.html",
        heading="Add New Menu Item",
        submit_label="Save Menu Item",
        action=url_for("new_menu_item"),
        item=None,
        errors=errors,
        values=values,
    )


@app.route("/admin/menu/<int:item_id>/edit", methods=["GET", "POST"])
@login_required
@staff_required
def edit_menu_item(item_id):
    database = db.get_db()

    item = database.execute(
        """
        SELECT id, name, category, description, price_cents, available
        FROM menu_items
        WHERE id = ?
        """,
        (item_id,)
    ).fetchone()

    if item is None:
        abort(404)

    if request.method == "POST":
        if not csrf_ok():
            flash(
                "Your session expired. Please submit your changes again.",
                "error"
            )
            return redirect(url_for("edit_menu_item", item_id=item_id))

        errors, values = validate_menu_form(request.form)

        if errors:
            return redirect_with_form(
                "edit_menu_item", errors, values, item_id=item_id
            )

        try:
            with database:
                database.execute(
                    """
                    UPDATE menu_items
                    SET name = ?, category = ?, description = ?,
                        price_cents = ?, available = ?
                    WHERE id = ?
                    """,
                    (
                        values["name"],
                        values["category"],
                        values["description"],
                        values["price_cents"],
                        values["available"],
                        item_id,
                    )
                )
        except sqlite3.Error:
            flash(
                "The menu item could not be updated. Please try again.",
                "error"
            )
            return redirect(url_for("edit_menu_item", item_id=item_id))

        flash("Menu item updated successfully.", "success")
        clear_form_stash("edit_menu_item")
        return redirect(url_for("menu_admin"))

    defaults = {
        "name": item["name"],
        "category": item["category"],
        "description": item["description"] or "",
        "price": f"{item['price_cents'] / 100:.2f}",
        "available": item["available"],
    }
    errors, values = load_form_context(
        "edit_menu_item", defaults=defaults
    )

    return render_template(
        "menu_form.html",
        heading=f"Edit Menu Item: {item['name']}",
        submit_label="Save Changes",
        action=url_for("edit_menu_item", item_id=item_id),
        item=item,
        errors=errors,
        values=values,
    )


@app.route("/admin/menu/<int:item_id>/availability", methods=["POST"])
@login_required
@staff_required
def toggle_menu_availability(item_id):
    database = db.get_db()

    if not csrf_ok():
        flash(
            "Your session expired. Availability was not changed.",
            "error"
        )
        return redirect(url_for("menu_admin"))

    item = database.execute(
        "SELECT id, name, available FROM menu_items WHERE id = ?",
        (item_id,)
    ).fetchone()

    if item is None:
        abort(404)

    new_availability = 0 if item["available"] else 1

    try:
        with database:
            database.execute(
                "UPDATE menu_items SET available = ? WHERE id = ?",
                (new_availability, item_id)
            )
    except sqlite3.Error:
        flash(
            "Availability could not be changed. Please try again.",
            "error"
        )
        return redirect(url_for("menu_admin"))

    if new_availability:
        flash(f"{item['name']} is available again.", "success")
    else:
        flash(
            f"{item['name']} was marked sold out and can no longer "
            "be ordered.",
            "warning"
        )

    return redirect(url_for("menu_admin"))


@app.route("/admin/menu/<int:item_id>/delete", methods=["GET", "POST"])
@login_required
@staff_required
def delete_menu_item(item_id):
    database = db.get_db()

    item = database.execute(
        """
        SELECT id, name, category, price_cents, available
        FROM menu_items
        WHERE id = ?
        """,
        (item_id,)
    ).fetchone()

    if item is None:
        abort(404)

    references = database.execute(
        "SELECT COUNT(*) AS total FROM order_items WHERE menu_item_id = ?",
        (item_id,)
    ).fetchone()["total"]

    if request.method == "POST":
        if not csrf_ok():
            flash(
                "Your session expired. The menu item was not deleted.",
                "error"
            )
            return redirect(url_for("menu_admin"))

        if references:
            flash(
                f"{item['name']} cannot be deleted because it appears in "
                "existing orders. Mark it unavailable instead to keep the "
                "order history intact.",
                "warning"
            )
            return redirect(url_for("menu_admin"))

        try:
            with database:
                database.execute(
                    "DELETE FROM menu_items WHERE id = ?",
                    (item_id,)
                )
        except sqlite3.Error:
            flash(
                "The menu item could not be deleted. Please try again.",
                "error"
            )
            return redirect(url_for("menu_admin"))

        flash("Menu item deleted successfully.", "success")
        clear_form_stash("delete_menu_item")
        return redirect(url_for("menu_admin"))

    return render_template(
        "menu_delete.html",
        item=item,
        references=references,
    )


# ---------------------------------------------------------------------------
# Error pages
# ---------------------------------------------------------------------------

@app.errorhandler(403)
def forbidden(error):
    return render_template("403.html"), 403


@app.errorhandler(405)
def method_not_allowed(error):
    return render_template("405.html"), 405


@app.errorhandler(404)
def page_not_found(error):
    return render_template("404.html"), 404


@app.errorhandler(500)
def server_error(error):
    return render_template("404.html", server_error=True), 500


# Run application
if __name__ == "__main__":
    app.run(debug=True)
