# Café Calle Ocho — Flask Café Ordering and Kitchen Management System

Café Calle Ocho is a full-stack web application for a Cuban-inspired café in Miami, Florida. Built with Flask, SQLite, Jinja2, and Pico CSS, it supports public menu browsing, authenticated multi-item customer ordering, customer order tracking, a four-stage kitchen fulfillment dashboard, and staff menu administration.

## Live Application

- **PythonAnywhere URL:** Pending deployment on the owner's PythonAnywhere Beginner account (`https://<username>.pythonanywhere.com`).
- **GitHub Repository:** https://github.com/krishnaacharya-dot/egn475-cafe-acharya

## Purpose and Target Users

- **Customers:** Browse available menu items, filter by category or search keyword, register and log in, place multi-item orders with special instructions, and track their own order history and fulfillment status.
- **Café Staff:** Manage active orders on the kitchen dashboard through the four-stage workflow (`Received → Preparing → Ready → Picked Up`), view full order history, and create, edit, toggle availability, or safely delete unreferenced menu items.

## Main Features

- **Customer Registration & Authentication:** Self-service registration and login with `scrypt` password hashing (Werkzeug) and session-based authentication.
- **Role-Based Access Control:** Separate `customer` and `staff` roles enforced server-side with `@login_required` and `@staff_required` decorators and custom 403/404/405 error pages.
- **Menu Browsing & Filtering:** Public `/menu` page loading available items from SQLite with category filtering, keyword search, and graceful empty-state handling.
- **Multi-Item Customer Ordering:** Authenticated customers can order one or more available items with per-item quantities (`1–50`), server-side price lookup from SQLite, atomic single-transaction persistence across `orders` and `order_items`, and Post/Redirect/Get confirmation pages.
- **Customer Order History:** `/my-orders` and `/order/confirmation/<id>` enforce customer ownership in SQL queries and route authorization.
- **Four-Stage Kitchen Workflow:** Staff advance orders through `Received → Preparing → Ready → Picked Up` with strict forward-only transition validation, CSRF protection, and Post/Redirect/Get updates.
- **Staff Menu Administration:** Staff can add, edit, change prices, toggle availability (`Available` / `Sold Out`), and safely delete unreferenced menu items while preserving purchase-time pricing on historical orders.
- **Form Validation & Security:** Server-side validation with field-level error preservation, CSRF tokens on all state-changing POST requests, and escaped Jinja2 output.
- **SQLite Persistence:** Absolute database path (`instance/egn475.sqlite`) with non-destructive startup migration (`db.ensure_schema()`).
- **Responsive Interface:** Styled with Pico CSS and custom responsive rules in `static/style.css` for desktop and mobile viewports.
- **Automated Testing:** Comprehensive `pytest` suite (`tests/`) covering happy paths, edge cases, bug regressions, multi-item ordering, 4-stage workflow, and deployment configuration.

## Screenshots

### 1. Public Menu Page
![Public Menu Page](screenshots/01-menu.png)

### 2. Multi-Item Customer Order Form
![Customer Order Form](screenshots/02-order-form.png)

### 3. Kitchen Dashboard with Status Buttons
![Kitchen Dashboard](screenshots/03-kitchen-dashboard.png)

### 4. Staff Menu Administration
![Staff Menu Administration](screenshots/04-menu-admin.png)

## Local Installation

1. **Clone the repository:**

```bash
git clone https://github.com/krishnaacharya-dot/egn475-cafe-acharya.git
cd egn475-cafe-acharya
```

2. **Create and activate a virtual environment:**

```bash
python -m venv .venv
```

On Windows (PowerShell):

```powershell
.venv\Scripts\Activate.ps1
```

On macOS/Linux:

```bash
source .venv/bin/activate
```

3. **Install dependencies:**

```bash
python -m pip install -r requirements.txt
```

4. **Configure development environment variables (optional for local dev):**

`SECRET_KEY` defaults to `"dev"` locally when unset. For production, always set a strong `SECRET_KEY`.

5. **Initialize the database and create the staff account:**

```bash
flask --app app init-db
```

You will be prompted for the staff username and password (or you may set `CAFE_STAFF_USERNAME` and `CAFE_STAFF_PASSWORD` in your environment before running `init-db`).

6. **Start the Flask development server:**

```bash
flask --app app run --debug
```

Open `http://127.0.0.1:5000/` in your browser.

7. **Run the automated test suite:**

```bash
python -m pytest -v
```

## Demo Accounts

No real passwords or personal credentials are committed to this repository. When setting up a demonstration environment (local or PythonAnywhere), create non-sensitive demo accounts as follows:

- **Staff Demo Account:** Created via `flask --app app init-db` (for example, username `demo_staff` with a demonstration-only password set during initialization).
- **Customer Demo Account:** Register a customer account on `/register` (for example, username `demo_customer` with a demonstration-only password of at least 8 characters).

## AI / Copilot Usage

- AI tools assisted with drafting route handlers, Jinja2 templates, CSS refinements, and `pytest` test cases.
- All generated code was reviewed line by line for security (CSRF validation, parameterized SQLite queries, server-side price lookup, and ownership checks) and adherence to Flask/Pico CSS conventions.
- Running `pytest` and manual bug-bash testing caught real issues that were fixed rather than accepted blindly—such as Jinja2 resolving `errors.items` to `dict.items()` instead of a form error key, stale session validation state persisting across submissions, and `GET /logout` returning a default 405 page instead of a styled error template.

## Known Limitations and Next Steps

- **No Online Payment Integration:** Orders are recorded directly for in-café pickup without a payment gateway.
- **Single-Node SQLite Infrastructure:** Suitable for a small café prototype or course deployment; high-concurrency production traffic would require migrating to PostgreSQL and a multi-worker WSGI setup.
- **No Automated Notifications:** Customers check `/my-orders` for status updates rather than receiving SMS or email alerts.
- **Future Mobile UX Enhancements:** Add live order-total calculation and interactive quantity steppers on the multi-item order page.
