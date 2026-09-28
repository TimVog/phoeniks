"""Phoeniks webapp, the front door.

A consumer of the phoeniks library. It imports the pipeline stages, serves their
results as JSON, and lets the browser draw them. The library knows nothing about
this folder, which is the decoupling rail worth keeping.

The screen is a rail of steps in the order the work is done, not a form. Step one
loads the traces and runs echo analysis, and answers with the time domain view and
what the detector did. Step two windows, transforms and extracts n and alpha. Each
step carries its own readings, which say how far the extraction trusts itself.

Run it:
    pip install -e .                          # the library, from the repo root
    pip install -r webapp/requirements.txt    # fastapi and uvicorn
    cd webapp && uvicorn main:app --reload     # http://127.0.0.1:8000
"""

from __future__ import annotations

import copy
import os
import re
from contextlib import asynccontextmanager, contextmanager
from functools import lru_cache
from pathlib import Path

import jobs
import resources
import results
import work
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pipeline import load_csv, signal_stage
from pydantic import BaseModel, Field

from phoeniks.config import EchoConfig, ExtractionConfig
from phoeniks.utils.provenance import provenance

STATIC = resources.bundled("static")
# The directory the server browses for data. Override with PHOENIKS_DATA_DIR to point
# at your own folder of CSVs in the same format as the bundled examples. The default
# is the bundled examples themselves, which in a packaged build live wherever the
# bundle was unpacked and are read-only.
DATA_ROOT = Path(os.environ.get("PHOENIKS_DATA_DIR", resources.bundled("sample_data"))).resolve()

_THICKNESS_RE = re.compile(r"thickness_m=([0-9.eE+-]+)")


# --- Data access, with a path traversal guard ------------------------------
def _resolve(name: str) -> Path:
    """Map a requested file name to a path inside DATA_ROOT, or 404.

    Path(name).name strips any directory part, so "../secret" cannot escape, and we
    then confirm the file really sits under DATA_ROOT.
    """
    path = (DATA_ROOT / Path(name).name).resolve()
    if path.parent != DATA_ROOT or not path.is_file():
        raise HTTPException(status_code=404, detail=f"no such data file: {name!r}")
    return path


def _header_thickness(path: Path) -> float | None:
    """Thickness in metres from the CSV header, or None. Used only as a default."""
    with path.open() as f:
        head = f.read(512)
    match = _THICKNESS_RE.search(head)
    return float(match.group(1)) if match else None


# --- Requests --------------------------------------------------------------
class SignalRequest(BaseModel):
    """Knobs of the first two rail steps. Field names match the frontend's ids.

    The window bounds are optional and mean "use what the echo analysis suggested"
    when absent. That is the only representation of the choice: a suggestion that
    has been accepted and one that has been reproduced by hand are the same window.
    """
    file: str
    thickness_mm: float = Field(gt=0)
    echo_n_min: float = 1.3
    echo_n_max: float = 8.0
    max_echoes: int = Field(default=5, ge=1)
    n_min: float = 1.3
    n_max: float = 8.0
    window_start_ps: float | None = None
    window_end_ps: float | None = None
    t_rolloff_ps: float = Field(default=5.0, gt=0)
    # Which route supplies the thickness, and which algorithm the data route uses.
    # The typed field stays the one the extraction reads: choosing the data route
    # writes its answer into that field rather than becoming a second source of truth.
    thickness_source: str = "typed"
    thickness_method: str = "quasi_space"
    # The band floor sits here rather than with the extraction because windowing,
    # transforming and settling the band are one pipeline stage, and the thickness
    # step runs that stage too. Leaving it on the later request meant the thickness
    # was computed over a different band than the extraction, quietly.
    freq_low_floor_thz: float | None = 0.2

class ExtractRequest(SignalRequest):
    """The earlier steps' knobs plus the last step's own."""


@lru_cache(maxsize=8)
def _cached_signal_stage(name: str, n_min: float, n_max: float, max_echoes: int):
    """Signal stage, memoised on the inputs that change its result.

    The extraction step needs the signal step's output, and re-running it on every
    extraction would be wasteful for something the user did not change. This cache
    is the seam where a real job model goes once thickness search reaches the screen
    and a request can no longer wait for the answer.
    """
    path = _resolve(name)
    cfg = ExtractionConfig(echo=EchoConfig(n_min=n_min, n_max=n_max, max_echoes=max_echoes))
    return signal_stage(*load_csv(path), cfg)


@contextmanager
def _reported():
    """Turn a pipeline failure into an answer the screen can show.

    A stage raising on unusual data is normal, and the person who chose the knobs is
    the one who can fix it. An unhandled exception would reach the browser as a bare
    500 with nothing in it to act on.
    """
    try:
        yield
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=422,
                            detail=f"{type(exc).__name__}: {exc}") from exc


# --- App -------------------------------------------------------------------
RUNNER = jobs.JobRunner()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Take any running work down with the server."""
    yield
    RUNNER.shutdown()


app = FastAPI(title="phoeniks", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/build")
def build() -> dict:
    """Version and commit of the library doing the work, as its output files state them."""
    prov = provenance()
    return {"build": prov["summary"].removeprefix("phoeniks "), "source": prov["source"]}


@app.get("/api/files")
def files() -> dict:
    """The data files the server can see, with their header thickness as a default."""
    if not DATA_ROOT.is_dir():
        return {"files": []}
    return {"files": [{"name": p.name, "thickness_m": _header_thickness(p)}
                      for p in sorted(DATA_ROOT.glob("*.csv"))]}


@app.post("/api/signal")
def signal(request: SignalRequest) -> dict:
    """Rail steps one and two: what the echo analysis found, and the window on it."""
    with _reported():
        data = _cached_signal_stage(request.file, request.echo_n_min,
                                    request.echo_n_max, request.max_echoes)
        return results.signal_result(_resolve(request.file), request.model_dump(),
                                     data=copy.deepcopy(data))


@app.post("/api/thickness")
def thickness(request: SignalRequest) -> dict:
    """Rail step three: ask the data what it thinks the thickness is."""
    with _reported():
        data = _cached_signal_stage(request.file, request.echo_n_min,
                                    request.echo_n_max, request.max_echoes)
        return results.thickness_result(_resolve(request.file), request.model_dump(),
                                        data=copy.deepcopy(data))


@app.post("/api/extract")
def extract(request: ExtractRequest) -> dict:
    """Rail step three, run inside the request.

    Kept because it is the honest way to call this from a script or a test. The
    screen uses the job below, which is the same function in another process.
    """
    with _reported():
        data = _cached_signal_stage(request.file, request.echo_n_min,
                                    request.echo_n_max, request.max_echoes)
        return results.extraction_result(_resolve(request.file), request.model_dump(),
                                         data=copy.deepcopy(data))


# --- the same work, out of the request ------------------------------------
@app.post("/api/jobs")
def submit_job(request: ExtractRequest) -> dict:
    """Hand the extraction to a worker process and answer immediately."""
    path = _resolve(request.file)
    job = RUNNER.submit(
        "extraction", work.extract,
        {"path": str(path), "params": request.model_dump()},
        preamble=[f"{request.file} at {request.thickness_mm} mm, "
                  f"n in [{request.n_min}, {request.n_max}]"],
    )
    return {"id": job.id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    """Where the work has got to, including its own log."""
    job = RUNNER.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"no such job: {job_id}")
    return job.as_dict()


@app.delete("/api/jobs/{job_id}")
def cancel_job(job_id: str) -> dict:
    """Stop the work by terminating its process, which is the only way to stop it."""
    job = RUNNER.cancel(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"no such job: {job_id}")
    return job.as_dict()
