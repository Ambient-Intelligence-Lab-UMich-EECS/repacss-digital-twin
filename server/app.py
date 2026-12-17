"""Serve a single, shared physics clock or a read-only JSONL recording."""

import argparse
import asyncio
import sys
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contract import load
from sim import Gripper, read_replay

SPEC = load()
LOW, HIGH = SPEC["joints"][0]["limits"]
HZ = SPEC["solver"]["stream_hz"]


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: float = Field(ge=LOW, le=HIGH, allow_inf_nan=False, strict=True)


def create_app(replay: Path | None = None):
    source = "replay" if replay else "mujoco"

    @asynccontextmanager
    async def lifespan(api):
        frames = read_replay(replay) if replay else None
        sim = None if replay else Gripper()
        api.state.sim = sim
        api.state.updated = asyncio.Condition()
        api.state.tick = -1

        async def clock():
            tick = 0
            loop = asyncio.get_running_loop()
            deadline = loop.time()
            while True:
                frame = frames[tick % len(frames)] if frames else sim.step()
                async with api.state.updated:
                    api.state.tick = tick
                    api.state.frame = frame
                    api.state.updated.notify_all()
                tick += 1
                deadline = max(loop.time(), deadline + 1 / HZ)
                await asyncio.sleep(deadline - loop.time())

        task = asyncio.create_task(clock())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    api = FastAPI(lifespan=lifespan)

    @api.get("/health")
    async def health():
        return {"ok": True, "source": source, "hz": HZ}

    @api.post("/cmd")
    async def command(cmd: Command):
        if replay:
            raise HTTPException(409, "Replay is read-only")
        api.state.sim.set_target(cmd.target)
        return {"target": cmd.target}

    @api.websocket("/ws/state")
    async def state(ws: WebSocket):
        await ws.accept()
        last = -1
        try:
            while True:
                async with api.state.updated:
                    await api.state.updated.wait_for(lambda: api.state.tick != last)
                    last = api.state.tick
                    frame = api.state.frame
                await ws.send_json(frame)
        except (WebSocketDisconnect, OSError):
            return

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
