# MANI

MANI is a personal finance app for tracking accounts, transactions, budgets, savings goals, bills, and spending insights. It includes a web dashboard, receipt handling, downloadable reports, and optional AI-assisted insights.

## Features

- Dashboard, accounts, transactions, budgets, savings goals, and bills
- Reports with CSV, Excel, and PDF export
- Receipt uploads and PDF receipts
- Optional email and phone verification
- Optional Gemini-powered assistant and insights
- Docker Compose deployment with Nginx

## Run locally

Requirements: Python 3.12 or later.

1. Create and activate a virtual environment:

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

2. Install dependencies and create your local configuration:

   ```powershell
   python -m pip install -r requirements.txt
   Copy-Item .env.example .env
   ```

3. Edit `.env` and set `SECRET_KEY` to a unique, random value. Configure optional integrations only if you use them.

4. Start the app:

   ```powershell
   uvicorn mani_app.app:app --reload
   ```

Open <http://localhost:8000>. The health check is at <http://localhost:8000/health>.

## Run with Docker Compose

Create `.env` from `.env.example`, set a unique `SECRET_KEY`, then run:

```powershell
docker compose up --build
```

The app is served through Nginx on port 80. The Compose configuration also expects a local `data` directory for persistent application files.

## Configuration

The app reads settings from environment variables or `.env`. See [.env.example](.env.example) for available settings, including:

- `SECRET_KEY` and `DATABASE_URL`
- Gemini API key and model
- SMTP settings for email verification
- Twilio settings for phone verification
- M-Pesa credentials and callback URL

Keep real credentials in `.env` or your deployment's secret manager; never commit them.

## Tests

Install the development dependencies and run the test suite:

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
```

## Data and privacy

Local databases, uploads, virtual environments, and `.env` files are excluded from Git. Back up or manage personal financial data separately from the source code.
