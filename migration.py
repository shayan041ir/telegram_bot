"""Idempotent DDL followed by a single transaction for financial conversion."""

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Integer, inspect, select, text

from config import settings
from models import (
    Admin,
    Base,
    BotOptions,
    Invite,
    Ledger,
    Migration,
    Order,
    Payment,
    Product,
    Receipt,
    Shop,
    User,
    Wallet,
)


def schema(conn):
    tables = set(inspect(conn).get_table_names())
    finished = "schema_versions" in tables and conn.scalar(
        text("SELECT COUNT(*) FROM schema_versions WHERE version='toman-v1'")
    )
    if not finished and not (
        settings.legacy_coin_toman and 1 <= settings.legacy_coin_toman <= 2_147_483_647
    ):
        for table, names in [
            ("products", ("price_stars", "price_coins", "price_toman")),
            ("users", ("coin_balance",)),
            ("orders", ("price",)),
            ("wallet_transactions", ("delta",)),
            ("payment_requests", ("coins",)),
        ]:
            if table in tables:
                columns = {c["name"] for c in inspect(conn).get_columns(table)}
                for col in names:
                    if col in columns and conn.scalar(
                        text(f"SELECT 1 FROM {table} WHERE {col} <> 0 LIMIT 1")
                    ):
                        raise ValueError(
                            "قبل از ارتقا LEGACY_COIN_TOMAN را به ارزش هر سکه قبلی به تومان تنظیم کنید."
                        )
    if "products" in tables:
        cols = {c["name"] for c in inspect(conn).get_columns("products")}
        for name in ("price_stars", "price_coins"):
            if name in cols:
                conn.execute(
                    text(f"ALTER TABLE products RENAME COLUMN {name} TO price_toman")
                )
    if "payment_requests" in tables:
        col = next(
            c
            for c in inspect(conn).get_columns("payment_requests")
            if c["name"] == "package_id"
        )
        if not col["nullable"]:
            op = Operations(MigrationContext.configure(conn))
            with op.batch_alter_table("payment_requests") as batch:
                batch.alter_column("package_id", existing_type=Integer(), nullable=True)
    for model, fields in [
        (Product, ["link"]),
        (Shop, ["presets"]),
        (Order, ["category", "links", "method"]),
        (
            Payment,
            [
                "kind",
                "product_id",
                "title",
                "category",
                "link",
                "attempt",
                "credit",
                "submitted_at",
            ],
        ),
    ]:
        if model.__tablename__ not in tables:
            continue
        existing = {c["name"] for c in inspect(conn).get_columns(model.__tablename__)}
        op = Operations(MigrationContext.configure(conn))
        for name in fields:
            if name not in existing:
                op.add_column(model.__tablename__, model.__table__.c[name]._copy())
    Base.metadata.create_all(conn)


async def convert(s):
    if not await s.get(Migration, "toman-v1"):
        monetary = [
            (Product, Product.price_toman),
            (Order, Order.price),
            (User, User.coin_balance),
            (Ledger, Ledger.delta),
            (Payment, Payment.coins),
        ]
        rate = settings.legacy_coin_toman
        for model, field in monetary:
            exists = await s.scalar(select(model.id).where(field != 0).limit(1))
            if exists and not (rate and 1 <= rate <= 2_147_483_647):
                raise ValueError(
                    "برای تبدیل داده‌های قبلی، LEGACY_COIN_TOMAN را به ارزش صحیح هر سکه به تومان تنظیم کنید."
                )
            if rate and await s.scalar(
                select(model.id)
                .where(
                    (field > 2_147_483_647 // rate) | (field < -(2_147_483_647 // rate))
                )
                .limit(1)
            ):
                raise ValueError(
                    "مقدار تبدیل‌شده بزرگ‌تر از ظرفیت ستون است. داده‌ها و نرخ را بررسی کنید."
                )
        rate = rate or 1
        for user in await s.scalars(select(User)):
            balance = user.coin_balance * rate
            s.add(Wallet(telegram_id=user.telegram_id, balance=balance))
            if balance and not await s.scalar(
                select(Ledger.id).where(Ledger.user_id == user.id).limit(1)
            ):
                s.add(
                    Ledger(
                        user_id=user.id,
                        delta=user.coin_balance,
                        reference=f"opening:{user.id}",
                        note="مانده انتقالی",
                    )
                )
        await s.flush()
        for model, field in [
            (Product, Product.price_toman),
            (Order, Order.price),
            (Ledger, Ledger.delta),
        ]:
            await s.execute(model.__table__.update().values({field.key: field * rate}))
        for order in await s.scalars(select(Order)):
            # Later invitations may belong to a newer version of the product.
            order.links = await s.scalar(
                select(Invite.url)
                .where(Invite.order_id == order.id)
                .order_by(Invite.id)
                .limit(1)
            )
            order.category = "ثبت‌نشده در نسخهٔ قدیمی"
        for p in await s.scalars(select(Payment)):
            p.credit = p.coins * rate
            if p.receipt and p.unique_photo:
                s.add(
                    Receipt(
                        payment_id=p.id,
                        attempt=1,
                        file_id=p.receipt,
                        photo_key=p.unique_photo,
                    )
                )
        s.add(Migration(version="toman-v1", rate=rate))
    if not await s.get(Shop, 1):
        s.add(Shop(id=1))
    current = set(await s.scalars(select(Admin.telegram_id)))
    for tg in current - settings.admins:
        await s.delete(await s.get(Admin, tg))
    for tg in settings.admins - current:
        s.add(Admin(telegram_id=tg))
    if not await s.get(BotOptions, 1):
        s.add(BotOptions(id=1))
    if not await s.get(Migration, "communication-v1"):
        s.add(Migration(version="communication-v1", rate=1))
