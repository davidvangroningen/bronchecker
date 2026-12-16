from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .models import CheckRequest, CheckResponse
from .pipeline import Engine, check_all

BASE = Path(__file__).resolve().parent.parent
templates = Jinja2Templates(directory=str(BASE / "templates"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Modellen laden kan even duren; doe dat buiten de event loop.
    app.state.engine = await asyncio.to_thread(Engine.load)
    yield


app = FastAPI(title="BronChecker", version="0.1.0", lifespan=lifespan)
# Eigen iconen (moon.png, sun.png); de app start ook als de map ontbreekt
(BASE / "icons").mkdir(exist_ok=True)
app.mount("/icons", StaticFiles(directory=str(BASE / "icons")), name="icons")


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    eng: Engine = request.app.state.engine
    return templates.TemplateResponse(request, "index.html", {"judge": eng.judge.name, "note": eng.note})


@app.post("/api/check", response_model=CheckResponse)
async def api_check(req: CheckRequest, request: Request) -> CheckResponse:
    return await check_all(request.app.state.engine, req)


@app.get("/api/health")
async def health(request: Request):
    eng: Engine = request.app.state.engine
    return {"status": "ok", "judge": eng.judge.name, "retriever": eng.retriever.name}