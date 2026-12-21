"""AWS Lambda notifier endpoints under /api/v1/lambda.

Invokes the configured `cda-deployment-notifier` Lambda function via AwsProvider
and records every invocation in SQLite. Refuses honestly with 503 when AWS
credentials/profile are not configured (never fakes a real Lambda invocation).
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_lambda_function_name
from app.core.database import get_db
from app.models import Deployment, LambdaInvocation
from app.providers.aws import AwsNotConfiguredError, build_aws_provider
from app.schemas.api import LambdaInvocationResponse, LambdaInvokeRequest
from app.services.audit import record_event

router = APIRouter(prefix="/lambda", tags=["lambda"])


@router.post("/invoke", response_model=LambdaInvocationResponse, status_code=status.HTTP_201_CREATED)
def invoke_lambda(
    payload: LambdaInvokeRequest,
    db: Session = Depends(get_db),
) -> LambdaInvocation:
    """Invoke the AWS Lambda notifier function and persist the invocation record."""
    if payload.deployment_id is not None:
        dep = db.get(Deployment, payload.deployment_id)
        if not dep:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Deployment '{payload.deployment_id}' not found.",
            )

    function_name = payload.function_name or get_lambda_function_name()
    provider = build_aws_provider()

    if not provider.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "AWS: not configured (no IAM credentials or AWS_PROFILE set). "
                "See docs/setup-aws.md. No Lambda function was invoked."
            ),
        )

    lambda_payload = {
        "deployment_id": payload.deployment_id or "manual-test",
        "status": str(payload.payload.get("status", "test")),
        "message": str(
            payload.payload.get("message", "Manual test invocation from dashboard.")
        ),
    }

    invocation = LambdaInvocation(
        deployment_id=payload.deployment_id,
        function_name=function_name,
        payload=lambda_payload,
        status="pending",
    )
    db.add(invocation)
    db.flush()

    try:
        response = provider.invoke_notifier(function_name, lambda_payload)
        invocation.response_payload = response
        invocation.status = "succeeded" if response.get("ok", True) else "failed"
        if not response.get("ok", True):
            invocation.error_message = str(response.get("error", "Lambda returned ok=false"))
    except AwsNotConfiguredError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    except Exception as exc:
        invocation.status = "failed"
        invocation.error_message = str(exc)[:500]

    if payload.deployment_id is not None:
        record_event(
            db,
            payload.deployment_id,
            "lambda_invoked",
            f"Lambda '{function_name}' invocation finished with status '{invocation.status}'.",
            details={"invocation_id": invocation.id, "status": invocation.status},
        )
    db.commit()
    db.refresh(invocation)
    return invocation


@router.get("/invocations", response_model=list[LambdaInvocationResponse])
def list_lambda_invocations(
    deployment_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[LambdaInvocation]:
    stmt = select(LambdaInvocation).order_by(LambdaInvocation.invoked_at.desc())
    if deployment_id is not None:
        stmt = stmt.where(LambdaInvocation.deployment_id == deployment_id)
    return list(db.scalars(stmt).all())
