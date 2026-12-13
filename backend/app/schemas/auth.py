from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


UserRole = Literal["user", "admin"]

OAuthProvider = Literal["github", "google"]


class UserRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    full_name: str = Field(min_length=2, max_length=100)


class UserLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    full_name: str
    role: UserRole
    is_active: bool
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(gt=0)


class AuthResponse(BaseModel):
    user: UserResponse
    token: TokenResponse


class OAuthUserInfo(BaseModel):
    provider: OAuthProvider
    provider_user_id: str = Field(min_length=1)
    email: EmailStr
    email_verified: bool
    full_name: str | None = None

class BrowserAuthResponse(BaseModel):
    user: UserResponse
    csrf_token: str
    expires_in: int = Field(gt=0)
    return_to: str = "/skills/new"
