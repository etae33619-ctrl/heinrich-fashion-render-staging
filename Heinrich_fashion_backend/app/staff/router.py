from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db_session
from app.staff.auth import logout, password_login, request_session, start_totp_enrollment, verify_totp

router = APIRouter(prefix="/staff/auth", tags=["staff-auth"])


class LoginInput(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=1, max_length=256)


class TotpInput(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")


@router.post("/login")
def login(body: LoginInput, request: Request, response: Response, session: Session = Depends(get_db_session)):
    return password_login(session, str(body.email), body.password, request, response)


@router.get("/session")
def current_session(request: Request, session: Session = Depends(get_db_session)):
    return request_session(session, request)


@router.post("/totp/enroll")
def totp_enroll(request: Request, session: Session = Depends(get_db_session)):
    return start_totp_enrollment(session, request)


@router.post("/totp/verify")
def totp_verify(body: TotpInput, request: Request, response: Response, session: Session = Depends(get_db_session)):
    return verify_totp(session, request, body.code, response)


@router.post("/logout")
def sign_out(request: Request, response: Response, session: Session = Depends(get_db_session)):
    return logout(session, request, response)
