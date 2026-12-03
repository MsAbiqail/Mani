import uuid
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from mani_app.app import app
from mani_app.database import SessionLocal
from mani_app.models import Account, User
from mani_app.verification import get_verification_sender

client = TestClient(app)
sent_verification_codes = {}
sent_verification_channels = {}


async def capture_verification_code(contact, channel, code):
    sent_verification_codes[contact] = code
    sent_verification_channels[contact] = channel


app.dependency_overrides[get_verification_sender] = lambda: capture_verification_code


def register_and_login(email, full_name):
    registration = client.post(
        "/api/auth/register",
        json={"email": email, "password": "StrongPass123!", "full_name": full_name},
    )
    assert registration.status_code == 201
    code = sent_verification_codes.pop(email)
    verified = client.post(
        "/api/auth/verify",
        json={"email": email, "code": code},
    )
    assert verified.status_code == 200
    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPass123!"},
    )
    assert login.status_code == 200
    return login


def test_register_and_login_flow():
    email = f"user-{uuid.uuid4().hex}@example.com"
    first = client.post(
        "/api/auth/register",
        json={"email": email, "password": "StrongPass123!", "full_name": "Test User"},
    )
    assert first.status_code == 201
    assert first.json()["status"] == "pending_verification"
    assert "code" not in first.json()
    assert sent_verification_channels[email] == "email"

    unverified_login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPass123!"},
    )
    assert unverified_login.status_code == 403

    code = sent_verification_codes.pop(email)
    invalid_code = client.post(
        "/api/auth/verify",
        json={"email": email, "code": "000000" if code != "000000" else "000001"},
    )
    assert invalid_code.status_code == 400
    verified = client.post(
        "/api/auth/verify",
        json={"email": email, "code": code},
    )
    assert verified.status_code == 200
    assert verified.json()["status"] == "verified"
    code_reuse = client.post(
        "/api/auth/verify",
        json={"email": email, "code": code},
    )
    assert code_reuse.status_code == 400

    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPass123!"},
    )
    assert login.status_code == 200
    assert "access_token" in login.json()


def test_phone_signup_verifies_and_logs_in_with_phone():
    phone = f"+2547{uuid.uuid4().int % 100000000:08d}"
    formatted_phone = f"+254 {phone[4:7]} {phone[7:]}"
    registration = client.post(
        "/api/auth/register",
        json={
            "phone": formatted_phone,
            "password": "StrongPass123!",
            "full_name": "Phone User",
        },
    )
    assert registration.status_code == 201
    assert registration.json()["phone"] == phone
    assert registration.json()["email"] is None
    assert sent_verification_channels[phone] == "phone"

    unverified_login = client.post(
        "/api/auth/login",
        json={"phone": phone, "password": "StrongPass123!"},
    )
    assert unverified_login.status_code == 403

    verification = client.post(
        "/api/auth/verify",
        json={"phone": phone, "code": sent_verification_codes.pop(phone)},
    )
    assert verification.status_code == 200
    login = client.post(
        "/api/auth/login",
        json={"phone": phone, "password": "StrongPass123!"},
    )
    assert login.status_code == 200
    profile = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    )
    assert profile.json()["phone"] == phone


def test_phone_signup_requires_international_number_format():
    response = client.post(
        "/api/auth/register",
        json={
            "phone": "0712345678",
            "password": "StrongPass123!",
            "full_name": "Invalid Phone",
        },
    )
    assert response.status_code == 422


def test_expired_signup_code_is_rejected():
    email = f"expired-{uuid.uuid4().hex}@example.com"
    registration = client.post(
        "/api/auth/register",
        json={"email": email, "password": "StrongPass123!", "full_name": "Expired Code"},
    )
    assert registration.status_code == 201
    code = sent_verification_codes.pop(email)

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email).one()
        user.verification_expires_at = datetime.utcnow() - timedelta(seconds=1)
        db.commit()
    finally:
        db.close()

    response = client.post(
        "/api/auth/verify",
        json={"email": email, "code": code},
    )
    assert response.status_code == 400


def test_delete_transaction():
    email = f"delete-user-{uuid.uuid4().hex}@example.com"
    login = register_and_login(email, "Delete User")
    token = login.json()["access_token"]

    create = client.post(
        "/api/transactions",
        json={"type": "expense", "category": "Food", "amount": 2500, "description": "Groceries"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert create.status_code == 200
    tx_id = create.json()["id"]

    delete_response = client.delete(
        f"/api/transactions/{tx_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert delete_response.status_code == 200
    assert delete_response.json()["status"] == "deleted"

    list_response = client.get(
        "/api/transactions",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert list_response.status_code == 200
    assert list_response.json() == []


def test_dashboard_uses_calendar_months():
    email = f"dashboard-user-{uuid.uuid4().hex}@example.com"
    login = register_and_login(email, "Dashboard User")
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    now = datetime.utcnow()
    previous_month = (now.replace(day=1) - timedelta(days=1)).isoformat()
    for payload in (
        {"type": "income", "category": "Salary", "amount": 50000, "transaction_date": now.isoformat()},
        {"type": "expense", "category": "Food", "amount": 10000, "transaction_date": now.isoformat()},
        {"type": "expense", "category": "Food", "amount": 5000, "transaction_date": previous_month},
    ):
        response = client.post("/api/transactions", json=payload, headers=headers)
        assert response.status_code == 200

    response = client.get("/api/dashboard", headers=headers)

    assert response.status_code == 200
    data = response.json()
    assert float(data["monthly_summary"]["income"]) == 50000
    assert float(data["monthly_summary"]["expenses"]) == 10000
    assert float(data["monthly_summary"]["net_cash_flow"]) == 40000
    assert float(data["month_comparison"]["previous_expenses"]) == 5000
    assert float(data["month_comparison"]["expenses_change_percent"]) == 100
    assert data["available_to_spend"]["amount"] is None


def test_goal_progress_can_be_created_and_updated():
    email = f"goal-user-{uuid.uuid4().hex}@example.com"
    login = register_and_login(email, "Goal User")
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    created = client.post(
        "/api/goals",
        json={"name": "Emergency fund", "target_amount": "10000", "current_amount": "2500"},
        headers=headers,
    )
    assert created.status_code == 200
    goal_id = created.json()["id"]

    updated = client.patch(
        f"/api/goals/{goal_id}",
        json={"current_amount": "7500"},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["current_amount"] == "7500.00"
    assert updated.json()["progress"] == "75.00"
    assert updated.json()["completed"] is False

    completed = client.patch(
        f"/api/goals/{goal_id}",
        json={"current_amount": "10000"},
        headers=headers,
    )
    assert completed.status_code == 200
    assert completed.json()["completed"] is True

    contribution = client.post(
        f"/api/goals/{goal_id}/contributions",
        json={"amount": "1500"},
        headers=headers,
    )
    assert contribution.status_code == 200
    assert contribution.json()["current_amount"] == "11500.00"
    assert contribution.json()["progress"] == "100.00"
    assert contribution.json()["completed"] is True

    listed_goal = client.get("/api/goals", headers=headers).json()[0]
    assert listed_goal["current_amount"] == "11500.00"
    assert listed_goal["progress"] == "100.00"
    dashboard_goal = client.get("/api/dashboard", headers=headers).json()["savings_goals"][0]
    assert dashboard_goal["current_amount"] == 11500
    assert dashboard_goal["progress"] == 100
    assert dashboard_goal["completed"] is True


def test_budget_progress_uses_recorded_expense_transactions():
    email = f"budget-user-{uuid.uuid4().hex}@example.com"
    login = register_and_login(email, "Budget User")
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    created = client.post(
        "/api/budgets",
        json={"category": "Food", "limit_amount": "2000"},
        headers=headers,
    )
    assert created.status_code == 200
    expense = client.post(
        "/api/transactions",
        json={"type": "expense", "category": "Food", "amount": "750"},
        headers=headers,
    )
    assert expense.status_code == 200

    budgets = client.get("/api/budgets", headers=headers)

    assert budgets.status_code == 200
    assert budgets.json()[0]["spent"] == "750.00"
    assert budgets.json()[0]["percent_used"] == "37.50"


def test_annual_budget_persists_reminders_and_notifies_at_threshold():
    email = f"annual-budget-{uuid.uuid4().hex}@example.com"
    login = register_and_login(email, "Annual Budget User")
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    created = client.post(
        "/api/budgets",
        json={
            "category": "Travel",
            "limit_amount": "5000",
            "period_type": "annual",
            "warning_threshold": 80,
            "reminder_days": [14, 7, 3, 1, 0],
        },
        headers=headers,
    )
    assert created.status_code == 200
    expense = client.post(
        "/api/transactions",
        json={"type": "expense", "category": "Travel", "amount": "4200"},
        headers=headers,
    )
    assert expense.status_code == 200

    budgets = client.get("/api/budgets", headers=headers)
    notifications = client.get("/api/notifications", headers=headers)

    assert budgets.status_code == 200
    annual_budget = budgets.json()[0]
    assert annual_budget["period_type"] == "annual"
    assert annual_budget["period_label"] == str(datetime.utcnow().year)
    assert annual_budget["reminder_days"] == [14, 7, 3, 1, 0]
    assert annual_budget["spent"] == "4200.00"

    updated = client.patch(
        f"/api/budgets/{created.json()['id']}",
        json={
            "limit_amount": "6000",
            "period_type": "monthly",
            "reminder_days": [7, 1],
        },
        headers=headers,
    )
    assert updated.status_code == 200
    monthly_budget = client.get("/api/budgets", headers=headers).json()[0]
    assert monthly_budget["period_type"] == "monthly"
    assert monthly_budget["limit_amount"] == "6000.00"
    assert monthly_budget["reminder_days"] == [7, 1]

    assert notifications.status_code == 200
    assert any(
        item["title"] == "Travel budget is nearly used"
        for item in notifications.json()
    )


def test_budget_requires_at_least_one_supported_reminder():
    email = f"reminder-validation-{uuid.uuid4().hex}@example.com"
    login = register_and_login(email, "Reminder User")
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    response = client.post(
        "/api/budgets",
        json={"category": "Food", "limit_amount": "1000", "reminder_days": []},
        headers=headers,
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Choose between one and five budget reminders"


def test_selected_budget_reminder_appears_on_its_reminder_date(monkeypatch):
    email = f"budget-reminder-{uuid.uuid4().hex}@example.com"
    login = register_and_login(email, "Reminder User")
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    created = client.post(
        "/api/budgets",
        json={"category": "Utilities", "limit_amount": "3000", "reminder_days": [3]},
        headers=headers,
    )
    assert created.status_code == 200

    def period_ending_in_three_days(period_type, now):
        start = datetime(now.year, now.month, 1)
        end = datetime.combine(now.date() + timedelta(days=3), datetime.min.time())
        return start, end

    monkeypatch.setattr("mani_app.app.get_budget_period_bounds", period_ending_in_three_days)
    notifications = client.get("/api/notifications", headers=headers)

    assert notifications.status_code == 200
    assert any(
        item["title"] == "Utilities budget ends in 3 days"
        for item in notifications.json()
    )


def test_accounts_transfer_and_bill_payment_flow():
    email = f"phase-four-{uuid.uuid4().hex}@example.com"
    login = register_and_login(email, "Phase Four User")
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    cash = client.post(
        "/api/accounts",
        json={"name": "Cash", "type": "cash", "opening_balance": "5000"},
        headers=headers,
    )
    mpesa = client.post(
        "/api/accounts",
        json={"name": "M-Pesa", "type": "mpesa", "opening_balance": "1000"},
        headers=headers,
    )
    assert cash.status_code == 201
    assert mpesa.status_code == 201

    transfer = client.post(
        "/api/transfers",
        json={
            "from_account_id": cash.json()["id"],
            "to_account_id": mpesa.json()["id"],
            "amount": "750",
        },
        headers=headers,
    )
    assert transfer.status_code == 200

    accounts = client.get("/api/accounts", headers=headers).json()
    balances = {account["name"]: float(account["balance"]) for account in accounts}
    assert balances["Cash"] == 4250
    assert balances["M-Pesa"] == 1750
    db = SessionLocal()
    try:
        owner = db.query(User).filter(User.email == email).one()
        stored_account = db.query(Account).filter(
            Account.user_id == owner.id,
            Account.id == cash.json()["id"],
        ).one()
        assert stored_account.name == "Cash"
        assert str(stored_account.opening_balance) == "5000.00"
    finally:
        db.close()

    bill = client.post(
        "/api/bills",
        json={
            "name": "Internet",
            "amount": "1200",
            "due_date": (datetime.utcnow() + timedelta(days=7)).isoformat(),
            "category": "Utilities",
            "recurrence": "monthly",
            "account_id": mpesa.json()["id"],
        },
        headers=headers,
    )
    assert bill.status_code == 201

    initiated = client.post(
        f"/api/bills/{bill.json()['id']}/pay",
        json={"provider": "mpesa"},
        headers=headers,
    )
    assert initiated.status_code == 200
    assert initiated.json()["status"] == "pending"
    repeated_initiation = client.post(
        f"/api/bills/{bill.json()['id']}/pay",
        json={"provider": "mpesa"},
        headers=headers,
    )
    assert repeated_initiation.json()["payment_id"] == initiated.json()["payment_id"]

    confirmed = client.post(
        f"/api/payments/{initiated.json()['payment_id']}/confirm",
        headers=headers,
    )
    duplicate = client.post(
        f"/api/payments/{initiated.json()['payment_id']}/confirm",
        headers=headers,
    )
    assert confirmed.json()["status"] == "confirmed"
    assert duplicate.json()["duplicate"] is True
    transactions = client.get("/api/transactions", headers=headers).json()
    bill_expenses = [
        tx for tx in transactions
        if tx["description"] == "Bill payment: Internet"
    ]
    assert len(bill_expenses) == 1
    assert bill_expenses[0]["type"] == "expense"
    assert bill_expenses[0]["amount"] == "1200.00"
    report = client.get("/api/reports", headers=headers).json()
    assert report["monthly_cash_flow"]["total_outflow"] == "1200.00"

    bills = client.get("/api/bills", headers=headers).json()
    assert any(item["name"] == "Internet" and item["status"] == "paid" for item in bills)
    next_occurrence = next(item for item in bills if item["name"] == "Internet" and item["status"] == "pending")
    marked = client.patch(
        f"/api/bills/{next_occurrence['id']}/mark-paid",
        headers=headers,
    )
    assert marked.status_code == 200
    assert marked.json()["expense_recorded"] is True
    assert client.patch(
        f"/api/bills/{next_occurrence['id']}/mark-paid",
        headers=headers,
    ).status_code == 409
    report_after_manual_payment = client.get("/api/reports", headers=headers).json()
    assert report_after_manual_payment["monthly_cash_flow"]["total_outflow"] == "2400.00"


def test_ai_forecast_insights_and_notification_preferences():
    email = f"phase-eight-{uuid.uuid4().hex}@example.com"
    login = register_and_login(email, "Phase Eight User")
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    forecast = client.get("/api/ai/forecast", headers=headers)
    insights = client.get("/api/ai/insights", headers=headers)
    assert forecast.status_code == 200
    assert forecast.json()["guarantee"] is False
    assert insights.status_code == 200
    assert insights.json()

    updated = client.put(
        "/api/settings/notifications",
        json={
            "upcoming_bills": False,
            "budget_thresholds": True,
            "savings_milestones": False,
            "ai_recommendations": True,
        },
        headers=headers,
    )
    assert updated.status_code == 200
    preferences = client.get("/api/settings/notifications", headers=headers)
    assert preferences.status_code == 200
    assert preferences.json()["upcoming_bills"] is False


def test_transaction_accepts_custom_frequency_with_description():
    email = f"custom-frequency-{uuid.uuid4().hex}@example.com"
    login = register_and_login(email, "Frequency User")
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    incomplete = client.post(
        "/api/transactions",
        json={
            "type": "expense",
            "category": "Transport",
            "amount": "250",
            "recurring_rule": "custom",
        },
        headers=headers,
    )
    assert incomplete.status_code == 400

    created = client.post(
        "/api/transactions",
        json={
            "type": "expense",
            "category": "Transport",
            "amount": "250",
            "recurring_rule": "custom",
            "recurring_frequency_details": "Every 2 weeks",
        },
        headers=headers,
    )
    assert created.status_code == 200
    transaction = client.get("/api/transactions", headers=headers).json()[0]
    assert transaction["recurring_rule"] == "custom"
    assert transaction["recurring_frequency_details"] == "Every 2 weeks"


def test_receipt_upload_review_and_export_routes():
    email = f"receipt-{uuid.uuid4().hex}@example.com"
    login = register_and_login(email, "Receipt User")
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    png = (
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4"
        "z8DwHwAF/wJ/l5eKAAAAAElFTkSuQmCC"
    )
    upload = client.post(
        "/api/receipts/upload",
        files={"file": ("receipt.png", __import__("base64").b64decode(png), "image/png")},
        headers=headers,
    )
    assert upload.status_code == 201
    receipt_id = upload.json()["id"]

    approved = client.post(
        f"/api/receipts/{receipt_id}/approve",
        json={
            "merchant_name": "Test Merchant",
            "total_amount": "1250",
            "tax_amount": "0",
            "category": "Shopping",
            "account_id": None,
            "description": "Reviewed receipt",
        },
        headers=headers,
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    pdf = client.get(f"/api/receipts/{receipt_id}/pdf", headers=headers)
    assert pdf.status_code == 200
    assert pdf.headers["content-type"].startswith("application/pdf")

    csv_report = client.get("/api/reports/export/csv", headers=headers)
    xlsx_report = client.get("/api/reports/export/xlsx", headers=headers)
    pdf_report = client.get("/api/reports/export/pdf", headers=headers)
    assert csv_report.status_code == 200
    assert "Reviewed receipt" in csv_report.text
    assert xlsx_report.status_code == 200
    assert xlsx_report.content.startswith(b"PK")
    assert pdf_report.status_code == 200
    assert pdf_report.content.startswith(b"%PDF")
    client.cookies.clear()
    unauthenticated_csv = client.get("/api/reports/export/csv")
    assert unauthenticated_csv.status_code == 401


def test_debt_repayment_affordability_scenario_and_privacy_export():
    email = f"domains-{uuid.uuid4().hex}@example.com"
    login = register_and_login(email, "Domain User")
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    account = client.post(
        "/api/accounts",
        json={"name": "Main", "type": "bank", "opening_balance": "50000"},
        headers=headers,
    )
    assert account.status_code == 201

    debt = client.post(
        "/api/debt",
        json={
            "name": "Mobile loan",
            "debt_type": "mobile",
            "original_principal": "10000",
            "outstanding_principal": "10000",
            "interest_rate": 12,
            "interest_method": "reducing",
            "repayment_frequency": "monthly",
            "minimum_repayment": "1000",
        },
        headers=headers,
    )
    assert debt.status_code == 201

    repayment = client.post(
        f"/api/debt/{debt.json()['id']}/repayments",
        json={"principal_amount": "2000", "interest_amount": "100", "fee_amount": "50"},
        headers=headers,
    )
    assert repayment.status_code == 200
    assert repayment.json()["outstanding_principal"] == "8000.00"

    affordability = client.post(
        "/api/intelligence/affordability",
        json={"purchase_amount": "5000", "purchase_description": "Laptop"},
        headers=headers,
    )
    assert affordability.status_code == 200
    assert affordability.json()["purchase_amount"] == "5000.00"
    assert affordability.json()["guarantee"] is False

    scenario = client.post(
        "/api/intelligence/scenarios",
        json={"income_change": "-5000", "expense_change": "2000", "new_monthly_commitments": "1000", "additional_savings": "500"},
        headers=headers,
    )
    assert scenario.status_code == 200
    assert scenario.json()["guarantee"] is False

    exported = client.get("/api/privacy/export", headers=headers)
    assert exported.status_code == 200
    assert exported.headers["content-disposition"].startswith("attachment")
