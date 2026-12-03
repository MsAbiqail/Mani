from datetime import datetime, timedelta
from decimal import Decimal

from mani_app.auth import hash_password
from mani_app.database import SessionLocal
from mani_app.models import (
    Account,
    Bill,
    Budget,
    SavingsGoal,
    Transaction,
    User,
)


DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "DemoPass123!"


def seed_demo():
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == DEMO_EMAIL).first()
        if user is None:
            user = User(
                email=DEMO_EMAIL,
                password_hash=hash_password(DEMO_PASSWORD),
                full_name="Amina Wanjiku",
                role="user",
                email_verified=True,
            )
            db.add(user)
            db.commit()
            db.refresh(user)

        db.query(Transaction).filter(Transaction.user_id == user.id).delete()
        db.query(Bill).filter(Bill.user_id == user.id).delete()
        db.query(Budget).filter(Budget.user_id == user.id).delete()
        db.query(SavingsGoal).filter(SavingsGoal.user_id == user.id).delete()
        db.query(Account).filter(Account.user_id == user.id).delete()
        db.commit()

        now = datetime.utcnow()
        current_month = now.replace(day=1, hour=9, minute=0, second=0, microsecond=0)
        previous_month = (current_month - timedelta(days=1)).replace(day=1)

        accounts = [
            Account(user_id=user.id, name="M-Pesa", type="mpesa", opening_balance=Decimal("18500"), currency="KES"),
            Account(user_id=user.id, name="KCB Bank", type="bank", opening_balance=Decimal("62000"), currency="KES"),
            Account(user_id=user.id, name="Emergency Savings", type="savings", opening_balance=Decimal("75000"), currency="KES"),
            Account(user_id=user.id, name="Cash Wallet", type="cash", opening_balance=Decimal("4200"), currency="KES"),
        ]
        db.add_all(accounts)
        db.flush()

        account_by_name = {account.name: account for account in accounts}
        mpesa = account_by_name["M-Pesa"]
        bank = account_by_name["KCB Bank"]
        savings = account_by_name["Emergency Savings"]

        transactions = [
            Transaction(user_id=user.id, type="income", category="Salary", amount=Decimal("95000"), currency="KES",
                        description="Monthly salary", account_id=bank.id, transaction_date=current_month + timedelta(days=1)),
            Transaction(user_id=user.id, type="income", category="Freelance income", amount=Decimal("24000"), currency="KES",
                        description="Web design project", account_id=mpesa.id, transaction_date=current_month + timedelta(days=8)),
            Transaction(user_id=user.id, type="expense", category="Rent", amount=Decimal("28000"), currency="KES",
                        description="Apartment rent", account_id=bank.id, transaction_date=current_month + timedelta(days=2)),
            Transaction(user_id=user.id, type="expense", category="Food", amount=Decimal("8750"), currency="KES",
                        description="Groceries and dining", account_id=mpesa.id, transaction_date=current_month + timedelta(days=4)),
            Transaction(user_id=user.id, type="expense", category="Transport", amount=Decimal("4200"), currency="KES",
                        description="Fuel and matatu fares", account_id=mpesa.id, transaction_date=current_month + timedelta(days=6)),
            Transaction(user_id=user.id, type="expense", category="Utilities", amount=Decimal("3600"), currency="KES",
                        description="Internet and electricity", account_id=bank.id, transaction_date=current_month + timedelta(days=9)),
            Transaction(user_id=user.id, type="expense", category="Shopping", amount=Decimal("6800"), currency="KES",
                        description="Household shopping", account_id=mpesa.id, transaction_date=current_month + timedelta(days=11)),
            Transaction(user_id=user.id, type="expense", category="Subscriptions", amount=Decimal("1850"), currency="KES",
                        description="Streaming subscriptions", account_id=mpesa.id, transaction_date=current_month + timedelta(days=12)),
            Transaction(user_id=user.id, type="expense", category="Healthcare", amount=Decimal("3200"), currency="KES",
                        description="Pharmacy and consultation", account_id=mpesa.id, transaction_date=current_month + timedelta(days=13)),
            Transaction(user_id=user.id, type="income", category="Salary", amount=Decimal("95000"), currency="KES",
                        description="Previous month salary", account_id=bank.id, transaction_date=previous_month + timedelta(days=1)),
            Transaction(user_id=user.id, type="expense", category="Food", amount=Decimal("11200"), currency="KES",
                        description="Previous month groceries", account_id=mpesa.id, transaction_date=previous_month + timedelta(days=5)),
            Transaction(user_id=user.id, type="expense", category="Transport", amount=Decimal("5100"), currency="KES",
                        description="Previous month transport", account_id=mpesa.id, transaction_date=previous_month + timedelta(days=8)),
            Transaction(user_id=user.id, type="expense", category="Rent", amount=Decimal("28000"), currency="KES",
                        description="Previous month rent", account_id=bank.id, transaction_date=previous_month + timedelta(days=2)),
        ]
        db.add_all(transfers := [
            Transaction(user_id=user.id, type="expense", category="Transfer", amount=Decimal("10000"), currency="KES",
                        description="Savings transfer", account_id=bank.id, transaction_date=current_month + timedelta(days=7),
                        transfer_id="demo-transfer-1"),
            Transaction(user_id=user.id, type="income", category="Transfer", amount=Decimal("10000"), currency="KES",
                        description="Savings transfer", account_id=savings.id, transaction_date=current_month + timedelta(days=7),
                        transfer_id="demo-transfer-1"),
        ])
        db.add_all(transactions)

        budgets = [
            Budget(user_id=user.id, category="Food", limit_amount=Decimal("15000"), currency="KES",
                   period_type="monthly", reminder_days="7,3,1", warning_threshold=80),
            Budget(user_id=user.id, category="Transport", limit_amount=Decimal("6000"), currency="KES",
                   period_type="monthly", reminder_days="7,3,1", warning_threshold=80),
            Budget(user_id=user.id, category="Shopping", limit_amount=Decimal("5000"), currency="KES",
                   period_type="monthly", reminder_days="7,3,1", warning_threshold=80),
            Budget(user_id=user.id, category="Utilities", limit_amount=Decimal("6000"), currency="KES",
                   period_type="annual", reminder_days="14,7,3", warning_threshold=85),
        ]
        db.add_all(budgets)

        goals = [
            SavingsGoal(user_id=user.id, name="Emergency Fund", target_amount=Decimal("300000"),
                        current_amount=Decimal("75000"), currency="KES",
                        target_date=now + timedelta(days=365), monthly_contribution_target=Decimal("18750")),
            SavingsGoal(user_id=user.id, name="Buy a Laptop", target_amount=Decimal("180000"),
                        current_amount=Decimal("62000"), currency="KES",
                        target_date=now + timedelta(days=240), monthly_contribution_target=Decimal("15000")),
            SavingsGoal(user_id=user.id, name="Rift Valley Holiday", target_amount=Decimal("60000"),
                        current_amount=Decimal("12500"), currency="KES",
                        target_date=now + timedelta(days=150), monthly_contribution_target=Decimal("5000")),
        ]
        db.add_all(goals)

        bills = [
            Bill(user_id=user.id, name="Safaricom Fibre", amount=Decimal("4200"), currency="KES",
                 category="Utilities", due_date=now + timedelta(days=3), recurrence="monthly",
                 account_id=mpesa.id, status="pending"),
            Bill(user_id=user.id, name="Kenya Power", amount=Decimal("2800"), currency="KES",
                 category="Utilities", due_date=now + timedelta(days=8), recurrence="monthly",
                 account_id=bank.id, status="pending"),
            Bill(user_id=user.id, name="Health Insurance", amount=Decimal("6500"), currency="KES",
                 category="Healthcare", due_date=now + timedelta(days=18), recurrence="monthly",
                 account_id=bank.id, status="pending"),
        ]
        db.add_all(bills)
        db.commit()

        print(f"Seeded demo data for {DEMO_EMAIL}")
        print(f"Password: {DEMO_PASSWORD}")
        print("Created 4 accounts, 15 transactions, 4 budgets, 3 goals and 3 bills.")
    finally:
        db.close()


if __name__ == "__main__":
    seed_demo()
