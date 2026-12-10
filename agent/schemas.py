"""Data contracts shared by every stage of the pipeline.

Every perception source (text, regex, YOLO, VLM) must produce `Detection`s, so the
rest of the agent never needs to know where a frame came from.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

ObjClass = Literal["person", "vehicle", "animal", "package", "fire", "smoke", "other"]
Severity = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
SEVERITY_ORDER = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]


class Telemetry(BaseModel):
    lat: Optional[float] = None
    lon: Optional[float] = None
    alt_m: Optional[float] = None
    battery_pct: Optional[float] = None
    heading_deg: Optional[float] = None
    speed_mps: Optional[float] = None
    signal_dbm: Optional[float] = None
    zone: Optional[str] = None
    drone_state: str = "PATROL"


class FrameInput(BaseModel):
    seq: int
    ts: str                                  # ISO-8601 with offset
    description: Optional[str] = None
    image_path: Optional[str] = None
    caption: Optional[str] = None            # set by a VLM for real video
    telemetry: Optional[Telemetry] = None    # None = telemetry missing for this frame
    source: Literal["text", "video"] = "text"
    detections: Optional[list["Detection"]] = None  # pre-computed (e.g. by YOLO/VLM offline)
    # How the drone's own view moved since the previous frame, in bbox pixels:
    # {"m": [a, b, c, d, e, f]} maps old (x, y) to (a*x + b*y + c, d*x + e*y + f); {"cut": true} = new view.
    camera: Optional[dict] = None


class Detection(BaseModel):
    obj_class: ObjClass
    subtype: Optional[str] = None
    color: Optional[str] = None
    make: Optional[str] = None
    model: Optional[str] = None
    attributes: list[str] = Field(default_factory=list)
    zone: Optional[str] = None
    action: Optional[str] = None
    confidence: float = 0.8
    bbox: Optional[list[float]] = None
    source: str = "regex"
    entity_id: Optional[str] = None


class Alert(BaseModel):
    alert_id: str
    run_id: str
    rule_id: str
    category: str
    severity: Severity
    status: str = "OPEN"            # OPEN | ESCALATED | ACK | RESOLVED
    first_ts: str
    last_ts: str
    count: int = 1
    entity_id: Optional[str] = None
    zone: Optional[str] = None
    text: str
    evidence_frame_ids: list[str] = Field(default_factory=list)
    rationale: Optional[str] = None
    recommendation: Optional[str] = None
    enriched_by: str = "template"
    response: Optional[dict] = None            # drone command issued for this alert


FrameInput.model_rebuild()
