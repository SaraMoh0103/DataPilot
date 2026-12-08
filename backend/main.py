import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from database import Base, engine
import models  # noqa: F401  (registers the tables)
from ingestion.datasets import router as datasets_router
from cleaning.clean_routes import router as clean_router
from cleaning.routes import router as cleaning_router
from dashboards.routes import router as dashboard_router
from ingestion.upload import router as upload_router
from profiling.routes import router as profile_router
from reports.routes import router as export_router

# Show DataPilot's own log lines (which LLM answered, fallback warnings) in the terminal.
logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("datapilot").setLevel(logging.INFO)

Base.metadata.create_all(bind=engine)

app = FastAPI(title="DataPilot")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(upload_router)
app.include_router(datasets_router)
app.include_router(profile_router)
app.include_router(cleaning_router)
app.include_router(clean_router)
app.include_router(export_router)
app.include_router(dashboard_router)

@app.get("/health")
def health():
    return {"status": "ok"}