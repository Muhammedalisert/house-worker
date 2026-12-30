from pydantic import BaseModel


class MessageResponse(BaseModel):
    message: str


class UserSummary(BaseModel):
    id: int
    username: str
    full_name: str
    email: str
    role: str | None = None
