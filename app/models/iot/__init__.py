"""Flood sensor node models."""

from typing import List

from pydantic import BaseModel, Field, model_validator

from app.models.incident import AssistanceRequestCreate


class SensorReading(BaseModel):
    seq: int = Field(ge=0)
    uptime_s: int = Field(ge=0)
    level_mm: int = Field(ge=0, le=65535)
    status: int = Field(ge=0, le=3)  # 0 normal, 1 warning, 2 critical, 3 sensor fault


class SensorReadingsUpload(BaseModel):
    node_id: int = Field(ge=0, le=65535)
    boot_id: int = Field(ge=0)
    uptime_s: int = Field(ge=0)  # the node's uptime when it sent this
    readings: List[SensorReading] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _readings_are_in_the_past(self) -> "SensorReadingsUpload":
        if any(reading.uptime_s > self.uptime_s for reading in self.readings):
            raise ValueError("A reading cannot be newer than the node's uptime")
        return self


class RelayedSos(BaseModel):
    node_id: int = Field(ge=0, le=65535)
    request: AssistanceRequestCreate

    @model_validator(mode="after")
    def _needs_an_id(self) -> "RelayedSos":
        # The sensor retries until confirmed, so this is what makes it one SOS.
        if self.request.client_request_id is None:
            raise ValueError("A relayed SOS needs a client_request_id")
        return self
