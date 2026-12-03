from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal
from typing import Awaitable, Callable, Literal
import uuid
import calendar

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile, status, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from sqlalchemy.orm import Session
from io import BytesIO
import csv
import json
import os
import re
import base64
import hmac
import time
import logging

from openpyxl import Workbook
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from PIL import Image
import httpx

from mani_app.auth import create_access_token, decode_access_token, hash_password, verify_password
from mani_app.config import get_settings
from mani_app.database import Base, SessionLocal, engine, ensure_schema_compatibility, get_db
from mani_app.financial import calculate_balance, calculate_percentage_change, calculate_savings_rate, summarize_budget
from mani_app.models import (
    Account,
    AIInsight,
    AuditLog,
    Bill,
    Budget,
    Category,
    Debt,
    DebtRepayment,
    FinancialCommitment,
    NotificationPreference,
    PaymentRecord,
    Receipt,
    SavingsGoal,
    Transaction,
    User,
)
from mani_app.verification import (
    VerificationDeliveryError,
    generate_verification_code,
    get_verification_sender,
    hash_verification_code,
)

settings = get_settings()
app = FastAPI(title="MANI", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url, "http://127.0.0.1:8000", "http://localhost:8000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def security_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cache-Control"] = "no-store"
    return response
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")
security = HTTPBearer(auto_error=False)


class ContactRequest(BaseModel):
    email: EmailStr | None = None
    phone: str | None = None

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = re.sub(r"[\s().-]", "", value)
        if not re.fullmatch(r"\+[1-9]\d{7,14}", normalized):
            raise ValueError("Phone number must use international format, such as +254712345678.")
        return normalized

    @model_validator(mode="after")
    def require_one_contact(self):
        if (self.email is None) == (self.phone is None):
            raise ValueError("Provide either an email address or a phone number.")
        return self


class RegisterRequest(ContactRequest):
    password: str
    full_name: str


class LoginRequest(ContactRequest):
    password: str


class VerifyCodeRequest(ContactRequest):
    code: str = Field(pattern=r"^\d{6}$")


class ResendCodeRequest(ContactRequest):
    pass


class PasswordResetRequest(ContactRequest):
    code: str = Field(pattern=r"^\d{6}$")
    new_password: str


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str


def get_contact_details(payload: ContactRequest) -> tuple[str, str]:
    if payload.email is not None:
        return "email", str(payload.email).lower()
    if payload.phone is not None:
        return "phone", payload.phone
    raise HTTPException(status_code=422, detail="Provide an email address or phone number.")


class TransactionRequest(BaseModel):
    type: Literal["income", "expense"]
    category: str
    amount: Decimal
    description: str = ""
    notes: str = ""
    transaction_date: datetime | None = None
    account_id: int | None = None
    recurring_rule: Literal["once", "weekly", "monthly", "annual", "custom"] = "once"
    recurring_frequency_details: str | None = Field(default=None, max_length=80)


class BudgetRequest(BaseModel):
    category: str
    limit_amount: Decimal = Field(gt=0)
    period_type: Literal["monthly", "annual"] = "monthly"
    warning_threshold: float = 80.0
    reminder_days: list[int] = Field(default_factory=lambda: [7, 3, 1])
    period_start: datetime | None = None
    period_end: datetime | None = None


class BudgetSettingsRequest(BaseModel):
    limit_amount: Decimal = Field(gt=0)
    period_type: Literal["monthly", "annual"]
    reminder_days: list[int] = Field(min_length=1, max_length=5)


class GoalRequest(BaseModel):
    name: str
    target_amount: Decimal = Field(gt=0)
    current_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    target_date: datetime | None = None
    monthly_contribution_target: Decimal = Decimal("0.00")


class GoalProgressRequest(BaseModel):
    current_amount: Decimal = Field(ge=0)


class GoalContributionRequest(BaseModel):
    amount: Decimal = Field(gt=0)


class ChatRequest(BaseModel):
    message: str


class AccountRequest(BaseModel):
    name: str
    type: Literal["cash", "mpesa", "bank", "savings", "other"] = "cash"
    opening_balance: Decimal = Field(default=Decimal("0.00"), ge=0)


class CategoryRequest(BaseModel):
    name: str
    type: Literal["income", "expense"]


class TransferRequest(BaseModel):
    from_account_id: int
    to_account_id: int
    amount: Decimal = Field(gt=0)
    description: str = "Account transfer"


class BillRequest(BaseModel):
    name: str
    amount: Decimal = Field(gt=0)
    due_date: datetime
    category: str = "Other"
    recurrence: Literal["once", "weekly", "monthly", "annual"] = "once"
    account_id: int | None = None


class BillPaymentRequest(BaseModel):
    provider: Literal["mpesa", "card"] = "mpesa"


class ReceiptApprovalRequest(BaseModel):
    merchant_name: str = ""
    transaction_date: datetime | None = None
    total_amount: Decimal = Field(gt=0)
    tax_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    category: str = "Other expenses"
    account_id: int | None = None
    description: str = ""


class NotificationPreferenceRequest(BaseModel):
    upcoming_bills: bool = True
    budget_thresholds: bool = True
    savings_milestones: bool = True
    ai_recommendations: bool = True


class AISharingRequest(BaseModel):
    ai_data_sharing: bool


class DebtRequest(BaseModel):
    name: str
    debt_type: Literal["personal", "bank", "mobile", "credit_card", "informal", "other"] = "other"
    original_principal: Decimal = Field(gt=0)
    outstanding_principal: Decimal = Field(ge=0)
    interest_rate: float = Field(default=0.0, ge=0)
    interest_method: Literal["fixed", "reducing", "unknown"] = "unknown"
    repayment_frequency: Literal["weekly", "monthly", "quarterly", "annual", "custom"] = "monthly"
    minimum_repayment: Decimal = Field(default=Decimal("0.00"), ge=0)
    due_date: datetime | None = None


class DebtPaymentRequest(BaseModel):
    principal_amount: Decimal = Field(gt=0)
    interest_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    fee_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    repayment_date: datetime | None = None


class CommitmentRequest(BaseModel):
    name: str
    amount: Decimal = Field(gt=0)
    commitment_type: Literal["bill", "loan", "rent", "subscription", "saving", "reserve", "other"] = "other"
    due_date: datetime | None = None
    recurrence: Literal["once", "weekly", "monthly", "annual"] = "once"
    is_reserve: bool = False


class AffordabilityRequest(BaseModel):
    purchase_amount: Decimal = Field(gt=0)
    purchase_description: str = ""


class ScenarioRequest(BaseModel):
    income_change: Decimal = Decimal("0.00")
    expense_change: Decimal = Decimal("0.00")
    new_monthly_commitments: Decimal = Decimal("0.00")
    additional_savings: Decimal = Decimal("0.00")


class DeleteAccountRequest(BaseModel):
    password: str


Base.metadata.create_all(bind=engine)
ensure_schema_compatibility(engine)


def get_budget_period_bounds(period_type: str, now: datetime) -> tuple[datetime, datetime]:
    if now.tzinfo is not None:
        now = now.astimezone(ZoneInfo("Africa/Nairobi")).replace(tzinfo=None)
    if period_type == "annual":
        local_start = datetime(now.year, 1, 1)
        local_next = datetime(now.year + 1, 1, 1)
    else:
        local_start = datetime(now.year, now.month, 1)
        local_next = (
            datetime(now.year + 1, 1, 1)
            if now.month == 12
            else datetime(now.year, now.month + 1, 1)
        )
    nai = ZoneInfo("Africa/Nairobi")
    start = local_start.replace(tzinfo=nai).astimezone(timezone.utc).replace(tzinfo=None)
    next_start = local_next.replace(tzinfo=nai).astimezone(timezone.utc).replace(tzinfo=None)
    return start, next_start


def add_months(d: datetime, n: int) -> datetime:
    month_index = d.year * 12 + d.month - 1 + n
    year, month0 = divmod(month_index, 12)
    month = month0 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return d.replace(year=year, month=month, day=day)


@app.get("/")
async def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


@app.get("/health")
async def health():
    return {"status": "ok", "app": "MANI"}


@app.post("/api/auth/register", status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    db: Session = Depends(get_db),
    send_code: Callable[[str, str, str], Awaitable[None]] = Depends(get_verification_sender),
):
    channel, contact = get_contact_details(payload)
    if len(payload.password) < 12 or not any(char.isupper() for char in payload.password) or not any(char.islower() for char in payload.password) or not any(char.isdigit() for char in payload.password):
        raise HTTPException(status_code=400, detail="Password must be at least 12 characters and include upper-case, lower-case and numeric characters")
    contact_column = User.email if channel == "email" else User.phone
    existing = db.query(User).filter(contact_column == contact).first()
    verified = bool(existing and (existing.email_verified if channel == "email" else existing.phone_verified))
    if existing and (verified or existing.created_at and datetime.utcnow() - existing.created_at < timedelta(hours=1)):
        generic = {
            "status": "pending_verification",
            "message": f"Verification code sent to your {channel}.",
        }
        return generic
    if existing:
        db.delete(existing)
        db.flush()

    user = User(
        email=contact if channel == "email" else None,
        phone=contact if channel == "phone" else None,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
        role="user",
        email_verified=False,
        phone_verified=False,
    )
    code = generate_verification_code()
    now = datetime.utcnow()
    user.verification_expires_at = now + timedelta(minutes=10)
    user.verification_attempts = 0
    user.verification_sent_at = now
    db.add(user)
    db.flush()
    if user.id is None:
        raise RuntimeError("The new user record did not receive an ID.")
    db.add(Account(
        user_id=user.id,
        name="Cash",
        type="cash",
        currency="KES",
        opening_balance=Decimal("0.00"),
        is_active=True,
    ))
    defaults = [
        ("Salary", "income"), ("Freelance income", "income"), ("Gifts", "income"), ("Interest", "income"),
        ("Rent", "expense"), ("Food", "expense"), ("Transport", "expense"), ("Utilities", "expense"),
        ("Healthcare", "expense"), ("Education", "expense"), ("Shopping", "expense"),
        ("Entertainment", "expense"), ("Subscriptions", "expense"), ("Personal care", "expense"),
        ("Transfer", "expense"), ("Debt repayments", "expense"), ("Other expenses", "expense"),
    ]
    db.add_all([Category(user_id=user.id, name=name, type=type_) for name, type_ in defaults])
    user.verification_code_hash = hash_verification_code(user.id, code)
    db.commit()
    db.refresh(user)
    try:
        await send_code(contact, channel, code)
    except VerificationDeliveryError as error:
        user.verification_code_hash = None
        user.verification_expires_at = None
        user.verification_sent_at = None
        db.commit()
        raise HTTPException(status_code=503, detail=str(error)) from error
    return {
        "id": user.id,
        "email": user.email,
        "phone": user.phone,
        "status": "pending_verification",
        "message": f"Verification code sent to your {channel}.",
    }


@app.post("/api/auth/verify")
async def verify_signup_code(payload: VerifyCodeRequest, db: Session = Depends(get_db)):
    channel, contact = get_contact_details(payload)
    contact_column = User.email if channel == "email" else User.phone
    user = db.query(User).filter(contact_column == contact).first()
    if user is None or user.verification_code_hash is None:
        raise HTTPException(status_code=400, detail="Invalid or expired verification code.")
    if user.verification_attempts >= 5:
        raise HTTPException(status_code=429, detail="Too many incorrect codes. Request a new code.")
    now = datetime.utcnow()
    if user.verification_expires_at is None or user.verification_expires_at <= now:
        user.verification_code_hash = None
        user.verification_expires_at = None
        db.commit()
        raise HTTPException(status_code=400, detail="Invalid or expired verification code.")

    expected_hash = hash_verification_code(user.id, payload.code)
    if not hmac.compare_digest(user.verification_code_hash, expected_hash):
        user.verification_attempts += 1
        db.commit()
        raise HTTPException(status_code=400, detail="Invalid or expired verification code.")

    if channel == "email":
        user.email_verified = True
    else:
        user.phone_verified = True
    user.verification_code_hash = None
    user.verification_expires_at = None
    user.verification_attempts = 0
    user.verification_sent_at = None
    db.commit()
    return {"status": "verified", "message": "Contact verified. You can now sign in."}


@app.post("/api/auth/verify/resend")
async def resend_signup_code(
    payload: ResendCodeRequest,
    db: Session = Depends(get_db),
    send_code: Callable[[str, str, str], Awaitable[None]] = Depends(get_verification_sender),
):
    channel, contact = get_contact_details(payload)
    contact_column = User.email if channel == "email" else User.phone
    user = db.query(User).filter(contact_column == contact).first()
    generic_response = {
        "message": "If the account exists and needs verification, a code has been sent."
    }
    if user is None or (user.email_verified if channel == "email" else user.phone_verified):
        return generic_response
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if user.verification_sent_at and now - user.verification_sent_at < timedelta(seconds=60):
        return generic_response
    code = generate_verification_code()
    user.verification_code_hash = hash_verification_code(user.id, code)
    user.verification_expires_at = now + timedelta(minutes=10)
    user.verification_attempts = 0
    user.verification_sent_at = now
    db.commit()
    try:
        await send_code(contact, channel, code)
    except VerificationDeliveryError as error:
        user.verification_code_hash = None
        user.verification_expires_at = None
        user.verification_sent_at = None
        db.commit()
        raise HTTPException(status_code=503, detail=str(error)) from error
    return generic_response


@app.post("/api/auth/password/forgot")
async def forgot_password(
    payload: ContactRequest,
    db: Session = Depends(get_db),
    send_code: Callable[[str, str, str], Awaitable[None]] = Depends(get_verification_sender),
):
    channel, contact = get_contact_details(payload)
    generic = {"message": "If the account exists, a password reset code has been sent."}
    contact_column = User.email if channel == "email" else User.phone
    user = db.query(User).filter(contact_column == contact).first()
    if user is None:
        return generic
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if user.verification_sent_at and now - user.verification_sent_at < timedelta(seconds=60):
        return generic
    code = generate_verification_code()
    user.verification_code_hash = hash_verification_code(user.id, code)
    user.verification_expires_at = now + timedelta(minutes=10)
    user.verification_attempts = 0
    user.verification_sent_at = now
    db.commit()
    try:
        await send_code(contact, channel, code)
    except VerificationDeliveryError:
        user.verification_code_hash = None
        user.verification_expires_at = None
        user.verification_sent_at = None
        db.commit()
    return generic


@app.post("/api/auth/password/reset")
async def reset_password(payload: PasswordResetRequest, db: Session = Depends(get_db)):
    channel, contact = get_contact_details(payload)
    contact_column = User.email if channel == "email" else User.phone
    user = db.query(User).filter(contact_column == contact).first()
    generic = {"message": "If the code is valid, the password has been reset."}
    if user is None or user.verification_code_hash is None or user.verification_attempts >= 5:
        return generic
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if user.verification_expires_at is None or user.verification_expires_at <= now:
        user.verification_code_hash = None
        user.verification_expires_at = None
        db.commit()
        return generic
    expected = hash_verification_code(user.id, payload.code)
    if not hmac.compare_digest(user.verification_code_hash, expected):
        user.verification_attempts += 1
        db.commit()
        return generic
    if len(payload.new_password) < 12 or not any(c.isupper() for c in payload.new_password) or not any(c.islower() for c in payload.new_password) or not any(c.isdigit() for c in payload.new_password):
        raise HTTPException(status_code=400, detail="Password must be at least 12 characters and include upper-case, lower-case and numeric characters")
    user.password_hash = hash_password(payload.new_password)
    user.token_version = (user.token_version or 0) + 1
    user.verification_code_hash = None
    user.verification_expires_at = None
    user.verification_attempts = 0
    user.verification_sent_at = None
    db.commit()
    return generic


@app.post("/api/auth/password/change")
async def change_password(
    payload: PasswordChangeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    if len(payload.new_password) < 12 or not any(c.isupper() for c in payload.new_password) or not any(c.islower() for c in payload.new_password) or not any(c.isdigit() for c in payload.new_password):
        raise HTTPException(status_code=400, detail="Password must be at least 12 characters and include upper-case, lower-case and numeric characters")
    current_user.password_hash = hash_password(payload.new_password)
    current_user.token_version = (current_user.token_version or 0) + 1
    db.commit()
    return {"status": "changed"}


@app.post("/api/auth/login")
async def login(payload: LoginRequest, response: Response, db: Session = Depends(get_db)):
    channel, contact = get_contact_details(payload)
    contact_column = User.email if channel == "email" else User.phone
    user = db.query(User).filter(contact_column == contact).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not (user.email_verified if channel == "email" else user.phone_verified):
        raise HTTPException(status_code=403, detail="Verify your email address or phone number before signing in.")

    identity = user.email or user.phone
    if identity is None:
        raise HTTPException(status_code=401, detail="User has no login contact.")
    token = create_access_token(identity, user.token_version)
    response.set_cookie(
        "mani_session",
        token,
        httponly=True,
        secure=not settings.frontend_url.startswith("http://localhost"),
        samesite="lax",
        max_age=settings.access_token_expire_minutes * 60,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "email": user.email,
            "phone": user.phone,
            "full_name": user.full_name,
            "role": user.role,
        },
    }


@app.post("/api/auth/logout")
async def logout(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    current_user.token_version = (current_user.token_version or 0) + 1
    db.commit()
    response.delete_cookie("mani_session")
    return {"status": "logged_out"}


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db),
) -> User:
    token = credentials.credentials if credentials else request.cookies.get("mani_session")
    if not token:
        raise HTTPException(status_code=401, detail="Missing authentication")
    identity, token_version = decode_access_token(token)
    if identity is None:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    user = db.query(User).filter(
        (User.email == identity) | (User.phone == identity)
    ).first()
    if user is None:
        raise HTTPException(status_code=401, detail="User not found")
    if token_version != (user.token_version or 0):
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    if db.query(Account).filter(Account.user_id == user.id).count() == 0:
        db.add(Account(
            user_id=user.id,
            name="Cash",
            type="cash",
            currency="KES",
            opening_balance=Decimal("0.00"),
            is_active=True,
        ))
        db.commit()
    return user


@app.get("/api/auth/me")
async def get_me(current_user: User = Depends(get_current_user)):
    return {
        "id": current_user.id,
        "email": current_user.email,
        "phone": current_user.phone,
        "full_name": current_user.full_name,
        "role": current_user.role,
    }


def write_audit(db: Session, user_id: int, action: str, resource: str, resource_id: str | None = None, detail: str = ""):
    db.add(AuditLog(
        user_id=user_id,
        action=action,
        resource=resource,
        resource_id=str(resource_id) if resource_id is not None else None,
        detail=detail[:500],
    ))


def create_next_bill_occurrence(db: Session, bill: Bill, user_id: int):
    if bill.recurrence == "once":
        return
    anchor_day = bill.anchor_day or bill.due_date.day
    if bill.recurrence == "weekly":
        next_due = bill.due_date + timedelta(days=7)
    elif bill.recurrence == "annual":
        try:
            next_due = bill.due_date.replace(year=bill.due_date.year + 1)
        except ValueError:
            next_due = bill.due_date.replace(year=bill.due_date.year + 1, day=28)
    else:
        next_due = add_months(bill.due_date.replace(day=anchor_day), 1)
    db.add(Bill(
        user_id=user_id,
        name=bill.name,
        amount=bill.amount,
        currency=bill.currency,
        category=bill.category,
        due_date=next_due,
        recurrence=bill.recurrence,
        account_id=bill.account_id,
        status="pending",
    ))


def create_bill_expense(db: Session, bill: Bill, payment: PaymentRecord, user_id: int):
    db.add(Transaction(
        user_id=user_id,
        type="expense",
        category=bill.category,
        amount=payment.amount,
        currency=payment.currency,
        description=f"Bill payment: {bill.name}",
        notes=f"Recorded from {payment.provider or 'manual'} payment",
        account_id=payment.account_id,
        transaction_date=datetime.utcnow(),
        source="payment",
        payment_record_id=payment.id,
    ))


@app.get("/api/accounts")
async def list_accounts(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    accounts = db.query(Account).filter(
        Account.user_id == current_user.id,
        Account.is_active == True,
    ).all()
    rows = []
    for account in accounts:
        transactions = db.query(Transaction).filter(
            Transaction.user_id == current_user.id,
            Transaction.account_id == account.id,
        ).all()
        movement = sum(
            (
                tx.amount if tx.type == "income" else -tx.amount
                for tx in transactions
                if tx.type in {"income", "expense"}
            ),
            account.opening_balance,
        )
        rows.append({
            "id": account.id,
            "name": account.name,
            "type": account.type,
            "currency": account.currency,
            "opening_balance": str(account.opening_balance),
            "balance": str(movement),
        })
    return rows


@app.post("/api/accounts", status_code=status.HTTP_201_CREATED)
async def create_account(payload: AccountRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="Account name is required")
    account = Account(
        user_id=current_user.id,
        name=payload.name.strip(),
        type=payload.type,
        opening_balance=payload.opening_balance,
        currency="KES",
    )
    db.add(account)
    db.commit()
    db.refresh(account)
    return {"id": account.id, "status": "created"}


@app.patch("/api/accounts/{account_id}")
async def update_account(account_id: int, payload: AccountRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    account = db.query(Account).filter(Account.id == account_id).first()
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    if account.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not allowed to update this account")
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="Account name is required")
    account.name = payload.name.strip()
    account.type = payload.type
    account.opening_balance = payload.opening_balance
    db.commit()
    return {"id": account.id, "status": "updated"}


@app.get("/api/categories")
async def list_categories(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    categories = db.query(Category).filter(Category.user_id == current_user.id).order_by(Category.type, Category.name).all()
    if not categories:
        defaults = [
            ("Salary", "income"), ("Freelance income", "income"), ("Gifts", "income"), ("Interest", "income"),
            ("Rent", "expense"), ("Food", "expense"), ("Transport", "expense"), ("Utilities", "expense"),
            ("Healthcare", "expense"), ("Education", "expense"), ("Shopping", "expense"),
            ("Entertainment", "expense"), ("Subscriptions", "expense"), ("Personal care", "expense"),
        ]
        categories = [Category(user_id=current_user.id, name=name, type=type_) for name, type_ in defaults]
        db.add_all(categories)
        db.commit()
        for category in categories:
            db.refresh(category)
    return [{"id": category.id, "name": category.name, "type": category.type} for category in categories]


@app.post("/api/categories", status_code=status.HTTP_201_CREATED)
async def create_category(payload: CategoryRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="Category name is required")
    existing = db.query(Category).filter(Category.user_id == current_user.id, Category.name.ilike(payload.name.strip()), Category.type == payload.type).first()
    if existing:
        return {"id": existing.id, "status": "exists"}
    category = Category(user_id=current_user.id, name=payload.name.strip(), type=payload.type)
    db.add(category)
    db.commit()
    db.refresh(category)
    return {"id": category.id, "status": "created"}


@app.post("/api/transfers")
async def transfer_between_accounts(payload: TransferRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.from_account_id == payload.to_account_id:
        raise HTTPException(status_code=400, detail="Choose two different accounts")
    source = db.query(Account).filter(Account.id == payload.from_account_id, Account.user_id == current_user.id).first()
    destination = db.query(Account).filter(Account.id == payload.to_account_id, Account.user_id == current_user.id).first()
    if source is None or destination is None:
        raise HTTPException(status_code=404, detail="One or both accounts were not found")

    transfer_id = uuid.uuid4().hex
    now = datetime.utcnow()
    db.add_all([
        Transaction(
            user_id=current_user.id,
            type="expense",
            category="Transfer",
            amount=payload.amount,
            currency="KES",
            description=payload.description,
            notes=f"Transfer to {destination.name}",
            account_id=source.id,
            transaction_date=now,
            transfer_id=transfer_id,
        ),
        Transaction(
            user_id=current_user.id,
            type="income",
            category="Transfer",
            amount=payload.amount,
            currency="KES",
            description=payload.description,
            notes=f"Transfer from {source.name}",
            account_id=destination.id,
            transaction_date=now,
            transfer_id=transfer_id,
        ),
    ])
    db.commit()
    return {"transfer_id": transfer_id, "status": "completed"}


@app.get("/api/bills")
async def list_bills(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    bills = db.query(Bill).filter(Bill.user_id == current_user.id).order_by(Bill.due_date).all()
    return [{
        "id": bill.id,
        "name": bill.name,
        "amount": str(bill.amount),
        "currency": bill.currency,
        "category": bill.category,
        "due_date": bill.due_date.isoformat(),
        "recurrence": bill.recurrence,
        "status": bill.status,
        "account_id": bill.account_id,
    } for bill in bills]


@app.post("/api/bills", status_code=status.HTTP_201_CREATED)
async def create_bill(payload: BillRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="Bill name is required")
    if payload.account_id is not None:
        account = db.query(Account).filter(Account.id == payload.account_id, Account.user_id == current_user.id).first()
        if account is None:
            raise HTTPException(status_code=404, detail="Account not found")
    bill = Bill(
        user_id=current_user.id,
        name=payload.name.strip(),
        amount=payload.amount,
        currency="KES",
        category=payload.category,
        due_date=payload.due_date,
        recurrence=payload.recurrence,
        account_id=payload.account_id,
        anchor_day=payload.due_date.day,
    )
    db.add(bill)
    db.commit()
    db.refresh(bill)
    return {"id": bill.id, "status": "created"}


@app.patch("/api/bills/{bill_id}/mark-paid")
async def mark_bill_paid(bill_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    bill = db.query(Bill).filter(Bill.id == bill_id).first()
    if bill is None:
        raise HTTPException(status_code=404, detail="Bill not found")
    if bill.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not allowed to update this bill")
    if bill.status == "paid":
        raise HTTPException(status_code=409, detail="Bill has already been paid")

    pending_payment = db.query(PaymentRecord).filter(
        PaymentRecord.user_id == current_user.id,
        PaymentRecord.bill_id == bill.id,
        PaymentRecord.status == "pending",
    ).order_by(PaymentRecord.id.desc()).first()
    if pending_payment:
        raise HTTPException(status_code=409, detail="A payment request is already pending for this bill")

    payment = PaymentRecord(
        user_id=current_user.id,
        bill_id=bill.id,
        account_id=bill.account_id,
        amount=bill.amount,
        currency=bill.currency,
        payment_method="manual",
        provider="manual",
        provider_reference=uuid.uuid4().hex,
        status="confirmed",
        idempotency_key=f"bill-{bill.id}-manual-{uuid.uuid4().hex}",
    )
    db.add(payment)
    db.flush()
    create_bill_expense(db, bill, payment, current_user.id)
    bill.status = "paid"
    bill.updated_at = datetime.utcnow()
    create_next_bill_occurrence(db, bill, current_user.id)
    db.commit()
    return {"id": bill.id, "status": "paid", "expense_recorded": True}


@app.post("/api/bills/{bill_id}/pay")
async def initiate_bill_payment(
    bill_id: int,
    payload: BillPaymentRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    bill = db.query(Bill).filter(Bill.id == bill_id).first()
    if bill is None:
        raise HTTPException(status_code=404, detail="Bill not found")
    if bill.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not allowed to pay this bill")
    if bill.status == "paid":
        raise HTTPException(status_code=409, detail="Bill has already been paid")

    pending_payment = db.query(PaymentRecord).filter(
        PaymentRecord.user_id == current_user.id,
        PaymentRecord.bill_id == bill.id,
        PaymentRecord.status == "pending",
    ).order_by(PaymentRecord.id.desc()).first()
    if pending_payment:
        return {
            "payment_id": pending_payment.id,
            "status": pending_payment.status,
            "provider": pending_payment.provider,
            "idempotency_key": pending_payment.idempotency_key,
            "message": "A payment request for this bill is already pending.",
        }

    idempotency_key = f"bill-{bill.id}-pay-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:8]}"
    payment = PaymentRecord(
        user_id=current_user.id,
        bill_id=bill.id,
        account_id=bill.account_id,
        amount=bill.amount,
        currency="KES",
        payment_method=payload.provider,
        provider=payload.provider,
        provider_reference=uuid.uuid4().hex,
        status="pending",
        idempotency_key=idempotency_key,
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return {
        "payment_id": payment.id,
        "status": "pending",
        "provider": payload.provider,
        "idempotency_key": idempotency_key,
        "message": "Payment initiation was requested. This environment has not contacted a live payment provider.",
    }


@app.post("/api/payments/{payment_id}/confirm")
async def confirm_payment(payment_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    payment = db.query(PaymentRecord).filter(PaymentRecord.id == payment_id).first()
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    if payment.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not allowed to confirm this payment")
    if payment.status == "confirmed":
        return {"payment_id": payment.id, "status": "confirmed", "duplicate": True}

    bill = None
    if payment.bill_id:
        bill = db.query(Bill).filter(Bill.id == payment.bill_id, Bill.user_id == current_user.id).first()
        if bill is None:
            raise HTTPException(status_code=404, detail="Bill not found for payment")
        if bill.status == "paid":
            raise HTTPException(status_code=409, detail="Bill has already been paid by another payment")

    payment.status = "confirmed"
    payment.updated_at = datetime.utcnow()
    if bill:
        bill.status = "paid"
        bill.updated_at = datetime.utcnow()
        db.flush()
        create_bill_expense(db, bill, payment, current_user.id)
        create_next_bill_occurrence(db, bill, current_user.id)
    db.commit()
    return {"payment_id": payment.id, "status": "confirmed", "duplicate": False}


@app.get("/api/dashboard")
async def dashboard(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    now = datetime.utcnow()
    month_start = datetime(now.year, now.month, 1)
    next_month_start = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
    previous_month_end = month_start
    previous_month_start = (month_start - timedelta(days=1)).replace(day=1)
    transactions = db.query(Transaction).filter(
        Transaction.user_id == current_user.id,
        Transaction.transfer_id == None,
    ).all()
    income = sum((t.amount for t in transactions if t.type == "income"), Decimal("0.00"))
    expenses = sum((t.amount for t in transactions if t.type == "expense"), Decimal("0.00"))
    balance = calculate_balance(income, expenses)
    savings = balance
    month_transactions = [
        tx for tx in transactions
        if tx.transaction_date and month_start <= tx.transaction_date < next_month_start
    ]
    previous_month_transactions = [
        tx for tx in transactions
        if tx.transaction_date and previous_month_start <= tx.transaction_date < previous_month_end
    ]

    def transaction_totals(period_transactions):
        period_income = sum(
            (tx.amount for tx in period_transactions if tx.type == "income"),
            Decimal("0.00"),
        )
        period_expenses = sum(
            (tx.amount for tx in period_transactions if tx.type == "expense"),
            Decimal("0.00"),
        )
        return period_income, period_expenses

    month_income, month_expenses = transaction_totals(month_transactions)
    previous_income, previous_expenses = transaction_totals(previous_month_transactions)
    month_net = calculate_balance(month_income, month_expenses)
    budgets = db.query(Budget).filter(Budget.user_id == current_user.id).all()
    budget_rows = []
    for budget in budgets:
        budget_start, budget_end = get_budget_period_bounds(budget.period_type, now)
        spent = sum(
            (
                tx.amount
                for tx in transactions
                if tx.category == budget.category
                and tx.type == "expense"
                and tx.transaction_date
                and budget_start <= tx.transaction_date <= budget_end
            ),
            Decimal("0.00"),
        )
        row = summarize_budget(budget.limit_amount, spent)
        row["id"] = budget.id
        row["category"] = budget.category
        row["period_type"] = budget.period_type
        row["period_start"] = budget_start.date().isoformat()
        row["period_end"] = budget_end.date().isoformat()
        row["warning_threshold"] = budget.warning_threshold
        budget_rows.append(row)

    current_month_budgets = [
        budget for budget in budgets if budget.period_type == "monthly"
    ]
    current_month_total_budget = sum((b.limit_amount for b in current_month_budgets), Decimal("0.00"))
    current_month_spent = sum(
        (
            tx.amount for tx in month_transactions
            if tx.type == "expense"
        ),
        Decimal("0.00"),
    )
    remaining_budget = calculate_balance(current_month_total_budget, current_month_spent)

    goals = db.query(SavingsGoal).filter(SavingsGoal.user_id == current_user.id).all()
    goal_rows = []
    for goal in goals:
        progress = Decimal("0.00")
        if goal.target_amount > 0:
            progress = min(
                Decimal("100.00"),
                (goal.current_amount / goal.target_amount) * Decimal("100"),
            )
        goal_rows.append({
            "id": goal.id,
            "name": goal.name,
            "target_amount": goal.target_amount,
            "current_amount": goal.current_amount,
            "remaining": goal.target_amount - goal.current_amount,
            "progress": progress.quantize(Decimal("0.01")),
            "completed": goal.current_amount >= goal.target_amount,
        })

    top_category = ""
    if transactions:
        category_totals = {}
        for tx in transactions:
            if tx.type == "expense":
                category_totals[tx.category] = category_totals.get(tx.category, Decimal("0.00")) + tx.amount
        if category_totals:
            top_category = max(category_totals.items(), key=lambda item: item[1])[0]

    accounts = db.query(Account).filter(
        Account.user_id == current_user.id,
        Account.is_active == True,
    ).all()
    total_account_balance = Decimal("0.00")
    for account in accounts:
        account_transactions = db.query(Transaction).filter(
            Transaction.user_id == current_user.id,
            Transaction.account_id == account.id,
        ).all()
        total_account_balance += account.opening_balance + sum(
            (
                tx.amount if tx.type == "income" else -tx.amount
                for tx in account_transactions
                if tx.type in {"income", "expense"}
            ),
            Decimal("0.00"),
        )
    upcoming_bills = db.query(Bill).filter(
        Bill.user_id == current_user.id,
        Bill.status != "paid",
        Bill.due_date >= now,
    ).count()

    return {
        "summary": {
            "total_income": income,
            "total_expenses": expenses,
            "current_balance": balance,
            "amount_saved": savings,
            "current_month_budget": current_month_total_budget,
            "remaining_budget": remaining_budget,
        },
        "monthly_summary": {
            "period_start": month_start.date().isoformat(),
            "period_end": (next_month_start - timedelta(days=1)).date().isoformat(),
            "period_label": month_start.strftime("%B %Y"),
            "income": month_income,
            "expenses": month_expenses,
            "net_cash_flow": month_net,
            "savings_rate": calculate_savings_rate(month_income, month_net),
            "transaction_count": len(month_transactions),
        },
        "month_comparison": {
            "previous_period_label": previous_month_start.strftime("%B %Y"),
            "previous_income": previous_income,
            "previous_expenses": previous_expenses,
            "income_change_percent": calculate_percentage_change(month_income, previous_income),
            "expenses_change_percent": calculate_percentage_change(month_expenses, previous_expenses),
        },
        "available_to_spend": {
            "amount": total_account_balance if accounts else None,
            "status": "calculated" if accounts else "unavailable",
            "reason": (
                f"Calculated from account balances with {upcoming_bills} upcoming bill(s). "
                "Minimum reserves are not automatically assumed."
                if accounts else
                "Add an account to calculate an available balance."
            ),
        },
        "budget_rows": budget_rows,
        "savings_goals": goal_rows,
        "top_category": top_category,
    }


@app.get("/api/transactions")
async def list_transactions(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    txs = db.query(Transaction).filter(Transaction.user_id == current_user.id).order_by(Transaction.transaction_date.desc()).all()
    return [{
        "id": tx.id,
        "type": tx.type,
        "category": tx.category,
        "amount": str(tx.amount),
        "currency": tx.currency,
        "description": tx.description,
        "notes": tx.notes,
        "transaction_date": tx.transaction_date.isoformat() if tx.transaction_date else None,
        "account_id": tx.account_id,
        "recurring_rule": tx.recurring_rule,
        "recurring_frequency_details": tx.recurring_frequency_details,
        "source": tx.source,
        "transfer_id": tx.transfer_id,
    } for tx in txs]


@app.post("/api/transactions")
async def create_transaction(payload: TransactionRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.type not in {"income", "expense"}:
        raise HTTPException(status_code=400, detail="Transaction type must be income or expense")
    if payload.amount <= 0:
        raise HTTPException(status_code=400, detail="Amount must be positive")
    if payload.recurring_rule == "custom" and not (payload.recurring_frequency_details or "").strip():
        raise HTTPException(status_code=400, detail="Specify the custom transaction frequency")
    if payload.account_id is not None:
        account = db.query(Account).filter(Account.id == payload.account_id, Account.user_id == current_user.id).first()
        if account is None:
            raise HTTPException(status_code=404, detail="Account not found")

    tx = Transaction(
        user_id=current_user.id,
        type=payload.type,
        category=payload.category,
        amount=payload.amount,
        currency="KES",
        description=payload.description,
        notes=payload.notes,
        transaction_date=payload.transaction_date or datetime.utcnow(),
        account_id=payload.account_id,
        recurring_rule=payload.recurring_rule,
        recurring_frequency_details=(
            payload.recurring_frequency_details.strip()
            if payload.recurring_rule == "custom" and payload.recurring_frequency_details
            else None
        ),
        source="manual",
    )
    db.add(tx)
    db.commit()
    db.refresh(tx)
    return {"id": tx.id, "status": "created"}


@app.patch("/api/transactions/{transaction_id}")
async def update_transaction(transaction_id: int, payload: TransactionRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    tx = db.query(Transaction).filter(Transaction.id == transaction_id).first()
    if tx is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    if tx.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not allowed to update this transaction")
    if payload.amount <= 0:
        raise HTTPException(status_code=400, detail="Amount must be positive")
    if payload.recurring_rule == "custom" and not (payload.recurring_frequency_details or "").strip():
        raise HTTPException(status_code=400, detail="Specify the custom transaction frequency")
    if payload.account_id is not None:
        account = db.query(Account).filter(Account.id == payload.account_id, Account.user_id == current_user.id).first()
        if account is None:
            raise HTTPException(status_code=404, detail="Account not found")
    tx.type = payload.type
    tx.category = payload.category
    tx.amount = payload.amount
    tx.description = payload.description
    tx.notes = payload.notes
    tx.transaction_date = payload.transaction_date or tx.transaction_date
    tx.account_id = payload.account_id
    tx.recurring_rule = payload.recurring_rule
    tx.recurring_frequency_details = (
        payload.recurring_frequency_details.strip()
        if payload.recurring_rule == "custom" and payload.recurring_frequency_details
        else None
    )
    db.commit()
    return {"id": tx.id, "status": "updated"}


@app.delete("/api/transactions/{transaction_id}")
async def delete_transaction(transaction_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    tx = db.query(Transaction).filter(Transaction.id == transaction_id).first()
    if tx is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    if tx.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not allowed to delete this transaction")

    db.delete(tx)
    db.commit()
    return {"id": transaction_id, "status": "deleted"}


@app.get("/api/budgets")
async def list_budgets(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    now = datetime.utcnow()
    budgets = db.query(Budget).filter(Budget.user_id == current_user.id).all()
    transactions = db.query(Transaction).filter(
        Transaction.user_id == current_user.id,
        Transaction.type == "expense",
    ).all()
    budget_rows = []
    for budget in budgets:
        period_start, period_end = get_budget_period_bounds(budget.period_type, now)
        spent = sum(
            (
                tx.amount
                for tx in transactions
                if tx.category == budget.category
                and tx.transaction_date
                and period_start <= tx.transaction_date <= period_end
            ),
            Decimal("0.00"),
        )
        summary = summarize_budget(budget.limit_amount, spent)
        budget_rows.append({
            "id": budget.id,
            "category": budget.category,
            "limit_amount": str(budget.limit_amount),
            "currency": budget.currency,
            "period_type": budget.period_type,
            "period_label": period_start.strftime("%B %Y" if budget.period_type == "monthly" else "%Y"),
            "warning_threshold": budget.warning_threshold,
            "reminder_days": [int(day) for day in budget.reminder_days.split(",") if day != ""],
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "spent": str(summary["spent"]),
            "remaining": str(summary["remaining"]),
            "percent_used": str(summary["percent_used"]),
        })
    return budget_rows


@app.post("/api/budgets")
async def create_budget(payload: BudgetRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not payload.category.strip():
        raise HTTPException(status_code=400, detail="Budget category is required")
    if not 1 <= len(payload.reminder_days) <= 5:
        raise HTTPException(status_code=400, detail="Choose between one and five budget reminders")
    if len(set(payload.reminder_days)) != len(payload.reminder_days) or any(
        day not in {0, 1, 3, 7, 14} for day in payload.reminder_days
    ):
        raise HTTPException(status_code=400, detail="Reminder choices must be unique supported intervals")
    if not 1 <= payload.warning_threshold <= 100:
        raise HTTPException(status_code=400, detail="Warning threshold must be between 1 and 100")
    period_start, period_end = get_budget_period_bounds(payload.period_type, datetime.utcnow())
    budget = Budget(
        user_id=current_user.id,
        category=payload.category.strip(),
        limit_amount=payload.limit_amount,
        currency="KES",
        period_type=payload.period_type,
        reminder_days=",".join(str(day) for day in sorted(payload.reminder_days, reverse=True)),
        period_start=payload.period_start or period_start,
        period_end=payload.period_end or period_end,
        warning_threshold=payload.warning_threshold,
    )
    db.add(budget)
    db.commit()
    db.refresh(budget)
    return {"id": budget.id, "status": "created"}


@app.patch("/api/budgets/{budget_id}")
async def update_budget_settings(
    budget_id: int,
    payload: BudgetSettingsRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if len(set(payload.reminder_days)) != len(payload.reminder_days) or any(
        day not in {0, 1, 3, 7, 14} for day in payload.reminder_days
    ):
        raise HTTPException(status_code=400, detail="Reminder choices must be unique supported intervals")

    budget = db.query(Budget).filter(Budget.id == budget_id).first()
    if budget is None:
        raise HTTPException(status_code=404, detail="Budget not found")
    if budget.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not allowed to update this budget")

    budget.period_type = payload.period_type
    budget.limit_amount = payload.limit_amount
    budget.reminder_days = ",".join(str(day) for day in sorted(payload.reminder_days, reverse=True))
    budget.period_start, budget.period_end = get_budget_period_bounds(
        payload.period_type,
        datetime.utcnow(),
    )
    db.commit()
    return {"id": budget.id, "status": "updated"}


@app.get("/api/notifications")
async def list_notifications(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    now = datetime.utcnow()
    today = now.date()
    preferences = db.query(NotificationPreference).filter(NotificationPreference.user_id == current_user.id).first()
    budget_notifications = preferences is None or preferences.budget_thresholds
    bill_notifications = preferences is None or preferences.upcoming_bills
    budgets = db.query(Budget).filter(Budget.user_id == current_user.id).all()
    expenses = db.query(Transaction).filter(
        Transaction.user_id == current_user.id,
        Transaction.type == "expense",
    ).all()
    notifications = []

    budget_loop = budgets if budget_notifications else []
    for budget in budget_loop:
        period_start, period_end = get_budget_period_bounds(budget.period_type, now)
        spent = sum(
            (
                tx.amount
                for tx in expenses
                if tx.category == budget.category
                and tx.transaction_date
                and period_start <= tx.transaction_date <= period_end
            ),
            Decimal("0.00"),
        )
        summary = summarize_budget(budget.limit_amount, spent)
        percent_used = summary["percent_used"]
        period_label = period_start.strftime("%B %Y" if budget.period_type == "monthly" else "%Y")

        if percent_used >= Decimal("100.00"):
            notifications.append({
                "id": f"budget-over-{budget.id}",
                "kind": "warning",
                "title": f"{budget.category} budget exceeded",
                "message": f"You have spent KSh {spent} of KSh {budget.limit_amount} for {period_label}.",
            })
        elif percent_used >= Decimal(str(budget.warning_threshold)):
            notifications.append({
                "id": f"budget-threshold-{budget.id}",
                "kind": "warning",
                "title": f"{budget.category} budget is nearly used",
                "message": f"You have used {percent_used}% of your KSh {budget.limit_amount} budget for {period_label}.",
            })

        days_until_end = (period_end.date() - today).days
        reminder_days = {int(day) for day in budget.reminder_days.split(",") if day != ""}
        if days_until_end in reminder_days:
            if days_until_end == 0:
                due_copy = "ends today"
            elif days_until_end == 1:
                due_copy = "ends tomorrow"
            else:
                due_copy = f"ends in {days_until_end} days"
            notifications.append({
                "id": f"budget-reminder-{budget.id}-{days_until_end}",
                "kind": "reminder",
                "title": f"{budget.category} budget {due_copy}",
                "message": f"{percent_used}% used · KSh {summary['remaining']} remaining in the {period_label} period.",
            })

    if bill_notifications:
        bills = db.query(Bill).filter(
            Bill.user_id == current_user.id,
            Bill.status != "paid",
            Bill.due_date >= now,
        ).order_by(Bill.due_date).limit(10).all()
        for bill in bills:
            days = (bill.due_date.date() - today).days
            if days <= 7:
                notifications.append({
                    "id": f"bill-upcoming-{bill.id}",
                    "kind": "reminder",
                    "title": f"{bill.name} is due soon",
                    "message": f"KSh {bill.amount} is due on {bill.due_date.date().isoformat()}.",
                })

    notifications.sort(key=lambda item: (item["kind"] != "warning", item["title"]))
    return notifications


@app.get("/api/goals")
async def list_goals(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    goals = db.query(SavingsGoal).filter(SavingsGoal.user_id == current_user.id).all()
    return [{
        "id": goal.id,
        "name": goal.name,
        "target_amount": str(goal.target_amount),
        "current_amount": str(goal.current_amount),
        "currency": goal.currency,
        "target_date": goal.target_date.isoformat(),
        "monthly_contribution_target": str(goal.monthly_contribution_target),
        "progress": str(
            min(Decimal("100.00"), (goal.current_amount / goal.target_amount * Decimal("100")))
            if goal.target_amount > 0 else Decimal("0.00")
        ),
    } for goal in goals]


@app.patch("/api/goals/{goal_id}")
async def update_goal_progress(
    goal_id: int,
    payload: GoalProgressRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    goal = db.query(SavingsGoal).filter(SavingsGoal.id == goal_id).first()
    if goal is None:
        raise HTTPException(status_code=404, detail="Savings goal not found")
    if goal.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not allowed to update this savings goal")

    goal.current_amount = payload.current_amount
    db.commit()
    db.refresh(goal)
    progress = min(Decimal("100.00"), goal.current_amount / goal.target_amount * Decimal("100"))
    return {
        "id": goal.id,
        "current_amount": str(goal.current_amount),
        "progress": str(progress.quantize(Decimal("0.01"))),
        "completed": goal.current_amount >= goal.target_amount,
    }


@app.post("/api/goals/{goal_id}/contributions")
async def add_goal_contribution(
    goal_id: int,
    payload: GoalContributionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    goal = db.query(SavingsGoal).filter(SavingsGoal.id == goal_id).first()
    if goal is None:
        raise HTTPException(status_code=404, detail="Savings goal not found")
    if goal.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not allowed to update this savings goal")

    goal.current_amount += payload.amount
    db.commit()
    db.refresh(goal)
    progress = min(Decimal("100.00"), goal.current_amount / goal.target_amount * Decimal("100"))
    return {
        "id": goal.id,
        "current_amount": str(goal.current_amount),
        "progress": str(progress.quantize(Decimal("0.01"))),
        "completed": goal.current_amount >= goal.target_amount,
    }


@app.post("/api/goals")
async def create_goal(payload: GoalRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    goal = SavingsGoal(
        user_id=current_user.id,
        name=payload.name,
        target_amount=payload.target_amount,
        current_amount=payload.current_amount,
        currency="KES",
        target_date=payload.target_date or datetime.utcnow() + timedelta(days=180),
        monthly_contribution_target=payload.monthly_contribution_target,
    )
    db.add(goal)
    db.commit()
    db.refresh(goal)
    return {"id": goal.id, "status": "created"}


@app.get("/api/reports")
async def reports(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    txs = db.query(Transaction).filter(
        Transaction.user_id == current_user.id,
        Transaction.transfer_id == None,
    ).all()
    income = sum((t.amount for t in txs if t.type == "income"), Decimal("0.00"))
    expenses = sum((t.amount for t in txs if t.type == "expense"), Decimal("0.00"))
    savings = calculate_balance(income, expenses)
    return {
        "monthly_cash_flow": {
            "total_inflow": str(income),
            "total_outflow": str(expenses),
            "net_cash_flow": str(savings),
        },
        "savings_rate": str(calculate_savings_rate(income, savings)),
    }


@app.post("/api/ai/chat")
async def ai_chat(payload: ChatRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    txs = db.query(Transaction).filter(
        Transaction.user_id == current_user.id,
        Transaction.transfer_id == None,
    ).all()
    income = sum((t.amount for t in txs if t.type == "income"), Decimal("0.00"))
    expenses = sum((t.amount for t in txs if t.type == "expense"), Decimal("0.00"))
    if not txs:
        return {"reply": "There isn't enough data yet to provide this insight."}

    category_totals = {}
    for tx in txs:
        if tx.type == "expense":
            category_totals[tx.category] = category_totals.get(tx.category, Decimal("0.00")) + tx.amount

    biggest_category = max(category_totals.items(), key=lambda item: item[1])[0] if category_totals else "expenses"
    now = datetime.utcnow()
    month_start = datetime(now.year, now.month, 1)
    month_txs = [
        tx for tx in txs
        if tx.transaction_date and tx.transaction_date >= month_start
    ]
    month_income = sum((tx.amount for tx in month_txs if tx.type == "income"), Decimal("0.00"))
    month_expenses = sum((tx.amount for tx in month_txs if tx.type == "expense"), Decimal("0.00"))
    net = calculate_balance(month_income, month_expenses)

    facts = (
        f"All-time income: KSh {income}; all-time expenses: KSh {expenses}; "
        f"current-month income: KSh {month_income}; current-month expenses: KSh {month_expenses}; "
        f"current-month net: KSh {net}; largest expense category: {biggest_category}. "
        "Do not invent figures or execute financial actions."
    )
    if settings.gemini_api_key and current_user.ai_data_sharing:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent"
            async with httpx.AsyncClient(timeout=12) as client:
                response = await client.post(
                    url,
                    headers={"x-goog-api-key": settings.gemini_api_key},
                    json={
                        "contents": [{"parts": [{"text": (
                            "You are Mani, a personal-finance assistant for Kenya. "
                            "Use only these authorised records and clearly call estimates estimates. "
                            f"{facts} User question: {payload.message}"
                        )}]}]
                    },
                )
            if response.is_success:
                candidate = response.json()["candidates"][0]["content"]["parts"][0]["text"]
                return {"reply": candidate, "source": "gemini"}
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as error:
            logging.warning("Gemini chat failed: %s", error)

    message = payload.message.lower()
    if "save" in message:
        reply = f"Based on current-month records, the estimated available net is KSh {net}. This is an estimate, not a guarantee."
    elif "afford" in message:
        reply = f"The current-month net is KSh {net}. I can only compare an intended purchase with recorded cash flow; no purchase should be made without your approval."
    elif "month" in message or "spend" in message:
        reply = f"You recorded KSh {month_expenses} in expenses this month and KSh {month_income} in income."
    elif "category" in message:
        reply = f"Your largest recorded expense category is {biggest_category}."
    else:
        reply = (
            f"Based on your records, your total income is KSh {income} and expenses are KSh {expenses}. "
            f"Your current recorded balance is KSh {calculate_balance(income, expenses)}. "
            f"This month's net cash flow is KSh {net}. "
            "The figures are estimates of actual recorded activity, not guaranteed future outcomes."
        )
    return {"reply": reply, "source": "local"}


@app.get("/api/ai/insights")
async def proactive_insights(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    now = datetime.utcnow()
    month_start = datetime(now.year, now.month, 1)
    previous_month_end = month_start
    previous_month_start = (month_start - timedelta(days=1)).replace(day=1)
    txs = db.query(Transaction).filter(
        Transaction.user_id == current_user.id,
        Transaction.transfer_id == None,
    ).all()
    month_expenses = sum(
        (tx.amount for tx in txs if tx.type == "expense" and tx.transaction_date and tx.transaction_date >= month_start),
        Decimal("0.00"),
    )
    previous_expenses = sum(
        (tx.amount for tx in txs if tx.type == "expense" and tx.transaction_date and previous_month_start <= tx.transaction_date < previous_month_end),
        Decimal("0.00"),
    )
    insights = []
    if previous_expenses > 0:
        change = calculate_percentage_change(month_expenses, previous_expenses)
        if change is not None and change > Decimal("15"):
            insights.append({
                "kind": "spending_increase",
                "title": "Spending increased",
                "message": f"Recorded expenses are {change}% higher than the previous month.",
            })
    budgets = db.query(Budget).filter(Budget.user_id == current_user.id).all()
    for budget in budgets:
        period_start, period_end = get_budget_period_bounds(budget.period_type, now)
        spent = sum(
            (tx.amount for tx in txs if tx.type == "expense" and tx.category == budget.category and tx.transaction_date and period_start <= tx.transaction_date <= period_end),
            Decimal("0.00"),
        )
        summary = summarize_budget(budget.limit_amount, spent)
        if summary["percent_used"] >= Decimal("100"):
            insights.append({"kind": "budget_overrun", "title": f"{budget.category} budget exceeded", "message": f"Recorded spending is KSh {spent}, above the KSh {budget.limit_amount} limit."})
        elif summary["percent_used"] >= Decimal(str(budget.warning_threshold)):
            insights.append({"kind": "budget_warning", "title": f"{budget.category} budget near limit", "message": f"The budget is {summary['percent_used']}% used."})
    bills = db.query(Bill).filter(Bill.user_id == current_user.id, Bill.status != "paid", Bill.due_date >= now).order_by(Bill.due_date).limit(5).all()
    for bill in bills:
        insights.append({"kind": "upcoming_bill", "title": bill.name, "message": f"KSh {bill.amount} is due on {bill.due_date.date().isoformat()}."})
    if not insights:
        insights.append({"kind": "records", "title": "No exceptional patterns detected", "message": "No budget overrun or unusual spending pattern was found from the current records."})
    db.add_all([AIInsight(user_id=current_user.id, kind=item["kind"], title=item["title"], message=item["message"]) for item in insights])
    write_audit(db, current_user.id, "view", "ai_insights")
    db.commit()
    return insights


@app.get("/api/ai/forecast")
async def ai_forecast(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    now = datetime.utcnow()
    month_start = datetime(now.year, now.month, 1)
    txs = db.query(Transaction).filter(
        Transaction.user_id == current_user.id,
        Transaction.transfer_id == None,
    ).all()
    month_txs = [tx for tx in txs if tx.transaction_date and tx.transaction_date >= month_start]
    income = sum((tx.amount for tx in month_txs if tx.type == "income"), Decimal("0.00"))
    expenses = sum((tx.amount for tx in month_txs if tx.type == "expense"), Decimal("0.00"))
    elapsed_days = max(1, (now - month_start).days + 1)
    days_in_month = ((month_start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)).day
    projected_expenses = (expenses / Decimal(str(elapsed_days))) * Decimal(str(days_in_month))
    projected_income = (income / Decimal(str(elapsed_days))) * Decimal(str(days_in_month))
    projected_net = projected_income - projected_expenses
    return {
        "projected_income": str(projected_income.quantize(Decimal("0.01"))),
        "projected_expenses": str(projected_expenses.quantize(Decimal("0.01"))),
        "projected_net": str(projected_net.quantize(Decimal("0.01"))),
        "method": "Simple daily-rate estimate based on recorded activity in the current month",
        "guarantee": False,
    }


def extract_receipt_text(file_path: str, mime_type: str) -> str:
    if mime_type.startswith("image/"):
        try:
            import pytesseract
            with Image.open(file_path) as image:
                return pytesseract.image_to_string(image).strip()
        except Exception:
            return ""


def parse_receipt_text(text: str) -> tuple[Decimal, Decimal]:
            tax_matches = re.findall(r"(?i)\b(?:tax|vat)\b\D*([0-9][0-9,]*(?:\.[0-9]{2})?)", text)
            total_matches = re.findall(r"(?i)(?<!sub)total\D*([0-9][0-9,]*(?:\.[0-9]{2})?)", text)
            tax = Decimal(tax_matches[-1].replace(",", "")) if tax_matches else Decimal("0.00")
            total = Decimal(total_matches[-1].replace(",", "")) if total_matches else Decimal("0.00")
            return total, tax
    return ""


async def extract_receipt_with_gemini(file_path: str, mime_type: str, ai_data_sharing: bool = False) -> str:
    if not settings.gemini_api_key or not ai_data_sharing or not mime_type.startswith("image/"):
        return ""
    try:
        with open(file_path, "rb") as image_file:
            encoded = base64.b64encode(image_file.read()).decode("ascii")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent"
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                url,
                headers={"x-goog-api-key": settings.gemini_api_key},
                json={
                    "generationConfig": {
                        "responseMimeType": "application/json",
                        "responseSchema": {
                            "type": "object",
                            "properties": {
                                "merchant": {"type": "string"},
                                "date": {"type": "string"},
                                "total": {"type": "number"},
                                "tax": {"type": "number"},
                            },
                            "required": ["merchant", "date", "total", "tax"],
                        },
                    },
                    "contents": [{"parts": [
                    {"text": "Extract receipt merchant, date, line items, tax and total. Return plain text; do not invent missing values."},
                    {"inline_data": {"mime_type": mime_type, "data": encoded}},
                ]}]},
            )
        if response.is_success:
            return response.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    except (httpx.HTTPError, KeyError, IndexError, ValueError, OSError) as error:
        logging.warning("Gemini receipt extraction failed: %s", error)
    return ""


@app.post("/api/receipts/upload", status_code=status.HTTP_201_CREATED)
async def upload_receipt(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    allowed = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "application/pdf": ".pdf",
    }
    if file.content_type not in allowed:
        raise HTTPException(status_code=415, detail="Receipt must be JPG, PNG, WEBP or PDF")
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Receipt exceeds the 10 MB limit")
    if not content:
        raise HTTPException(status_code=400, detail="Receipt is empty")

    if file.content_type.startswith("image/"):
        Image.MAX_IMAGE_PIXELS = 40_000_000
        try:
            from io import BytesIO
            with Image.open(BytesIO(content)) as image:
                image.verify()
                real_format = image.format
        except Exception as error:
            raise HTTPException(status_code=400, detail="File is not a valid image") from error
        declared_format = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}[file.content_type]
        if real_format != declared_format:
            raise HTTPException(status_code=415, detail="Declared image type does not match file format")

    os.makedirs(settings.upload_root, exist_ok=True)
    stored_name = f"{current_user.id}-{uuid.uuid4().hex}{allowed[file.content_type]}"
    stored_path = os.path.join(settings.upload_root, stored_name)
    with open(stored_path, "wb") as destination:
        destination.write(content)

    extracted = await extract_receipt_with_gemini(stored_path, file.content_type, bool(current_user.ai_data_sharing))
    if not extracted:
        extracted = extract_receipt_text(stored_path, file.content_type)

    total = Decimal("0.00")
    tax = Decimal("0.00")
    try:
        parsed = json.loads(extracted)
        if isinstance(parsed, dict):
            total = Decimal(str(parsed.get("total") or "0"))
            tax = Decimal(str(parsed.get("tax") or "0"))
    except (json.JSONDecodeError, TypeError, ArithmeticError):
        total, tax = parse_receipt_text(extracted)

    receipt = Receipt(
        user_id=current_user.id,
        original_name=file.filename or "receipt",
        stored_path=stored_path,
        mime_type=file.content_type,
        merchant_name="",
        items="[]",
        tax_amount=tax,
        total_amount=total,
        extracted_text=extracted,
        status="pending_review",
    )
    db.add(receipt)
    write_audit(db, current_user.id, "upload", "receipt")
    db.commit()
    db.refresh(receipt)
    return {
        "id": receipt.id,
        "merchant_name": receipt.merchant_name,
        "transaction_date": None,
        "items": [],
        "tax_amount": str(receipt.tax_amount),
        "total_amount": str(receipt.total_amount),
        "extracted_text": receipt.extracted_text,
        "status": receipt.status,
    }


@app.get("/api/receipts")
async def list_receipts(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    receipts = db.query(Receipt).filter(Receipt.user_id == current_user.id).order_by(Receipt.created_at.desc()).all()
    return [{
        "id": receipt.id,
        "original_name": receipt.original_name,
        "merchant_name": receipt.merchant_name,
        "total_amount": str(receipt.total_amount),
        "tax_amount": str(receipt.tax_amount),
        "status": receipt.status,
        "transaction_id": receipt.transaction_id,
        "created_at": receipt.created_at.isoformat(),
    } for receipt in receipts]


@app.post("/api/receipts/{receipt_id}/approve")
async def approve_receipt(receipt_id: int, payload: ReceiptApprovalRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    receipt = db.query(Receipt).filter(Receipt.id == receipt_id).first()
    if receipt is None:
        raise HTTPException(status_code=404, detail="Receipt not found")
    if receipt.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not allowed to approve this receipt")
    if receipt.status == "approved":
        raise HTTPException(status_code=409, detail="Receipt has already been approved")
    if payload.account_id is not None:
        account = db.query(Account).filter(Account.id == payload.account_id, Account.user_id == current_user.id).first()
        if account is None:
            raise HTTPException(status_code=404, detail="Account not found")

    transaction = Transaction(
        user_id=current_user.id,
        type="expense",
        category=payload.category,
        amount=payload.total_amount,
        currency="KES",
        description=payload.description or f"Receipt: {payload.merchant_name or receipt.original_name}",
        notes=f"Created from receipt #{receipt.id}",
        account_id=payload.account_id,
        transaction_date=payload.transaction_date or datetime.utcnow(),
        source="receipt",
    )
    db.add(transaction)
    db.flush()
    receipt.status = "approved"
    receipt.merchant_name = payload.merchant_name
    receipt.transaction_date = payload.transaction_date
    receipt.tax_amount = payload.tax_amount
    receipt.total_amount = payload.total_amount
    receipt.transaction_id = transaction.id
    receipt.updated_at = datetime.utcnow()
    write_audit(db, current_user.id, "approve", "receipt", str(receipt.id))
    db.commit()
    db.refresh(transaction)
    return {"receipt_id": receipt.id, "transaction_id": transaction.id, "status": "approved"}


@app.get("/api/receipts/{receipt_id}/pdf")
async def download_receipt_pdf(receipt_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    receipt = db.query(Receipt).filter(Receipt.id == receipt_id).first()
    if receipt is None:
        raise HTTPException(status_code=404, detail="Receipt not found")
    if receipt.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not allowed to download this receipt")
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=A4)
    pdf.setTitle(f"MANI Receipt {receipt.id}")
    pdf.drawString(72, 800, "MANI - Personal Finance Receipt")
    pdf.drawString(72, 770, f"Receipt: #{receipt.id}")
    pdf.drawString(72, 740, f"Merchant: {receipt.merchant_name or 'Not provided'}")
    pdf.drawString(72, 710, f"Amount: KSh {receipt.total_amount}")
    pdf.drawString(72, 680, f"Tax: KSh {receipt.tax_amount}")
    pdf.drawString(72, 650, f"Status: {receipt.status}")
    pdf.drawString(72, 620, f"Generated: {datetime.utcnow().isoformat()} UTC")
    pdf.save()
    output.seek(0)
    return StreamingResponse(output, media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename=mani-receipt-{receipt.id}.pdf"})


def report_transactions(db: Session, user_id: int, start: datetime | None = None, end: datetime | None = None):
    query = db.query(Transaction).filter(
        Transaction.user_id == user_id,
        Transaction.transfer_id == None,
    )
    if start:
        query = query.filter(Transaction.transaction_date >= start)
    if end:
        query = query.filter(Transaction.transaction_date <= end)
    return query.order_by(Transaction.transaction_date.desc()).all()


@app.get("/api/reports/export/csv")
async def export_report_csv(start: datetime | None = None, end: datetime | None = None, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    txs = report_transactions(db, current_user.id, start, end)
    text_output = __import__("io").StringIO(newline="")
    writer = csv.writer(text_output)
    writer.writerow(["Date", "Type", "Category", "Amount", "Currency", "Description"])
    for tx in txs:
        writer.writerow([tx.transaction_date.isoformat() if tx.transaction_date else "", tx.type, tx.category, str(tx.amount), tx.currency, tx.description])
    output = BytesIO(text_output.getvalue().encode("utf-8"))
    write_audit(db, current_user.id, "export", "report", detail="CSV")
    db.commit()
    return StreamingResponse(output, media_type="text/csv", headers={"Content-Disposition": "attachment; filename=mani-report.csv"})


@app.get("/api/reports/export/xlsx")
async def export_report_xlsx(start: datetime | None = None, end: datetime | None = None, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    txs = report_transactions(db, current_user.id, start, end)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Transactions"
    sheet.append(["Date", "Type", "Category", "Amount", "Currency", "Description"])
    for tx in txs:
        sheet.append([tx.transaction_date.isoformat() if tx.transaction_date else "", tx.type, tx.category, float(tx.amount), tx.currency, tx.description])
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    write_audit(db, current_user.id, "export", "report", detail="XLSX")
    db.commit()
    return StreamingResponse(output, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": "attachment; filename=mani-report.xlsx"})


@app.get("/api/reports/export/pdf")
async def export_report_pdf(start: datetime | None = None, end: datetime | None = None, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    txs = report_transactions(db, current_user.id, start, end)
    income = sum((tx.amount for tx in txs if tx.type == "income"), Decimal("0.00"))
    expenses = sum((tx.amount for tx in txs if tx.type == "expense"), Decimal("0.00"))
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=A4)
    pdf.setTitle("MANI Financial Report")
    pdf.drawString(72, 800, "MANI - Personal Financial Report")
    pdf.drawString(72, 770, f"Income: KSh {income}")
    pdf.drawString(72, 740, f"Expenses: KSh {expenses}")
    pdf.drawString(72, 710, f"Net: KSh {income - expenses}")
    y = 670
    for tx in txs[:35]:
        pdf.drawString(72, y, f"{tx.transaction_date.date() if tx.transaction_date else ''}  {tx.type.upper()}  {tx.category}  KSh {tx.amount}")
        y -= 18
        if y < 60:
            pdf.showPage()
            y = 800
    pdf.save()
    output.seek(0)
    write_audit(db, current_user.id, "export", "report", detail="PDF")
    db.commit()
    return StreamingResponse(output, media_type="application/pdf", headers={"Content-Disposition": "attachment; filename=mani-report.pdf"})


@app.get("/api/settings/notifications")
async def get_notification_preferences(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    preferences = db.query(NotificationPreference).filter(NotificationPreference.user_id == current_user.id).first()
    if preferences is None:
        preferences = NotificationPreference(user_id=current_user.id)
        db.add(preferences)
        db.commit()
        db.refresh(preferences)
    return {
        "upcoming_bills": preferences.upcoming_bills,
        "budget_thresholds": preferences.budget_thresholds,
        "savings_milestones": preferences.savings_milestones,
        "ai_recommendations": preferences.ai_recommendations,
    }


@app.put("/api/settings/notifications")
async def update_notification_preferences(payload: NotificationPreferenceRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    preferences = db.query(NotificationPreference).filter(NotificationPreference.user_id == current_user.id).first()
    if preferences is None:
        preferences = NotificationPreference(user_id=current_user.id)
        db.add(preferences)
    preferences.upcoming_bills = payload.upcoming_bills
    preferences.budget_thresholds = payload.budget_thresholds
    preferences.savings_milestones = payload.savings_milestones
    preferences.ai_recommendations = payload.ai_recommendations
    write_audit(db, current_user.id, "update", "notification_preferences")
    db.commit()
    return {"status": "updated"}


@app.put("/api/settings/ai-sharing")
async def update_ai_sharing(payload: AISharingRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    current_user.ai_data_sharing = payload.ai_data_sharing
    write_audit(db, current_user.id, "update", "ai_data_sharing")
    db.commit()
    return {"ai_data_sharing": current_user.ai_data_sharing}


@app.get("/api/debt")
async def list_debt(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    debts = db.query(Debt).filter(Debt.user_id == current_user.id, Debt.status == "active").order_by(Debt.due_date).all()
    result = []
    for debt in debts:
        repayment = db.query(DebtRepayment).filter(DebtRepayment.debt_id == debt.id).all()
        paid_principal = sum((item.principal_amount for item in repayment), Decimal("0.00"))
        result.append({
            "id": debt.id,
            "name": debt.name,
            "debt_type": debt.debt_type,
            "original_principal": str(debt.original_principal),
            "outstanding_principal": str(debt.outstanding_principal),
            "interest_rate": debt.interest_rate,
            "interest_method": debt.interest_method,
            "repayment_frequency": debt.repayment_frequency,
            "minimum_repayment": str(debt.minimum_repayment),
            "due_date": debt.due_date.isoformat() if debt.due_date else None,
            "paid_principal": str(paid_principal),
        })
    return result


@app.post("/api/debt", status_code=status.HTTP_201_CREATED)
async def create_debt(payload: DebtRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.outstanding_principal > payload.original_principal:
        raise HTTPException(status_code=400, detail="Outstanding principal cannot exceed original principal")
    debt = Debt(
        user_id=current_user.id,
        name=payload.name.strip(),
        debt_type=payload.debt_type,
        original_principal=payload.original_principal,
        outstanding_principal=payload.outstanding_principal,
        interest_rate=payload.interest_rate,
        interest_method=payload.interest_method,
        repayment_frequency=payload.repayment_frequency,
        minimum_repayment=payload.minimum_repayment,
        due_date=payload.due_date,
    )
    db.add(debt)
    write_audit(db, current_user.id, "create", "debt")
    db.commit()
    db.refresh(debt)
    return {"id": debt.id, "name": debt.name, "status": debt.status}


@app.post("/api/debt/{debt_id}/repayments")
async def repay_debt(debt_id: int, payload: DebtPaymentRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    debt = db.query(Debt).filter(Debt.id == debt_id, Debt.user_id == current_user.id).first()
    if debt is None:
        raise HTTPException(status_code=404, detail="Debt not found")
    if payload.principal_amount > debt.outstanding_principal:
        raise HTTPException(status_code=400, detail="Repayment cannot exceed outstanding principal")
    total = payload.principal_amount + payload.interest_amount + payload.fee_amount
    repayment = DebtRepayment(
        user_id=current_user.id,
        debt_id=debt.id,
        principal_amount=payload.principal_amount,
        interest_amount=payload.interest_amount,
        fee_amount=payload.fee_amount,
        total_amount=total,
        repayment_date=payload.repayment_date or datetime.utcnow(),
    )
    debt.outstanding_principal = debt.outstanding_principal - payload.principal_amount
    if debt.outstanding_principal == 0:
        debt.status = "paid"
    db.add(repayment)
    db.add(Transaction(
        user_id=current_user.id,
        type="expense",
        category="Debt repayments",
        amount=total,
        currency=debt.currency,
        description=f"Debt repayment: {debt.name}",
        notes="Principal and interest/fees are tracked separately",
        transaction_date=payload.repayment_date or datetime.utcnow(),
        source="manual",
    ))
    write_audit(db, current_user.id, "record", "debt_repayment", str(debt.id))
    db.commit()
    db.refresh(debt)
    return {
        "debt_id": debt.id,
        "outstanding_principal": str(debt.outstanding_principal),
        "status": debt.status,
    }


@app.get("/api/commitments")
async def list_commitments(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    commitments = db.query(FinancialCommitment).filter(
        FinancialCommitment.user_id == current_user.id,
        FinancialCommitment.status == "pending",
    ).order_by(FinancialCommitment.due_date).all()
    return [{
        "id": item.id,
        "name": item.name,
        "amount": str(item.amount),
        "commitment_type": item.commitment_type,
        "due_date": item.due_date.isoformat() if item.due_date else None,
        "recurrence": item.recurrence,
        "is_reserve": item.is_reserve,
    } for item in commitments]


@app.post("/api/commitments", status_code=status.HTTP_201_CREATED)
async def create_commitment(payload: CommitmentRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    commitment = FinancialCommitment(
        user_id=current_user.id,
        name=payload.name.strip(),
        amount=payload.amount,
        commitment_type=payload.commitment_type,
        due_date=payload.due_date,
        recurrence=payload.recurrence,
        is_reserve=payload.is_reserve,
    )
    db.add(commitment)
    write_audit(db, current_user.id, "create", "financial_commitment")
    db.commit()
    db.refresh(commitment)
    return {"id": commitment.id, "name": commitment.name, "status": commitment.status}


@app.post("/api/intelligence/affordability")
async def affordability(payload: AffordabilityRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    now = datetime.utcnow()
    accounts = db.query(Account).filter(Account.user_id == current_user.id, Account.is_active == True).all()
    available = sum((account.opening_balance for account in accounts), Decimal("0.00"))
    transactions = db.query(Transaction).filter(Transaction.user_id == current_user.id, Transaction.transfer_id == None).all()
    for account in accounts:
        account_transactions = [tx for tx in transactions if tx.account_id == account.id]
        available += sum((
            tx.amount if tx.type == "income" else -tx.amount
            for tx in account_transactions
            if tx.type in {"income", "expense"}
        ), Decimal("0.00"))
    bills = db.query(Bill).filter(Bill.user_id == current_user.id, Bill.status == "pending", Bill.due_date >= now).all()
    commitments = db.query(FinancialCommitment).filter(FinancialCommitment.user_id == current_user.id, FinancialCommitment.status == "pending").all()
    debts = db.query(Debt).filter(Debt.user_id == current_user.id, Debt.status == "active").all()
    goals = db.query(SavingsGoal).filter(SavingsGoal.user_id == current_user.id).all()
    unpaid = sum((bill.amount for bill in bills), Decimal("0.00"))
    unpaid += sum((commitment.amount for commitment in commitments), Decimal("0.00"))
    debt_repayments = sum((debt.minimum_repayment for debt in debts), Decimal("0.00"))
    planned_savings = sum((max(goal.target_amount - goal.current_amount, Decimal("0.00")) for goal in goals), Decimal("0.00"))
    protected_reserve = sum((commitment.amount for commitment in commitments if commitment.is_reserve), Decimal("0.00"))
    safe_to_spend = available - unpaid - debt_repayments - protected_reserve
    affordable = safe_to_spend >= payload.purchase_amount
    return {
        "purchase_description": payload.purchase_description,
        "purchase_amount": str(payload.purchase_amount.quantize(Decimal("0.01"))),
        "available_funds": str(available),
        "unpaid_commitments": str(unpaid),
        "minimum_debt_repayments": str(debt_repayments),
        "planned_savings_remaining": str(planned_savings),
        "protected_reserve": str(protected_reserve),
        "safe_to_spend": str(safe_to_spend),
        "affordable": affordable,
        "method": "Recorded account balances less commitments, minimum debt repayments and protected reserves",
        "guarantee": False,
    }


@app.post("/api/intelligence/scenarios")
async def scenario(payload: ScenarioRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    now = datetime.utcnow()
    month_start = datetime(now.year, now.month, 1)
    txs = db.query(Transaction).filter(
        Transaction.user_id == current_user.id,
        Transaction.transfer_id == None,
        Transaction.transaction_date >= month_start,
    ).all()
    income = sum((tx.amount for tx in txs if tx.type == "income"), Decimal("0.00"))
    expenses = sum((tx.amount for tx in txs if tx.type == "expense"), Decimal("0.00"))
    baseline_net = income - expenses
    scenario_net = baseline_net + payload.income_change - payload.expense_change - payload.new_monthly_commitments - payload.additional_savings
    return {
        "baseline_monthly_income": str(income),
        "baseline_monthly_expenses": str(expenses),
        "baseline_net": str(baseline_net),
        "scenario_net": str(scenario_net),
        "inputs": {
            "income_change": str(payload.income_change),
            "expense_change": str(payload.expense_change),
            "new_monthly_commitments": str(payload.new_monthly_commitments),
            "additional_savings": str(payload.additional_savings),
        },
        "method": "A one-month what-if estimate from records in the current calendar month",
        "guarantee": False,
    }


@app.get("/api/intelligence/goal-projection/{goal_id}")
async def goal_projection(goal_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    goal = db.query(SavingsGoal).filter(SavingsGoal.id == goal_id, SavingsGoal.user_id == current_user.id).first()
    if goal is None:
        raise HTTPException(status_code=404, detail="Savings goal not found")
    remaining = max(goal.target_amount - goal.current_amount, Decimal("0.00"))
    contribution = goal.monthly_contribution_target
    months = None
    if contribution > 0:
        months = int((remaining / contribution).to_integral_value(rounding="ROUND_CEILING"))
    return {
        "goal_id": goal.id,
        "target_amount": str(goal.target_amount),
        "current_amount": str(goal.current_amount),
        "remaining": str(remaining),
        "monthly_contribution_target": str(contribution),
        "estimated_months": months,
        "method": "Simple linear estimate; actual dates and income are not guaranteed",
        "guarantee": False,
    }


@app.get("/api/privacy/export")
async def privacy_export(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    txs = db.query(Transaction).filter(Transaction.user_id == current_user.id).all()
    accounts = db.query(Account).filter(Account.user_id == current_user.id).all()
    goals = db.query(SavingsGoal).filter(SavingsGoal.user_id == current_user.id).all()
    debts = db.query(Debt).filter(Debt.user_id == current_user.id).all()
    commitments = db.query(FinancialCommitment).filter(FinancialCommitment.user_id == current_user.id).all()
    payload = {
        "exported_at": datetime.utcnow().isoformat(),
        "user": {
            "id": current_user.id,
            "email": current_user.email,
            "phone": current_user.phone,
            "full_name": current_user.full_name,
        },
        "accounts": [{"id": item.id, "name": item.name, "type": item.type, "opening_balance": str(item.opening_balance)} for item in accounts],
        "transactions": [{"id": item.id, "type": item.type, "category": item.category, "amount": str(item.amount), "currency": item.currency, "description": item.description, "date": item.transaction_date.isoformat() if item.transaction_date else None} for item in txs],
        "savings_goals": [{"id": item.id, "name": item.name, "target": str(item.target_amount), "current": str(item.current_amount)} for item in goals],
        "debts": [{"id": item.id, "name": item.name, "type": item.debt_type, "outstanding": str(item.outstanding_principal)} for item in debts],
        "commitments": [{"id": item.id, "name": item.name, "amount": str(item.amount), "type": item.commitment_type} for item in commitments],
    }
    write_audit(db, current_user.id, "export", "personal_data")
    db.commit()
    return JSONResponse(payload, headers={"Content-Disposition": "attachment; filename=mani-personal-data.json"})


@app.post("/api/privacy/delete")
async def delete_account(payload: DeleteAccountRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(payload.password, current_user.password_hash):
        raise HTTPException(status_code=401, detail="Password confirmation is required")
    user_id = current_user.id
    for model in (
        AIInsight, AuditLog, Bill, Budget, Category, DebtRepayment, Debt,
        FinancialCommitment, NotificationPreference, PaymentRecord, Receipt,
        SavingsGoal, Transaction, Account,
    ):
        db.query(model).filter(model.user_id == user_id).delete(synchronize_session=False)
    db.query(User).filter(User.id == user_id).delete(synchronize_session=False)
    db.commit()
    return {"status": "deleted"}
