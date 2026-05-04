from pydantic import BaseModel


class QuotaSummary(BaseModel):
    daily_limit: int
    used: int
    remaining: int
