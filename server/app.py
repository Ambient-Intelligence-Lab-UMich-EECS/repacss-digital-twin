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
        # Keep the original stream and facility target contract unchanged.
        # Extra grippers have independent MuJoCo state and carry their own target.
        state.carts = {
            p["id"]: None if replay else Gripper()
            for p in state.facility.layout["plugins"]
            if p.get("joints") == "contract/parts.json" and p["stream"] == f'/ws/robots/{p["id"]}'
        }
        state.controlled = {p["id"] for p in state.facility.layout["plugins"]
                            if p.get("command") == f'/api/robots/{p["id"]}/cmd'}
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
                    carts = {key: frame if frames else dict(cart.step(), target=float(cart.data.ctrl[0]))
                             for key, cart in state.carts.items()}
                    async with state.updated:
                        if tick % (HZ // FACILITY_HZ) == 0:
                            target = None if replay else float(sim.data.ctrl[0])
                            state.hall = state.facility.frame(tick / HZ, target)
                        state.frame = frame
                        state.cart_frames = carts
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

    @api.post("/api/robots/{robot_id}/cmd")
    async def cart_command(robot_id: str, cmd: Command):
        writable()
        cart = api.state.carts.get(robot_id)
        if cart is None or robot_id not in api.state.controlled:
            raise HTTPException(404, "Unknown gripper")
        cart.set_target(cmd.target)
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

    async def stream(ws, field, stride, robot_id=None):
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
                    if robot_id is not None:
                        frame = frame[robot_id]
                await ws.send_json(frame)
        except (WebSocketDisconnect, OSError):
            return

    @api.websocket("/ws/state")
    async def robot(ws: WebSocket):
        await stream(ws, "frame", 1)

    @api.websocket("/ws/robots/{robot_id}")
    async def cart_robot(ws: WebSocket, robot_id: str):
        if robot_id not in api.state.carts:
            await ws.close(code=1008)
            return
        await stream(ws, "cart_frames", 1, robot_id)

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
