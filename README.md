
# Café Calle Ocho
### Flask Café Ordering and Kitchen Management System

Café Calle Ocho is a web application developed for a Cuban-inspired café. It allows customers to browse the menu, place orders, and track their order status while staff manage menu items and kitchen operations.

Built with Python, Flask, SQLite, Jinja2, and Pico CSS as part of EGN 475 – Software Prototyping at Atlantis University.

## Live Application

**Website:** https://acharya.pythonanywhere.com/

**GitHub Repository:** https://github.com/krishnaacharya-dot/egn475-cafe-acharya

The application is hosted on PythonAnywhere and is publicly accessible.

## Target Users

**Customers**
- Browse available menu items.
- Search and filter the café menu.
- Register and log in.
- Order multiple items with quantities.
- Track personal orders and their statuses.

**Staff**
- View and manage kitchen orders.
- Update order statuses.
- Add and edit menu items.
- Mark items available or sold out.
- View order history.

## Main Features

### Authentication
- Customer registration and login
- Password hashing using Werkzeug
- Customer and staff roles
- Flask session management
- Protected routes and role-based navigation

### Menu Management
- SQLite-backed café menu
- Category filtering and keyword search
- Menu item creation and editing
- Availability management
- Safe deletion of unreferenced items

### Customer Ordering
- Multi-item order placement
- Quantity validation
- Accurate price calculation
- SQLite order persistence
- Order confirmation
- Customer-specific order history

### Kitchen Workflow

Orders move through four stages:

**Received → Preparing → Ready → Picked Up**

Staff update orders through protected actions, while customers can view their own order statuses.

### Security and Validation
- Server-side input validation
- Parameterized SQLite queries
- CSRF protection
- Post/Redirect/Get pattern
- Flash messages
- Custom error pages
- Customer order ownership checks

### Testing
The application includes automated pytest tests covering authentication, ordering, menu management, permissions, validation, edge cases, and regression testing.

## Application Screenshots

### 1. Public Menu

![Café Menu](screenshots/01-menu.png)

### 2. Customer Order Form

![Customer Ordering](screenshots/02-order-form.png)

### 3. Kitchen Dashboard

![Kitchen Dashboard](screenshots/03-kitchen-dashboard.png)

### 4. Staff Menu Administration

![Menu Administration](screenshots/04-menu-admin.png)

## Technology Stack

| Component | Technology |
|---|---|
| Backend | Python, Flask |
| Database | SQLite |
| Templates | Jinja2 |
| Styling | Pico CSS, custom CSS |
| Authentication | Flask sessions, Werkzeug |
| Testing | pytest |
| Hosting | PythonAnywhere |
| Version Control | Git and GitHub |

## Run Locally

### 1. Clone the repository

```bash
git clone https://github.com/krishnaacharya-dot/egn475-cafe-acharya.git
cd egn475-cafe-acharya
```

### 2. Create a virtual environment

```bash
python -m venv .venv
```

Activate on Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Activate on Linux or macOS:

```bash
source .venv/bin/activate
```

### 3. Install dependencies

```bash
python -m pip install -r requirements.txt
```

### 4. Initialize the database

For a fresh local installation:

```bash
flask --app app init-db
```

Follow the prompts to create a staff account and password.

**Warning:** Do not rerun `init-db` on an existing database containing records you wish to preserve.

### 5. Run the application

```bash
flask --app app run --debug
```

Open:

http://127.0.0.1:5000/

### 6. Run automated tests

```bash
python -m pytest -v
```

Tests use isolated databases and do not require the production SQLite database.

## Demo Accounts

The application supports two roles:

**Customer:** Register a new customer account through the website's Register page.

**Staff:** Create a staff account during fresh database initialization using the Flask CLI.

Use demonstration-only passwords when preparing accounts for testing. Real staff credentials and passwords are not stored in this repository.

## Deployment

The application is hosted on PythonAnywhere:

https://acharya.pythonanywhere.com/

The deployment uses:
- Python virtual environment
- WSGI application configuration
- Environment-based Flask secret key
- Absolute SQLite database path
- Flask instance directory
- Static file configuration

The public homepage and menu are accessible through the live website.

## GitHub Copilot and AI Usage

GitHub Copilot and other AI assistance supported the development of Flask routes, database queries, HTML templates, CSS, and automated tests.

Generated code was reviewed and tested before being accepted.

During development, automated testing and debugging helped identify problems involving form validation, session handling, template expressions, and input security.

The developer remained responsible for checking functionality and making implementation decisions.

## Known Limitations

- No online payment integration.
- Customers must manually check for order-status updates.
- No automatic SMS or email notifications.
- SQLite is suitable for this prototype but would require reconsideration for larger-scale deployment.

## Future Improvements

Potential improvements include:
- Real-time order status notifications
- Improved mobile ordering interactions
- Email notifications for completed orders
- Advanced inventory tracking
- Additional usability testing

## Project Development

The application was developed incrementally through EGN 475:

- Early weeks: Wireframes and initial Flask prototype
- Week 4: SQLite database and user feedback
- Week 5: CRUD, validation, and ordering workflow
- Week 6: Authentication, authorization, and usability
- Week 7: Automated testing and bug fixes
- Week 8: Final features, deployment, and prototype release

**Final Prototype Version:** v1.0

## Author

**Krishna Acharya**  
Atlantis University  
EGN 475 – Software Prototyping

**Live Application:** https://acharya.pythonanywhere.com/

**Source Code:** https://github.com/krishnaacharya-dot/egn475-cafe-acharya
