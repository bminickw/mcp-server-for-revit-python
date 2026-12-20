from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api import auth, ingest, production, reference
from .core.config import get_settings
from .core.database import Base, SessionLocal, engine
from .services.seed import seed_demo, seed_reference

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_reference(db)
        if settings.seed_demo:
            seed_demo(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Fabrication tracking from Revit model to shop floor to field, by Spatial BIM.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)

API = "/api/v1"
app.include_router(auth.router, prefix=API, tags=["auth & users"])
app.include_router(reference.router, prefix=API, tags=["settings"])
app.include_router(production.router, prefix=API, tags=["production"])
app.include_router(ingest.router, prefix=API, tags=["revit ingest"])


@app.get("/api/health")
def health():
    return {"status": "ok", "app": settings.app_name}
