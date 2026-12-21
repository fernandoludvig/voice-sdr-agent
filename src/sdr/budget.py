from collections import Counter
from collections.abc import Callable
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .config import Company

TZ = ZoneInfo("America/Sao_Paulo")
CLOSED_MESSAGE = "No momento não estamos atendendo por aqui. Por favor, tente de novo amanhã."


class Budget:
    """Per-caller and daily-dollar caps, shared by phone and browser calls in one worker process.

    shortcut: state lives in memory, so a worker restart resets the counters; persist it (file/Redis)
    if there is more than one worker or restarts become frequent. The TTS quota itself is enforced by the
    provider's free plan (no card on file), so a reset can silence the demo but never spend money.
    """

    def __init__(self, company: Company, clock: Callable[[], datetime]) -> None:
        self.company = company
        self.clock = clock
        self._day: date | None = None
        self._calls: Counter[str] = Counter()
        self._spent = 0.0
        self._month: tuple[int, int] | None = None
        self._tts_chars = 0

    def _roll(self) -> None:
        today = self.clock().astimezone(TZ).date()
        if today != self._day:
            self._day, self._calls, self._spent = today, Counter(), 0.0
        if (today.year, today.month) != self._month:  # the TTS free quota is monthly
            self._month, self._tts_chars = (today.year, today.month), 0

    def admit(self, caller: str) -> bool:
        """Counts the call when admitted, so simultaneous calls from one number also hit the limit."""
        self._roll()
        ok = (
            self._spent < self.company.daily_usd_cap
            and self._tts_chars < self.company.monthly_tts_chars
            and self._calls[caller] < self.company.calls_per_caller_per_day
        )
        if ok:
            self._calls[caller] += 1
        return ok

    def record_call(self, caller: str, seconds: float, tts_chars: int = 0) -> None:
        self._roll()
        self._spent += seconds / 60 * self.company.usd_per_minute
        self._tts_chars += tts_chars

    def call_deadline(self, start: datetime) -> datetime:
        return start + timedelta(seconds=self.company.max_call_seconds)
