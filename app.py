
import os
import db

from flask import (
    Flask,
    render_template,
    abort,
    request,
    redirect,
    url_for
)

# Initialize Flask application
app = Flask(__name__)

# SQLite database configuration
app.config["DATABASE"] = os.path.join(
    app.instance_path, "cafe.sqlite"
)

# Create instance folder
os.makedirs(app.instance_path, exist_ok=True)

# Register database helper
db.init_app(app)


# Sample menu data for the existing order form
MENU_ITEMS = [
    {
        "id": 1,
        "name": "Café con Leche",
        "category": "Coffee",
        "price_cents": 350,
        "description": "Espresso blended with steamed milk."
    },
    {
        "id": 2,
        "name": "Cortadito",
        "category": "Coffee",
        "price_cents": 250,
        "description": "Cuban espresso with a small amount of steamed milk."
    },
    {
        "id": 3,
        "name": "Cuban Espresso",
        "category": "Coffee",
        "price_cents": 200,
        "description": "Strong Cuban espresso with sweet crema."
    },
    {
        "id": 4,
        "name": "Guava Pastry",
        "category": "Pastry",
        "price_cents": 300,
        "description": "Flaky pastry filled with sweet guava."
    },
    {
        "id": 5,
        "name": "Croqueta",
        "category": "Snack",
        "price_cents": 250,
        "description": "Traditional Cuban croquette."
    },
    {
        "id": 6,
        "name": "Cuban Sandwich",
        "category": "Food",
        "price_cents": 850,
        "description": "Ham, roasted pork, Swiss cheese, pickles, and mustard."
    }
]

     
# Home page
@app.route("/")
def home():
    return render_template("index.html")


# Main menu - read from SQLite
@app.route("/menu")
def menu():
    database = db.get_db()

    items = database.execute(
        """
        SELECT id, name, category, description,
               price_cents, available
        FROM menu_items
        WHERE available = 1
        ORDER BY name
        """
    ).fetchall()

    return render_template("menu.html", items=items)


# Menu item detail - read from SQLite
@app.route("/menu/<int:item_id>")
def item_detail(item_id):
    database = db.get_db()

    item = database.execute(
        "SELECT * FROM menu_items WHERE id = ?",
        (item_id,)
    ).fetchone()

    if item is None:
        abort(404)

    return render_template("item_detail.html", item=item)


# New order form
@app.route("/order/new")
def new_order():
    return render_template(
        "order_new.html",
        items=MENU_ITEMS
    )


# Kitchen board - read real orders from SQLite
@app.route("/kitchen")
def kitchen():
    database = db.get_db()

    orders = database.execute("""
        SELECT
            orders.id,
            orders.customer_name AS customer,
            orders.status,
            orders.notes,
            GROUP_CONCAT(
                menu_items.name || ' x' || order_items.quantity,
                ', '
            ) AS items
        FROM orders
        LEFT JOIN order_items
            ON orders.id = order_items.order_id
        LEFT JOIN menu_items
            ON order_items.menu_item_id = menu_items.id
        GROUP BY orders.id
        ORDER BY orders.created_at DESC
    """).fetchall()

    return render_template("kitchen.html", orders=orders)


@app.route("/orders")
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
                menu_items.name || ' x' || order_items.quantity,
                ', '
            ) AS items
        FROM orders
        LEFT JOIN order_items
            ON orders.id = order_items.order_id
        LEFT JOIN menu_items
            ON order_items.menu_item_id = menu_items.id
        GROUP BY orders.id
        ORDER BY orders.created_at DESC
    """).fetchall()

    return render_template("orders.html", orders=orders)
    


# Add new menu item
@app.route("/admin/menu/new", methods=["GET", "POST"])
def new_menu_item():

    if request.method == "POST":

        # Read form information
        name = request.form.get("name", "").strip()
        category = request.form.get("category", "").strip()
        description = request.form.get("description", "").strip()
        price = request.form.get("price", "").strip()

        available = 1 if request.form.get("available") else 0

        # Validate menu item name
        if not name:
            return render_template(
                "menu_new.html",
                error="Menu item name is required."
            ), 400

        # Convert dollars into cents
        try:
            price_cents = round(float(price) * 100)

            if price_cents < 0:
                raise ValueError

        except ValueError:
            return render_template(
                "menu_new.html",
                error="Please enter a valid non-negative price."
            ), 400

        # Connect to SQLite
        database = db.get_db()

        # Insert new record using placeholders
        database.execute(
            """
            INSERT INTO menu_items
            (name, category, description, price_cents, available)
            VALUES (?, ?, ?, ?, ?)
            """,
            (name, category, description, price_cents, available)
        )

        # Save changes
        database.commit()

        # Redirect to menu
        return redirect(url_for("menu"))

    # Display empty form
    return render_template("menu_new.html")


# Custom 404 error page
@app.errorhandler(404)
def page_not_found(error):
    return render_template("404.html"), 404


# Run application
if __name__ == "__main__":
    app.run(debug=True)
