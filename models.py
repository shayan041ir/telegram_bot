from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    first_name: Mapped[str] = mapped_column(String(128), default="")
    last_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    coin_balance: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    title: Mapped[str] = mapped_column(String(120), unique=True)

    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    products: Mapped[list["Product"]] = relationship(back_populates="category")


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"), index=True)

    title: Mapped[str] = mapped_column(String(180), index=True)

    description: Mapped[str] = mapped_column(Text, default="")

    price_toman: Mapped[int] = mapped_column(Integer)

    link: Mapped[str] = mapped_column(String(255), default="", server_default="")
    photo_file_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    category: Mapped["Category"] = relationship(back_populates="products")


class CoinPackage(Base):
    __tablename__ = "coin_packages"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    coins: Mapped[int]
    toman: Mapped[int]
    is_active: Mapped[bool] = mapped_column(default=True)


class Channel(Base):
    __tablename__ = "product_channels"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    chat_id: Mapped[int] = mapped_column(BigInteger)
    is_active: Mapped[bool] = mapped_column(default=True)


class Shop(Base):
    __tablename__ = "shop_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    card: Mapped[str] = mapped_column(String(16), default="")
    owner: Mapped[str] = mapped_column(String(120), default="")
    guide: Mapped[str] = mapped_column(
        String(500), default="پس از واریز، تصویر رسید را در همین چت بفرستید."
    )
    presets: Mapped[str] = mapped_column(
        String(160), default="50000,100000,500000", server_default="50000,100000,500000"
    )
    support: Mapped[str] = mapped_column(String(32), default="")


class Payment(Base):
    __tablename__ = "payment_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    package_id: Mapped[int | None] = mapped_column(ForeignKey("coin_packages.id"))
    coins: Mapped[int] = mapped_column(default=0)
    kind: Mapped[str] = mapped_column(
        String(12), default="topup", server_default="topup"
    )
    product_id: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(180), default="", server_default="")
    category: Mapped[str] = mapped_column(String(120), default="", server_default="")
    link: Mapped[str] = mapped_column(String(255), default="", server_default="")
    attempt: Mapped[int] = mapped_column(default=1, server_default="1")
    credit: Mapped[int | None] = mapped_column(Integer)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime)
    toman: Mapped[int]
    bank: Mapped[str] = mapped_column(String(700))
    status: Mapped[str] = mapped_column(String(16), default="waiting", index=True)
    receipt: Mapped[str | None] = mapped_column(String(512))
    unique_photo: Mapped[str | None] = mapped_column(String(255), unique=True)
    reason: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("user_id", "product_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    title: Mapped[str] = mapped_column(String(180))
    price: Mapped[int]
    category: Mapped[str] = mapped_column(String(120), default="", server_default="")
    links: Mapped[str | None] = mapped_column(Text)
    method: Mapped[str] = mapped_column(
        String(12), default="wallet", server_default="wallet"
    )
    delivered: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Ledger(Base):
    __tablename__ = "wallet_transactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    delta: Mapped[int]
    note: Mapped[str] = mapped_column(String(300))
    reference: Mapped[str] = mapped_column(String(120), unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Audit(Base):
    __tablename__ = "admin_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(400))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Block(Base):
    __tablename__ = "blocked_users"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)


class Invite(Base):
    __tablename__ = "channel_invites"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("product_channels.id"))
    url: Mapped[str] = mapped_column(String(200), unique=True)
    expires: Mapped[datetime]


class Archived(Base):
    __tablename__ = "archived_items"
    kind: Mapped[str] = mapped_column(String(12), primary_key=True)
    item_id: Mapped[int] = mapped_column(primary_key=True)


class Wallet(Base):
    __tablename__ = "wallets"
    telegram_id: Mapped[int] = mapped_column(
        ForeignKey("users.telegram_id"), primary_key=True
    )
    balance: Mapped[int] = mapped_column(BigInteger, default=0)


class Admin(Base):
    __tablename__ = "admins"
    telegram_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)


class Receipt(Base):
    __tablename__ = "payment_receipts"
    __table_args__ = (UniqueConstraint("payment_id", "attempt"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payment_requests.id"))
    attempt: Mapped[int]
    file_id: Mapped[str] = mapped_column(String(512))
    photo_key: Mapped[str] = mapped_column(String(255), unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Migration(Base):
    __tablename__ = "schema_versions"
    version: Mapped[str] = mapped_column(String(40), primary_key=True)
    rate: Mapped[int]


class Draft(Base):
    __tablename__ = "conversation_drafts"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    state: Mapped[str | None] = mapped_column(String(100))
    data: Mapped[str] = mapped_column(Text, default="{}")


class SavedForm(Base):
    __tablename__ = "saved_admin_forms"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)


class BotOptions(Base):
    __tablename__ = "bot_options"
    id: Mapped[int] = mapped_column(primary_key=True)
    require_join: Mapped[bool] = mapped_column(default=False)
    support_on: Mapped[bool] = mapped_column(default=True)
    support_text: Mapped[str] = mapped_column(Text, default="")
    support_url: Mapped[str] = mapped_column(String(512), default="")
    report_on: Mapped[bool] = mapped_column(default=False)
    report_chat: Mapped[int | None] = mapped_column(BigInteger)
    report_template: Mapped[str] = mapped_column(Text, default="")
    send_interval: Mapped[int] = mapped_column(default=1)
    retry_until: Mapped[datetime | None]
    last_poll: Mapped[datetime | None]


class JoinChannel(Base):
    __tablename__ = "required_channels"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    chat_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    link: Mapped[str] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(default=True)


class Unreachable(Base):
    __tablename__ = "unreachable_chats"
    telegram_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)


class Campaign(Base):
    __tablename__ = "broadcasts"
    id: Mapped[int] = mapped_column(primary_key=True)
    admin: Mapped[int] = mapped_column(BigInteger)
    payload: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)


class DispatchItem(Base):
    __tablename__ = "telegram_outbox"
    __table_args__ = (UniqueConstraint("campaign_id", "target"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int | None] = mapped_column(
        ForeignKey("broadcasts.id"), index=True
    )
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), unique=True)
    target: Mapped[int] = mapped_column(BigInteger)
    payload: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    attempts: Mapped[int] = mapped_column(default=0)
    due: Mapped[datetime | None]
