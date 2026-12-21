import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import BaseModel


class Company(BaseModel):
    name: str
    product: str
    pipeline_name: str
    first_stage: str
    qualification: list[dict[str, str]]
    meeting_minutes: int = 30
    business_hours: tuple[str, str] = ("09:00", "18:00")
    business_days: list[int] = [0, 1, 2, 3, 4]
    slots_offered: int = 3
    slots_horizon_days: int = 5
    max_call_seconds: int = 300
    calls_per_caller_per_day: int = 3
    daily_usd_cap: float = 1.00
    usd_per_minute: float
    monthly_tts_chars: int = 20_000


def load_company(path: str | Path) -> Company:
    return Company.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


@dataclass(frozen=True)
class Settings:
    hubspot_token: str = ""
    rd_token: str = ""
    rd_mcp_url: str = "http://127.0.0.1:8080/mcp"
    transfer_number: str = ""
    anthropic_api_key: str = ""
    google_credentials_file: str = ""
    google_calendar_id: str = "primary"

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ.get
        return cls(
            hubspot_token=env("HUBSPOT_TOKEN", ""),
            rd_token=env("RDSTATION_CRM_TOKEN", ""),
            rd_mcp_url=env("RD_MCP_URL", cls.rd_mcp_url),
            transfer_number=env("TRANSFER_NUMBER", ""),
            anthropic_api_key=env("ANTHROPIC_API_KEY", ""),
            google_credentials_file=env("GOOGLE_CREDENTIALS_FILE", ""),
            google_calendar_id=env("GOOGLE_CALENDAR_ID", "primary"),
        )
