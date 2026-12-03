from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "natAsterisk"
    session_secret: str = "dev-session-secret-change-me"
    database_url: str = "sqlite+aiosqlite:////data/nationalpbx.sqlite3"

    ari_url: str = "http://asterisk:8088/ari"
    ari_user: str = "national"
    ari_password: str = "national-ari-dev"
    ari_app_ivr: str = "national-ivr"
    ari_app_hold: str = "national-hold"
    ari_app_agent: str = "national-agent"
    ari_app_supervisor: str = "national-supervisor"
    ari_app_rwi: str = "national-rwi"

    turn_user: str = "national"
    turn_password: str = "national-turn-dev"
    public_http_host: str = "localhost"
    public_http_port: int = 18080
    asterisk_ws_url: str = "ws://localhost:8089/ws"

    hud_session_ttl_hours: int = 12
    hud_cookie_name: str = "nationalpbx_hud_session"
    csrf_cookie_name: str = "csrf_token"
    supervisors: str = "801"  # comma-separated extensions

    api_tokens: str = "docker-dev-external-api-token:cdr:read,transcript:read,call:originate;docker-dev-readonly-token:cdr:read,transcript:read"
    rwi_tokens: str = "rwi-dev-token:call,queue,conference"

    chat_rate_limit_per_min: int = 30
    chat_retention_days: int = 365
    blast_ttl_seconds: int = 300

    @property
    def supervisor_set(self) -> set[str]:
        return {s.strip() for s in self.supervisors.split(",") if s.strip()}

    @property
    def public_base_url(self) -> str:
        return f"http://{self.public_http_host}:{self.public_http_port}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
