import uuid
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, status
from fastapi.responses import JSONResponse

from src.app.api.dependencies import AuthDep, SessionDep
from src.app.api.v1.schemas import PaymentCreate, PaymentResponse
from src.app.services.payment_service import create_payment, get_payment_by_id

router = APIRouter(prefix="/payments", tags=["payments"])


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=PaymentResponse,
    responses={200: {"model": PaymentResponse}},
)
async def create_payment_endpoint(
    body: PaymentCreate,
    session: SessionDep,
    _auth: AuthDep,
    idempotency_key: Annotated[str, Header(min_length=1, max_length=255)],
) -> JSONResponse:
    webhook_url = str(body.webhook_url) if body.webhook_url else None

    payment, created = await create_payment(
        session,
        amount=body.amount,
        currency=body.currency,
        description=body.description,
        metadata=body.metadata,
        webhook_url=webhook_url,
        idempotency_key=idempotency_key,
    )

    response = PaymentResponse.model_validate(payment)
    http_status = status.HTTP_202_ACCEPTED if created else status.HTTP_200_OK
    return JSONResponse(content=response.model_dump(mode="json"), status_code=http_status)


@router.get("/{payment_id}", response_model=PaymentResponse)
async def get_payment_endpoint(
    payment_id: uuid.UUID,
    session: SessionDep,
    _auth: AuthDep,
) -> PaymentResponse:
    payment = await get_payment_by_id(session, payment_id)
    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Payment {payment_id} not found",
        )
    return PaymentResponse.model_validate(payment)
