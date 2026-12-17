"""Serve one supervised simulation clock for the hall and the robot."""

import argparse
import asyncio
import logging
import sys
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contract import load
from server.facility import Facility, HZ as FACILITY_HZ
from sim import Gripper, read_replay

SPEC = load()
LOW, HIGH = SPEC["joints"][0]["limits"]
HZ = SPEC["solver"]["stream_hz"]


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: float = Field(ge=LOW, le=HIGH, allow_inf_nan=False, strict=True)


class Door(BaseModel):
    model_config = ConfigDict(extra="forbid")
    open: StrictBool


def create_app(replay: Path | None = None):
    source = "replay" if replay else "mujoco"

    @asynccontextmanager
    async def lifespan(api):
        frames = read_replay(replay) if replay else None
        sim = None if replay else Gripper()
        state = api.state
        state.sim = sim
        state.facility = Facility()
        state.updated = asyncio.Condition()
        state.tick = -1
        state.failed = False

        async def clock():
            loop = asyncio.get_running_loop()
            deadline = loop.time()
            try:
                while True:
                    tick = state.tick + 1
                    frame = frames[tick % len(frames)] if frames else sim.step()
                    async with state.updated:
                        if tick % (HZ // FACILITY_HZ) == 0:
                            target = None if replay else float(sim.data.ctrl[0])
                            state.hall = state.facility.frame(tick / HZ, target)
                        state.frame = frame
                        state.tick = tick
                        state.updated.notify_all()
                    deadline = max(loop.time(), deadline + 1 / HZ)
                    await asyncio.sleep(deadline - loop.time())
            except Exception:
                logging.exception("Simulation clock stopped")
            finally:
                async with state.updated:
                    state.failed = True
                    state.updated.notify_all()

        state.clock = asyncio.create_task(clock())
        try:
            async with state.updated:
                await state.updated.wait_for(lambda: state.tick >= 0 or state.failed)
            yield
        finally:
            state.clock.cancel()
            with suppress(asyncio.CancelledError):
                await state.clock

    api = FastAPI(lifespan=lifespan)

    def running():
        if api.state.failed or api.state.clock.done():
            raise HTTPException(503, "Simulation clock stopped")

    def writable():
        running()
        if replay:
            raise HTTPException(409, "Replay is read-only")

    @api.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        # The input may contain an infinity. Never echo it to JSONResponse.
        return JSONResponse({"detail": "Invalid request"}, status_code=422)

    @api.get("/health")
    async def health():
        running()
        return {"ok": True, "source": source, "hz": HZ}

    @api.post("/cmd")
    async def command(cmd: Command):
        writable()
        api.state.sim.set_target(cmd.target)
        return {"target": cmd.target}

    @api.get("/api/layout")
    async def layout():
        return api.state.facility.layout

    @api.get("/api/racks/{rack_id}")
    async def rack(rack_id: str):
        running()
        item = api.state.facility.racks.get(rack_id)
        if item is None:
            raise HTTPException(404, "Unknown rack")
        return {**item, "telemetry": api.state.hall["racks"][rack_id]}

    @api.put("/api/doors/{door_id}")
    async def door(door_id: str, change: Door):
        writable()
        doors = api.state.facility.doors
        if door_id not in doors:
            raise HTTPException(404, "Unknown door")
        doors[door_id] = change.open
        return {"id": door_id, "open": change.open}

    async def stream(ws, field, stride):
        await ws.accept()
        state = api.state
        last = -1
        try:
            while True:
                async with state.updated:
                    await state.updated.wait_for(lambda: state.failed or state.tick // stride != last)
                    if state.failed:
                        await ws.close(code=1011)
                        return
                    last = state.tick // stride
                    frame = getattr(state, field)
                await ws.send_json(frame)
        except (WebSocketDisconnect, OSError):
            return

    @api.websocket("/ws/state")
    async def robot(ws: WebSocket):
        await stream(ws, "frame", 1)

    @api.websocket("/ws/facility")
    async def facility(ws: WebSocket):
        await stream(ws, "hall", HZ // FACILITY_HZ)

    return api


app = create_app()


if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run(create_app(args.replay), host=args.host, port=args.port)
