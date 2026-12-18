
PRAGMA foreign_keys = ON;

-- Tables are dropped only when the database is initialized explicitly
-- with `flask init-db`, never by the application's startup migration.
DROP TABLE IF EXISTS order_items;
DROP TABLE IF EXISTS orders;
DROP TABLE IF EXISTS menu_items;
DROP TABLE IF EXISTS users;

-- Users table (reserved for future staff accounts)
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'staff'
);

-- Main menu items table
CREATE TABLE menu_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    price_cents INTEGER NOT NULL,
    available INTEGER NOT NULL DEFAULT 1
);

-- Orders table
-- Status workflow: Received -> Preparing -> Ready
CREATE TABLE orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    customer_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Received',
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id)
);

-- Order items table
-- unit_price_cents preserves purchase-time pricing so later menu price
-- edits never change the totals of already placed orders.
CREATE TABLE order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    menu_item_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 1,
    unit_price_cents INTEGER,
    FOREIGN KEY (order_id) REFERENCES orders(id),
    FOREIGN KEY (menu_item_id) REFERENCES menu_items(id)
);


-- Seed data: six menu items
INSERT INTO menu_items
(name, category, description, price_cents, available)
VALUES
('Cuban Sandwich', 'Sandwiches', 'Traditional Cuban sandwich with roasted pork, ham, Swiss cheese, pickles, and mustard.', 1299, 1),
('Café con Leche', 'Coffee', 'Espresso blended with steamed milk.', 399, 1),
('Guava Pastry', 'Bakery', 'Flaky pastry filled with sweet guava.', 350, 1),
('Chicken Empanada', 'Snacks', 'Savory pastry filled with seasoned chicken.', 450, 1),
('Iced Cuban Coffee', 'Coffee', 'Refreshing iced Cuban espresso.', 499, 1),
('Media Noche Sandwich', 'Sandwiches', 'Traditional Cuban sandwich served on sweet bread.', 1099, 1);


-- Seed data: three sample orders using the final workflow statuses
INSERT INTO orders (customer_name, status, notes)
VALUES
    ('Maria Lopez', 'Received', 'Extra napkins'),
    ('Carlos Rivera', 'Preparing', 'No onions'),
    ('Sofia Martinez', 'Ready', 'Takeout order');

-- Seed order details with purchase-time prices
INSERT INTO order_items (order_id, menu_item_id, quantity, unit_price_cents)
VALUES
    (1, 1, 1, 1299),
    (1, 2, 1, 399),
    (2, 4, 2, 450),
    (3, 3, 2, 350);
