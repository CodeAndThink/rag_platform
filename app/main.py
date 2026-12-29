import json
import logging
import time
import asyncio
from contextlib import asynccontextmanager, suppress
from uuid import UUID, uuid4

import psycopg
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from app import logs
from app.auth import Principal, current_asker, jwt_secret, router as auth_router
from app.config import VERSION, Settings, check_config, load_config
from app.errors import ApiError, ErrorResponse, handle, install, to_api_error
from app.guests import address_key, take_guest_question
from app.pipeline import Pipeline
from app.schemas import QueryRequest, QueryResponse
from app.document_api import router as document_router
from app.structured_api import router as structured_router
from app.structured_query import StructuredQuery
from app.user_api import router as user_router



@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = Settings()
    logs.configure(settings.log_level)
    # Before the models: a mistake should show at once.
    if files := check_config():
        logging.getLogger(__name__).info("CONFIG_DIR changes %s", ", ".join(files))
    if settings.preload_models:
        await asyncio.to_thread(pipeline.local.preload)
    yield


app = FastAPI(title="RAG Platform", version=VERSION, lifespan=lifespan,
              responses={422: {"model": ErrorResponse}, "default": {"model": ErrorResponse}})
install(app)
app.include_router(auth_router)
app.include_router(user_router)
app.include_router(document_router)
app.include_router(structured_router)
pipeline = Pipeline()
app.state.structured = StructuredQuery(pipeline.llm, pipeline.verifier)


@app.middleware("http")
async def request_duration(request, call_next):
    started = time.perf_counter()
    try:
        request.state.trace_id = str(UUID(request.headers.get("X-Request-ID", "")))
    except ValueError:
        request.state.trace_id = str(uuid4())
    logs.trace_id.set(request.state.trace_id)
    try:
        response = await call_next(request)
    except Exception as exc:
        # Answer here: a response made outside the CORS middleware is unreadable for the browser.
        response = await handle(request, exc)
    response.headers["X-Request-ID"] = request.state.trace_id
    logging.getLogger(__name__).info("http method=%s path=%s status=%s seconds=%.3f",
                                    request.method, request.url.path, response.status_code,
                                    time.perf_counter() - started)
    return response


def cors_options(origins: str) -> dict:
    allowed = [item.strip().rstrip("/") for item in origins.split(",") if item.strip()]
    if any("*" in item for item in allowed):
        raise ValueError("CORS_ORIGINS needs exact addresses, not *")
    return {"allow_origins": allowed, "allow_methods": ["GET", "POST", "PATCH"],
            "allow_headers": ["Authorization", "Content-Type", "X-Request-ID"],
            "expose_headers": ["X-Request-ID", "X-Total-Count", "Retry-After", "Content-Disposition"]}


# Added last so that it wraps every other middleware.
app.add_middleware(CORSMiddleware, **cors_options(Settings().cors_origins))


@app.get("/health/live")
def live():
    return {"status": "alive"}


@app.get("/health/ready")
def ready():
    settings = Settings()
    load_config("models.yaml")
    try:
        with pipeline.repo.connect() as conn:
            conn.execute("SELECT 1").fetchone()
    except psycopg.Error:
        raise ApiError("SERVICE_NOT_READY")
    if not settings.groq_api_key:
        raise ApiError("MODEL_CONFIGURATION_ERROR")
    jwt_secret()
    return {"status": "ready"}


def check_scope(request: QueryRequest, user: Principal) -> None:
    """Guests cannot list documents, so they cannot pick or probe them either."""
    if user.is_guest and request.filters is not None:
        raise ApiError("UNAUTHENTICATED")


async def count_guest(user: Principal, http_request: Request) -> None:
    """Call after every other check, so that only questions that reach the models count."""
    if not user.is_guest:
        return
    settings = Settings()
    address = None
    if settings.guest_address_daily_limit is not None:
        # uvicorn reads the address from X-Forwarded-For, and only when a proxy on this machine sent it.
        address = address_key(http_request.client.host if http_request.client else "", jwt_secret())
    await asyncio.to_thread(take_guest_question, pipeline.repo, settings.guest_daily_limit,
                            address, settings.guest_address_daily_limit)


def readable_by(user: Principal, result: QueryResponse) -> QueryResponse:
    return result.model_copy(update={"citations": []}) if user.is_guest else result


async def execute(request: QueryRequest, http_request: Request, user: Principal) -> QueryResponse:
    if Pipeline.token_count(request.question) > 512:
        raise ApiError("QUESTION_TOO_LONG")
    await count_guest(user, http_request)
    filters = request.filters.model_dump(exclude_none=True) if request.filters else None
    return await pipeline.query(request.question, http_request.state.trace_id, filters,
                                include_private=user.is_admin)


@app.post("/v1/query", response_model=QueryResponse)
async def query(request: QueryRequest, http_request: Request, user: Principal = Depends(current_asker)):
    check_scope(request, user)
    return readable_by(user, await execute(request, http_request, user))


@app.post("/v1/query/stream")
async def stream(request: QueryRequest, http_request: Request, user: Principal = Depends(current_asker)):
    check_scope(request, user)
    trace_id = http_request.state.trace_id
    if Pipeline.token_count(request.question) > 512:
        raise ApiError("QUESTION_TOO_LONG")
    await count_guest(user, http_request)

    async def events():
        def event(name: str, data: dict) -> str:
            return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

        queue = asyncio.Queue()

        async def delta(text: str):
            await queue.put(("delta", {"text": text}))

        async def run():
            try:
                filters = request.filters.model_dump(exclude_none=True) if request.filters else None
                result = await pipeline.query(request.question, trace_id, filters, on_delta=delta,
                                              include_private=user.is_admin)
                await queue.put(("result", readable_by(user, result)))
            except Exception as exc:
                error = to_api_error(exc)
                logging.getLogger(__name__).error("Stream failed code=%s cause=%s trace_id=%s",
                                                  error.code, type(exc).__name__, trace_id)
                await queue.put(("error", error.body(trace_id)))

        task = asyncio.create_task(run())
        try:
            yield event("meta", {"trace_id": trace_id})
            while True:
                try:
                    name, data = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if name == "result":
                    yield event("answer", {"text": data.answer})
                    yield event("citations", {"items": [item.model_dump() for item in data.citations]})
                    yield event("done", {"status": data.status})
                    break
                yield event(name, data)
                if name == "error":
                    break
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    return StreamingResponse(events(), media_type="text/event-stream")
