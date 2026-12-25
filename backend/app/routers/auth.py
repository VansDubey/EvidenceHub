from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from ..core.security import authenticate_user, create_access_token, get_current_user
from ..database import get_db
from ..models import User
from ..schemas.auth import CurrentUserResponse, TokenResponse


router = APIRouter(prefix="/api/v1", tags=["auth"])


def _issue_token(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
) -> TokenResponse:
    user = authenticate_user(db, form_data.username, form_data.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return TokenResponse(
        access_token=create_access_token(user),
        token_type="bearer",
    )


@router.post("/auth/token", response_model=TokenResponse)
def login_for_access_token(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Authenticate with OAuth2 password form and return a JWT bearer token."""
    return _issue_token(form_data=form_data, db=db)


@router.post("/auth/login", response_model=TokenResponse)
def login_alias(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Alias for OAuth2 password login returning a JWT bearer token."""
    return _issue_token(form_data=form_data, db=db)


def _format_current_user(current_user: User) -> CurrentUserResponse:
    return CurrentUserResponse(
        id=str(current_user.id),
        name=current_user.name,
        email=current_user.email,
        role=current_user.role,
    )


@router.get("/me", response_model=CurrentUserResponse)
def read_me(current_user: User = Depends(get_current_user)) -> CurrentUserResponse:
    """Return the currently authenticated user profile."""
    return _format_current_user(current_user)


@router.get("/auth/me", response_model=CurrentUserResponse)
def read_auth_me(current_user: User = Depends(get_current_user)) -> CurrentUserResponse:
    """Alias returning the currently authenticated user profile."""
    return _format_current_user(current_user)
