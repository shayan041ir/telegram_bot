from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    bot_token: str
    database_url: str = "mysql+asyncmy://filmshop:change_me@127.0.0.1:3306/filmshop"
    admin_ids: str = ""
    legacy_coin_toman: int | None = None
    web_password: str = ""
    shop_name: str = "فروشگاه فیلم"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    @property
    def admins(self) -> set[int]:
        return {int(x.strip()) for x in self.admin_ids.split(",") if x.strip()}


settings = Settings()


def web_ticket(admin_id):
    from itsdangerous import URLSafeTimedSerializer

    return URLSafeTimedSerializer(settings.web_password, salt="web-admin-login").dumps(
        admin_id
    )
