"""The phoeniks GUI's server, the front door.

A consumer of the phoeniks library. It imports the pipeline stages, serves their
results as JSON, and lets the browser draw them. The rest of the library never imports
phoeniks.gui, which is the decoupling rail worth keeping (tests/test_top_level.py).

The screen is a rail of steps in the order the work is done, not a form. Step one
loads the traces and runs echo analysis, and answers with the time domain view and
what the detector did. Step two windows, transforms and extracts n and alpha. Each
step carries its own readings, which say how far the extraction trusts itself.

Run it:
    phoeniks-gui                                         # the program, see run.py
    uvicorn phoeniks.gui.main:app --reload               # the server alone, http://127.0.0.1:8000
"""

from __future__ import annotations

import base64
import copy
import inspect
from contextlib import asynccontextmanager, contextmanager
from functools import lru_cache
from typing import Literal, get_type_hints

from pydantic import BaseModel, Field, ValidationError, ValidationInfo, field_validator
from pydantic_core import to_jsonable_python
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from phoeniks.io import text
from phoeniks.io.session import check_material
from phoeniks.preprocessing.freq_data import default_noise_start, signal_top
from phoeniks.utils.provenance import provenance

from . import jobs, licenses, manual, readings, resources, results, serialize, session, traces, work
from .pipeline import config_from, echo_stage, prepare_spectrum, preprocess_stage

STATIC = resources.bundled("static")
# The bundled examples, one folder per measurement holding reference.csv and sample.csv. They
# go through the same parser as a file someone opens, so the example is also the smoke test
# of the real path.
EXAMPLES = resources.bundled("sample_data")


class TraceSpec(BaseModel):
    """One loaded trace, named by content: which file, which columns, which time unit."""
    sha256: str
    time: int = Field(ge=0)
    signal: int = Field(ge=0)
    time_unit: Literal["fs", "ps", "ns", "s"]


class ParseRequest(BaseModel):
    """One slot's input: a file's bytes, pasted columns, or one pasted column each."""
    slot: Literal["reference", "sample"]
    name: str
    data: str | None = None
    text: str | None = None
    time_text: str | None = None
    signal_text: str | None = None


class HeadRequest(BaseModel):
    """The first traces.HEAD bytes of a file in base64, checked before the whole file is sent."""
    name: str
    head: str


class ExampleRequest(BaseModel):
    name: str


class SignalRequest(BaseModel):
    """Knobs of the first two rail steps. Field names match the frontend's ids.

    The window bounds are optional and mean "use what the echo analysis suggested"
    when absent. That is the only representation of the choice: a suggestion that
    has been accepted and one that has been reproduced by hand are the same window.
    """
    reference: TraceSpec
    sample: TraceSpec
    # None is a valid state: nothing typed, the thickness comes from the data.
    thickness_mm: float | None = Field(default=None, gt=0)
    # The thickness step's own fields. The entered value, whether or not it is in force, and
    # the value the spectrum gave before, so the readings keep it without running the method
    # again. compute_spectrum is the person asking the data for its thickness.
    entered_mm: float | None = Field(default=None, gt=0)
    spectrum_mm: float | None = Field(default=None, gt=0)
    compute_spectrum: bool = True
    # An echo arrives 2 n delay / (n - n_ambient) after the main pulse, so both indices stay
    # above air's
    echo_n_min: float = Field(default=1.3, gt=1)
    echo_n_max: float = Field(default=8.0, gt=1)
    max_echoes: int = Field(default=5, ge=1)
    # The main pulse extent: the sample peak +- this many pulse widths
    main_pulse_half_width: float = Field(default=2.0, gt=0)
    # Where the noise starts, f_n: the noise floor is read from here to the top of the spectrum.
    # The grid resolves twice that at most, finer data is low-pass filtered and resampled. None
    # is the default, the library's as well: default_noise_start() of the spectrum as measured.
    noise_from_thz: float | None = Field(default=None, gt=0)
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
    # The tree's second layer: refine the seed with the local algorithms, or pass it through.
    # n_guess is a typed index for qs_scheller, None for the one the pulse delay implies.
    thickness_refine: bool = True
    thickness_algorithms: list[str] = Field(
        default_factory=lambda: ["oe", "tv_dorney", "tv_goumarre", "tv_pathbuilder",
                                 "qs_scheller"])
    n_guess: float | None = Field(default=None, gt=1)
    # Quasi-space's value joins the median as one more vote, whichever value seeds
    quasi_space_in_median: bool = False
    # How the thickness in force came about, as the result file names it, e.g. "median of
    # oe, tv_dorney, seeded by quasi_space". None when it was not refined.
    thickness_chain: str | None = None
    # The lowest frequency sits here rather than with the extraction because windowing,
    # transforming and settling the band are one pipeline stage, and the thickness
    # step runs that stage too. Leaving it on the later request meant the thickness
    # was computed over a different band than the extraction, quietly.
    freq_min_thz: float | None = 0.2

    @field_validator("echo_n_max")
    @classmethod
    def _echo_range_ascends(cls, n_max: float, info: ValidationInfo) -> float:
        n_min = info.data.get("echo_n_min")
        if n_min is not None and n_max <= n_min:
            raise ValueError("must be above the lowest index to look for")
        return n_max

class ExtractRequest(SignalRequest):
    """The earlier steps' knobs plus the last step's own."""
    # Where the thickness in force came from, for the result file. None outside the screen.
    thickness_origin: Literal["entered", "sample file header", "spectrum", "echo"] | None = None
    # What the sample is made of, the name the result file gives its columns. None takes it
    # from the sample's input, see traces.material_name.
    material: str | None = None


class ResultFileRequest(BaseModel):
    """The result file of a finished extraction job, with the columns and grid chosen, and
    the material's name when it was changed after the run."""
    job: str
    columns: list[Literal["alpha", "k"]] = ["alpha"]
    full_grid: bool = False
    material: str | None = None


class SaveRequest(ResultFileRequest):
    """One run to save: the finished job's result with the columns and grid chosen, the folder
    or the session's zip, the session's name and the log."""
    folder: str
    name: str
    log: str
    # The name is phoeniks's suggestion, which moves on to a free one rather than being refused
    suggested: bool = False


def _key(spec: TraceSpec) -> tuple:
    return (spec.sha256, spec.time, spec.signal, spec.time_unit)


def _extract_params(request: ExtractRequest) -> dict:
    """The request as the extraction reads it, with the material named."""
    params = request.model_dump()
    params["material"] = (request.material or "").strip() or traces.material_name(
        request.sample.model_dump())
    # It names the result file: refused before the run, which would be lost at its end
    check_material(params["material"])
    return params


def _traces(request: SignalRequest) -> tuple:
    """(reference, sample), the request's two traces, each carrying its file."""
    return traces.trace(request.reference.model_dump()), traces.trace(request.sample.model_dump())


def _preprocess_stage(request: SignalRequest):
    return _cached_preprocess_stage(_key(request.reference), _key(request.sample),
                                    request.noise_from_thz)


def _signal_stage(request: SignalRequest):
    return _cached_signal_stage(_key(request.reference), _key(request.sample),
                                request.noise_from_thz, request.echo_n_min,
                                request.echo_n_max, request.max_echoes,
                                request.main_pulse_half_width)


@lru_cache(maxsize=8)
def _cached_preprocess_stage(reference: tuple, sample: tuple, noise_from_thz: float | None):
    """Preprocessing, memoised on the traces and the one field that changes it, the noise
    start, which sets the grid. The traces are keyed by content, so loading the same file
    again hits the same entry."""
    names = ("sha256", "time", "signal", "time_unit")
    return preprocess_stage(traces.trace(dict(zip(names, reference, strict=True))),
                            traces.trace(dict(zip(names, sample, strict=True))),
                            config_from({"noise_from_thz": noise_from_thz}))


@lru_cache(maxsize=8)
def _cached_signal_stage(reference: tuple, sample: tuple, noise_from_thz: float | None,
                         n_min: float, n_max: float, max_echoes: int,
                         main_pulse_half_width: float):
    """Echo analysis on the preprocessed traces, memoised on the inputs that change it.

    The later steps need its output, and re-running it on every request would be wasteful
    for something the user did not change.
    """
    cfg = config_from({"noise_from_thz": noise_from_thz, "echo_n_min": n_min,
                       "echo_n_max": n_max, "max_echoes": max_echoes,
                       "main_pulse_half_width": main_pulse_half_width})
    preprocessed = _cached_preprocess_stage(reference, sample, noise_from_thz)
    return echo_stage(copy.deepcopy(preprocessed), cfg)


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
    except LookupError as exc:
        # A trace the server no longer holds, after a restart. The screen loads it again.
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        # The reader's and the library's refusals are written for the person, so they go out
        # as they are. A type name in front of them is developer lingo.
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        # Anything else is a defect, and its type is what a bug report needs.
        raise HTTPException(status_code=422,
                            detail=f"{type(exc).__name__}: {exc}") from exc


# The worker imports work and through it the library, so a spare can have them ready
RUNNER = jobs.JobRunner(warm=(f"{__package__}.work",))
ROUTES: list = []


def route(method: str, path: str):
    """Serve a plain function at path.

    A parameter named in the path comes from the path. The other one, if any, is a pydantic
    model read from the JSON body, and a body it refuses is answered with 422 and one entry
    per field. The function runs in a worker thread, so a slow one does not hold up the
    others, and what it returns goes out as JSON unless it is already a response.
    """
    def register(handler):
        hints = get_type_hints(handler)
        names = list(inspect.signature(handler).parameters)

        async def endpoint(request: Request) -> Response:
            arguments = dict(request.path_params)
            for name in names:
                if name not in arguments:
                    try:
                        arguments[name] = hints[name].model_validate_json(await request.body())
                    except ValidationError as refused:
                        detail = refused.errors(include_url=False, include_context=False,
                                                include_input=False)
                        return JSONResponse({"detail": detail}, status_code=422)
            answer = await run_in_threadpool(handler, **arguments)
            if isinstance(answer, Response):
                return answer
            return JSONResponse(to_jsonable_python(answer))

        ROUTES.append(Route(path, endpoint, methods=[method]))
        return handler
    return register


async def refusal(_request: Request, exc: HTTPException) -> JSONResponse:
    """A refusal as {"detail": ...}, the form the screen reads. Starlette's own is plain text."""
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)


@asynccontextmanager
async def lifespan(_app: Starlette):
    """A worker ready with its imports while the server runs, and any running work taken
    down with it."""
    RUNNER.warm_up()
    yield
    RUNNER.shutdown()


@route("GET", "/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


# How the page may end the program, set when it runs in the browser. A window is closed instead,
# and a terminal has Ctrl+C, but a program started by double-click into the browser has neither.
_quit: list = []


def allow_quit(stop) -> None:
    """Let the page end the program: stop is called by POST /api/quit."""
    _quit[:] = [stop]


@route("GET", "/api/build")
def build() -> dict:
    """Version and commit of the library doing the work, as its output files state them, and
    whether the page offers to quit."""
    prov = provenance()
    return {"build": prov["summary"].removeprefix("phoeniks "), "source": prov["source"],
            "quit": bool(_quit)}


@route("POST", "/api/quit")
def quit_program() -> dict:
    """End the program, when it runs in the browser. The answer goes out before it stops."""
    if not _quit:
        raise HTTPException(404, "phoeniks ends by closing its window")
    _quit[0]()
    return {"stopping": True}


@route("GET", "/api/about")
def about() -> dict:
    """What the about window shows: the version to cite, and what phoeniks is built on with
    each license. The version alone, there is at most one release a day."""
    built_on = licenses.load()
    return {"version": provenance()["version"], "phoeniks": built_on["phoeniks"],
            "packages": built_on["packages"]}


@route("GET", "/api/manual")
def manual_topics() -> dict:
    """The whole topic map, fetched once when the page loads, so the page knows before anyone
    clicks which i button has a destination. built is separate because a fresh checkout has the
    topics registered and the site not built yet."""
    built = manual.is_built()
    return {"built": built, "note": "" if built else manual.MISSING_NOTE,
            "topics": {topic: manual.url_for(topic) for topic in manual.TOPICS}}


@route("POST", "/api/parse")
def parse(request: ParseRequest) -> dict:
    """The Load step: read one slot's input and say what it holds."""
    with _reported():
        return traces.parse(request.slot, request.name, data=request.data, text=request.text,
                            time_text=request.time_text, signal_text=request.signal_text)


@route("POST", "/api/head")
def head(request: HeadRequest) -> dict:
    """Refuse a binary file by its start, so a large one is never read and sent in full."""
    with _reported():
        traces.refuse_binary(base64.b64decode(request.head), request.name)
    return {}


@route("GET", "/api/examples")
def examples() -> dict:
    """The bundled measurements, each a folder with reference.csv and sample.csv, listed by
    the material their sample's header names."""
    return {"examples": [{"name": name, "label": _example_label(name)}
                         for name in sorted(_examples())]}


def _example_label(name: str) -> str:
    header = text.read(EXAMPLES / name / "sample.csv").header
    return header.get("material", "").strip() or name


@route("POST", "/api/example")
def example(request: ExampleRequest) -> dict:
    """Both slots of a bundled measurement, through the same parser as any other file. Each
    is named like a file of its own, the measurement in its name, coc_sample.csv."""
    if request.name not in _examples():
        raise HTTPException(status_code=404, detail=f"no such example: {request.name!r}")
    folder = EXAMPLES / request.name
    with _reported():
        return {role: traces.parse(role, f"{request.name}_{role}.csv",
                                   data=base64.b64encode((folder / f"{role}.csv").read_bytes())
                                   .decode("ascii"))
                for role in ("reference", "sample")}


def _examples() -> list[str]:
    # Listed rather than taken from the request, so a name can never reach outside the folder
    if not EXAMPLES.is_dir():
        return []
    return [d.name for d in EXAMPLES.iterdir()
            if (d / "reference.csv").is_file() and (d / "sample.csv").is_file()]


@route("POST", "/api/loaded")
def loaded(request: SignalRequest) -> dict:
    """The Load step's plot: both traces as they were read, before any processing."""
    with _reported():
        (t_ref, ref), (t_sam, sam) = _traces(request)
        return {"plot": serialize.loaded_payload(t_ref, ref, t_sam, sam)}


@route("POST", "/api/bounds")
def bounds(request: SignalRequest) -> dict:
    """Entering the extraction step: the bounds against the echo's index, before any fit, and
    the band the fit will cover, so the empty plot already has its frequency axis."""
    with _reported():
        data = copy.deepcopy(_signal_stage(request))
        data.config = config_from(request.model_dump())
        low, high = prepare_spectrum(copy.deepcopy(data), data.config).windowed.freq_range
        return {"readings": readings.as_dicts(readings.bounds_readings(data)),
                "band_thz": [low / 1e12, high / 1e12]}


@route("POST", "/api/raw_spectra")
def raw_spectra(request: SignalRequest) -> dict:
    """The preprocessing step's spectrum: each trace as loaded, against the highest frequency
    kept. Computed once per pair, the highest frequency kept only moves a line over it."""
    with _reported():
        return {"plot": _cached_raw_spectra(_key(request.reference), _key(request.sample))}


@lru_cache(maxsize=8)
def _cached_raw_spectra(reference: tuple, sample: tuple) -> dict:
    names = ("sha256", "time", "signal", "time_unit")
    (t_ref, ref), (t_sam, sam) = (traces.trace(dict(zip(names, key, strict=True)))
                                  for key in (reference, sample))
    payload = serialize.raw_spectra_payload(t_ref, ref, t_sam, sam)
    # Where the noise is read from by default and the lowest it can start, as the library reads
    # them when a script gives no noise_start. The default keeps the measured step.
    data = _cached_preprocess_stage(reference, sample, None)
    time = data.interpolated.time
    payload["noise"] = {"top_thz": float(1 / (2 * (time[1] - time[0])) / 1e12),
                        "signal_top_thz": signal_top(data) / 1e12,
                        "default_thz": default_noise_start(data) / 1e12}
    return payload


@route("POST", "/api/preprocess")
def preprocess(request: SignalRequest) -> dict:
    """The preprocessing step: both traces on one grid, and what that did to them."""
    with _reported():
        return results.preprocess_result(_preprocess_stage(request), request.model_dump())


@route("POST", "/api/pulse")
def pulse(request: SignalRequest) -> dict:
    """The main pulse step: its width and extent, the reference laid over the sample, and
    what the echo analysis made of the echoes with that extent."""
    with _reported():
        return results.pulse_result(_preprocess_stage(request), request.model_dump(),
                                    _signal_stage(request).echoes)


@route("POST", "/api/signal")
def signal(request: SignalRequest) -> dict:
    """Rail steps one and two: what the echo analysis found, and the window on it."""
    with _reported():
        return results.signal_result(None, request.model_dump(),
                                     data=copy.deepcopy(_signal_stage(request)))


@route("POST", "/api/thickness")
def thickness(request: SignalRequest) -> dict:
    """Rail step three: ask the data what it thinks the thickness is."""
    with _reported():
        return results.thickness_result(None, request.model_dump(),
                                        data=copy.deepcopy(_signal_stage(request)))


@route("POST", "/api/thickness_jobs")
def submit_thickness_job(request: SignalRequest) -> dict:
    """The thickness step's local algorithms in a worker: seconds each, so not in a request."""
    with _reported():
        pair = _traces(request)
    job = RUNNER.submit("thickness refinement", work.thickness,
                        {"traces": pair, "params": request.model_dump()},
                        preamble=[f"{', '.join(request.thickness_algorithms)}"])
    return {"id": job.id}


@route("POST", "/api/extract")
def extract(request: ExtractRequest) -> dict:
    """Rail step three, run inside the request.

    Kept because it is the honest way to call this from a script or a test. The
    screen uses the job below, which is the same function in another process.
    """
    with _reported():
        return results.extraction_result(None, _extract_params(request),
                                         data=copy.deepcopy(_signal_stage(request)))


@route("POST", "/api/jobs")
def submit_job(request: ExtractRequest) -> dict:
    """Hand the extraction to a worker process and answer immediately."""
    if request.thickness_mm is None:
        raise HTTPException(status_code=422, detail="no thickness in force: type the measured "
                                                    "one, or take it from the data")
    with _reported():
        pair, params = _traces(request), _extract_params(request)
    # The traces travel with the job, each with its file's bytes, rather than a path: the worker
    # reads no file, and a few 100 kB pickle without effort.
    job = RUNNER.submit(
        "extraction", work.extract,
        {"traces": pair, "params": params},
        preamble=[f"{traces.name_of(request.reference.model_dump())} and "
                  f"{traces.name_of(request.sample.model_dump())} at "
                  f"{readings.length(request.thickness_mm * 1e-3)}, "
                  f"n in [{request.n_min}, {request.n_max}]"],
    )
    return {"id": job.id}


def _kept(request: ResultFileRequest) -> tuple:
    """The finished job's result and the settings it ran with, the material renamed when the
    name was changed after the run: the name only heads the file, so it needs no new run."""
    job = RUNNER.get(request.job)
    if job is None or job.kept is None:
        raise HTTPException(status_code=409, detail="this result is no longer held. Run the "
                                                    "extraction again, then save")
    renamed = (request.material or "").strip()
    return job.kept["data"], job.kept["params"] | ({"material": renamed} if renamed else {})


@route("POST", "/api/result_file")
def result_file(request: ResultFileRequest) -> dict:
    """The file the save step writes for the last extraction, with the columns and grid chosen."""
    data, params = _kept(request)
    with _reported():
        return {"csv": results.result_file(data, params, columns=tuple(request.columns),
                                           full_grid=request.full_grid)}


@route("POST", "/api/save")
def save(request: SaveRequest) -> dict:
    """The save step: the result of the finished job into a new run of the session, the files it
    was computed from into the session's raw/, with the screen's log."""
    data, params = _kept(request)
    with _reported():
        return session.save(request.folder, request.name, data, params["material"],
                            columns=tuple(request.columns), full_grid=request.full_grid,
                            extra=results.file_extras(params), log=request.log,
                            suggested=request.suggested)


@route("GET", "/api/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    """Where the work has got to, including its own log."""
    job = RUNNER.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"no such job: {job_id}")
    return job.as_dict()


@route("DELETE", "/api/jobs/{job_id}")
def cancel_job(job_id: str) -> dict:
    """Stop the work by terminating its process, which is the only way to stop it."""
    job = RUNNER.cancel(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"no such job: {job_id}")
    return job.as_dict()


class OwnPageOnly:
    """Answer the page this server serves, and nothing else that reaches 127.0.0.1.

    A web page open in a browser on the same machine can send requests here. It cannot read
    the answers, but the request still runs, and /api/save writes a file. A request that
    changes something must come from this server's own origin, or carry none, and a body must
    be JSON: a cross-origin request with that content type needs the server's permission
    first, which it never gives. The host check in front of this refuses a site whose own
    domain was made to point at 127.0.0.1.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD"):
            headers = Headers(scope=scope)
            origin = headers.get("origin")
            if origin is not None and origin != f"http://{headers.get('host')}":
                await JSONResponse({"detail": "only the phoeniks page may use this server"},
                                   status_code=403)(scope, receive, send)
                return
            content_type = headers.get("content-type", "").split(";")[0].strip()
            if scope["method"] == "POST" and content_type != "application/json":
                await JSONResponse({"detail": "the body must be JSON"},
                                   status_code=415)(scope, receive, send)
                return
        await self.app(scope, receive, send)


app = Starlette(routes=[*ROUTES, Mount("/static", StaticFiles(directory=STATIC), name="static")],
                middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"]),
                            Middleware(OwnPageOnly)],
                exception_handlers={HTTPException: refusal}, lifespan=lifespan)
