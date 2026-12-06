import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from database import Base, engine
import models  # noqa: F401  (registers the tables)

# Show DataPilot's own log lines (which LLM answered, fallback warnings) in the terminal,
# without turning on noisy INFO logs from other libraries.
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


@app.get("/health")
def health():
    return {"status": "ok"}