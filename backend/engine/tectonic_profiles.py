"""Validated defaults plus persisted admin overrides; no client-supplied coefficients."""
import json
from pathlib import Path
from pydantic import BaseModel, ConfigDict, Field


class TectonicProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    region: str = Field(default="PA", pattern="^PA$")
    plane_residual_km: float = Field(default=1, ge=0.05, le=10)
    omori_c_days: float = Field(default=0.05, ge=0.001, le=10)
    omori_p: float = Field(default=1, ge=0.1, le=3)
    friction_coefficient: float = Field(default=0.4, ge=0, le=1)
    moment_weighting: bool = False


def default_profile():
    path = Path(__file__).resolve().parents[1] / "config" / "tectonic_profiles.json"
    return TectonicProfile.model_validate(json.loads(path.read_text())["PA"])
