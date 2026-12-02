# FilmShopBot

Starter project for a Telegram film shop using Python, Aiogram 3, SQLAlchemy async and MySQL.

## Phase 1 includes
- Aiogram bot startup
- `/start` command
- Main reply-keyboard menu
- User registration/update in MySQL
- Minimal FastAPI admin API health endpoint

## Important payment policy
Films and access to digital film content are digital goods/services. Telegram's Bot Platform Developer Terms require digital goods sold inside Telegram bots and Mini Apps to be paid exclusively with Telegram Stars (`XTR`). Do not enable manual bank transfer for digital purchases inside the bot. This starter therefore does not implement manual payment. The payment layer will be added with Stars in a later phase.

## Requirements
- Python 3.12+
- MySQL 8+
- A Telegram bot token from @BotFather

## Setup (Windows PowerShell)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and set `BOT_TOKEN`, `DATABASE_URL`, and your Telegram numeric ID in `ADMIN_IDS`.

Create the database and user in MySQL:

```sql
CREATE DATABASE filmshop CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'filmshop'@'localhost' IDENTIFIED BY 'YOUR_PASSWORD';
GRANT ALL PRIVILEGES ON filmshop.* TO 'filmshop'@'localhost';
FLUSH PRIVILEGES;
```

Run the bot:

```powershell
python bot.py
```

Run the admin API in another terminal:

```powershell
uvicorn web_admin:app --reload
```

Then visit `http://127.0.0.1:8000/health`.

## Project structure

```text
FilmShopBot/
  bot.py
  config.py
  database.py
  models.py
  handlers/
  keyboards/
  web_admin.py
  requirements.txt
  .env.example
```

## Next development phases
1. Categories and product catalogue
2. Product details and search
3. Orders and Telegram Stars payment
4. Private-channel delivery with single-use invite links
5. Admin bot workflows
6. Web admin authentication, dashboard and reports
7. Wallet/coin ledger, support, audit logs and deployment

## Security notes
- Never commit `.env` or expose the bot token.
- Add database migrations with Alembic before production.
- Protect admin routes with authentication and role checks before exposing the web panel.
- Make order/payment/delivery operations idempotent.
- Only distribute films and media for which you have the necessary rights.
