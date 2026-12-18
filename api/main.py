"""Planner API for the React frontend. Thin layer over db.service and conflicts.actions."""

import os
from contextlib import asynccontextmanager
from datetime import date as Date

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from conflicts import actions
from conflicts.engine import run_conflict_checks
from db import database, service


@asynccontextmanager
async def lifespan(_app):
    database.init_db()
    yield


app = FastAPI(title="Wedding Planner Memory Agent", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


class NewWedding(BaseModel):
    name: str
    date: Date | None = None
    venue: str | None = None
    guest_count: int | None = None
    budget: float | None = None
    faq: dict = {}


class Choice(BaseModel):
    option_idx: int


def _act(fn, *args):
    try:
        return fn(*args)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except ValueError as e:
        raise HTTPException(409, str(e)) from None


@app.get("/weddings")
def weddings():
    return service.list_weddings()


@app.post("/weddings")
def create_wedding(w: NewWedding):
    wedding, link = service.create_wedding(**w.model_dump())
    return {"wedding": wedding, "invite_link": link}


@app.get("/conflicts")
def all_conflicts(top: int = 3):
    return service.top_conflicts(None, top)


@app.get("/weddings/{wedding_id}/conflicts")
def conflicts(wedding_id: int, top: int = 3):
    return service.top_conflicts(wedding_id, top)


@app.post("/weddings/{wedding_id}/checks")
def checks(wedding_id: int):
    return run_conflict_checks(wedding_id)


@app.get("/weddings/{wedding_id}/bookings")
def bookings(wedding_id: int, status: str | None = None):
    return service.bookings(wedding_id, status)


@app.get("/weddings/{wedding_id}/facts")
def facts(wedding_id: int):
    return service.live_facts(wedding_id)


@app.get("/weddings/{wedding_id}/changes")
def changes(wedding_id: int):
    return service.change_log(wedding_id)


@app.post("/conflicts/{conflict_id}/approve")
def approve_conflict(conflict_id: int, choice: Choice):
    return _act(actions.resolve_conflict, conflict_id, choice.option_idx)


@app.post("/conflicts/{conflict_id}/reject")
def reject_conflict(conflict_id: int):
    return _act(actions.reject_conflict, conflict_id)


@app.post("/bookings/{booking_id}/approve")
def approve_booking(booking_id: int):
    return _act(actions.approve_booking, booking_id)


@app.post("/bookings/{booking_id}/reject")
def reject_booking(booking_id: int):
    return _act(actions.reject_booking, booking_id)
