from typing import Annotated, Optional

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.config import settings
from src.app.database import get_session


async def verify_api_key(x_api_key: Annotated[Optional[str], Header()] = None) -> None:
    if x_api_key != settings.api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
        )


AuthDep = Annotated[None, Depends(verify_api_key)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
