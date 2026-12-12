import os
from fastapi import FastAPI, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from backend.routers import ingest, traces, summary, incidents
from backend.middleware import PayloadLimitMiddleware
from backend.security import AuthenticationMiddleware, protected
from backend.database import get_db
from starlette.responses import JSONResponse

# Schema changes are applied explicitly with Alembic, never on application import.

app = FastAPI(
    title="TraceStory",
    description="Converts unreadable distributed traces into plain-English summaries",
    version="1.0.0"
)

frontend_origin = os.getenv("FRONTEND_ORIGIN", "http://localhost:3000")
allow_origins = [origin.strip() for origin in frontend_origin.split(",")] if frontend_origin else ["http://localhost:3000"]

app.add_middleware(PayloadLimitMiddleware)
app.add_middleware(AuthenticationMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(ingest.router, prefix="/api", tags=["Ingest"], dependencies=[Depends(protected)])
app.include_router(traces.router, prefix="/api", tags=["Traces"], dependencies=[Depends(protected)])
app.include_router(summary.router, prefix="/api", tags=["Summary"], dependencies=[Depends(protected)])
app.include_router(incidents.router, prefix="/api", tags=["Incidents"], dependencies=[Depends(protected)])


@app.get("/ready")
def ready(request: Request, db=Depends(get_db)):
    from backend.readiness import check_ready
    ok, response = check_ready(db, request.client.host if request.client else "")
    return JSONResponse(response, status_code=200 if ok else 503)

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/")
def root():
    return {"message": "TraceStory is running"}
