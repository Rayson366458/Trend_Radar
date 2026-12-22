"""Searches run in a background thread, so clicking around the app (or closing the
tab) doesn't stop them. The page polls the job for progress, a live preview of the
pictures found so far, and the finished result, which is also saved to the library."""
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import library
import pipeline


@dataclass
class Job:
    id: str
    topic: str
    started: float = field(default_factory=time.time)
    status: str = "running"            # running | done | error
    stage: str = "Starting…"
    done: int = 0
    total: int = 0
    log: list = field(default_factory=list)
    preview: list = field(default_factory=list)
    run_dir: str | None = None
    saved: str | None = None
    error: str | None = None

    @property
    def minutes(self) -> float:
        return (time.time() - self.started) / 60


def start(registry: dict, topic, queries, keywords, settings, embedder, store, plan=None) -> Job:
    job = Job(id=uuid.uuid4().hex[:8], topic=topic)
    registry[job.id] = job

    def log(msg):
        job.log.append(str(msg))

    def progress(what, i, n):
        job.stage, job.done, job.total = what, i, n

    def preview(rows):
        job.preview = rows[:24]

    def work():
        try:
            rd = pipeline.run(topic, queries, keywords, settings, embedder, log=log,
                              progress=progress, on_preview=preview, store=store, plan=plan)
            job.run_dir = str(rd)
            if store.permanent:
                job.stage = "Saving to the library…"
                try:
                    library.save_run(store, Path(rd))
                    job.saved = store.describe()
                except Exception as e:      # the results are still shown; saving can be retried
                    job.saved = f"not saved: {e}"
            job.status = "done"
        except Exception as e:
            job.error = str(e) or e.__class__.__name__
            job.log.append(traceback.format_exc()[-1500:])
            job.status = "error"

    threading.Thread(target=work, name=f"search-{job.id}", daemon=True).start()
    return job


def running(registry: dict) -> list[Job]:
    return [j for j in registry.values() if j.status == "running"]
