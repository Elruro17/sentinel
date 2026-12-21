"""Physical calculation primitives around existing geometry, without risk claims.

No travel-time inversion, finite-fault stress solver or asperity inference is
possible from a catalog alone. Coulomb uses supplied, provenance-tagged tensors.
"""
import math
from datetime import datetime
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, model_validator
from engine.tectonic_profiles import TectonicProfile


def seismic_moment_nm(magnitude, magnitude_type):
    # Hanks–Kanamori convention requested: dyne cm / 1e7 = N m.
    if (magnitude_type or "").lower() not in {"mw", "mww", "mwc", "mwb", "mwr"}:
        return None
    if not math.isfinite(magnitude) or not -3 <= magnitude <= 10:
        raise ValueError("Invalid moment magnitude")
    return 10 ** (1.5 * (magnitude + 10.7) - 7)


def omori_integral(start_days, end_days, c_days, p):
    if not 0 <= start_days < end_days or c_days <= 0 or p <= 0:
        raise ValueError("Invalid Omori interval or coefficients")
    a, b = c_days+start_days, c_days+end_days
    if abs(p-1) < 1e-8:
        return math.log(b/a)
    return a**(1-p) * math.expm1((1-p)*math.log(b/a)) / (1-p)


class SequenceWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    mainshock_id: str = Field(min_length=1, max_length=100)
    start: AwareDatetime
    end: AwareDatetime
    completeness_magnitude: float = Field(ge=-3, le=10)
    horizon_days: float = Field(default=1, gt=0, le=30)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    radius_km: float = Field(gt=0, le=500)

    @model_validator(mode="after")
    def ordered_window(self):
        if self.end <= self.start:
            raise ValueError("Sequence end must be after start")
        return self


def analyze_omori(events, window, profile, now):
    if window is None:
        return {"status": "sequence_not_configured"}
    if window.end > now:
        return {"status": "observation_window_in_future"}
    mainshock = next((e for e in events if e["id"] == window.mainshock_id), None)
    if mainshock is None:
        return {"status": "mainshock_not_in_catalog"}
    origin = datetime.fromisoformat(mainshock["timestamp"])
    if window.start < origin:
        return {"status": "window_before_mainshock"}
    from engine.clustering import EARTH_RADIUS_KM
    def included(e):
        stamp = datetime.fromisoformat(e["timestamp"])
        lat1,lat2 = np.radians([window.latitude,e["latitude"]])
        dlat,dlon = lat2-lat1,np.radians(e["longitude"]-window.longitude)
        distance = 2*EARTH_RADIUS_KM*np.arcsin(np.sqrt(np.clip(np.sin(dlat/2)**2+np.cos(lat1)*np.cos(lat2)*np.sin(dlon/2)**2,0,1)))
        return e["id"] != window.mainshock_id and window.start <= stamp <= window.end and e["magnitude"] >= window.completeness_magnitude and distance <= window.radius_km
    count = sum(included(e) for e in events)
    if count < 20:
        return {"status": "insufficient_sequence", "sample_count": count}
    a,b = [(t-origin).total_seconds()/86400 for t in (window.start,window.end)]
    c,p = profile.omori_c_days,profile.omori_p
    # Conditional Poisson MLE for K; c and p remain explicit Admin assumptions.
    k = count/omori_integral(a,b,c,p)
    return {"status": "conditional_scenario", "sample_count": count, "K": k,
            "c_days": c,"p": p,"rate_at_window_end_per_day": k/(c+b)**p,
            "expected_count_after_window": k*omori_integral(b,b+window.horizon_days,c,p),
            "horizon_days": window.horizon_days, "issued_at": now.isoformat(),
            "window": window.model_dump(mode="json"), "validated_forecast": False,
            "interpretation": "conditional_temporal_rate_not_spatial_risk"}


class StressSample(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    id: str = Field(min_length=1, max_length=100)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    depth_km: float = Field(ge=0, le=800)
    # Local east/north/down, tension-positive, MPa; NOT ENU geodesy basis.
    stress_tensor_mpa: tuple[tuple[float,float,float],tuple[float,float,float],tuple[float,float,float]]
    normal_end: tuple[float,float,float]
    slip_end: tuple[float,float,float]
    pore_pressure_change_mpa: float = 0

    @model_validator(mode="after")
    def valid_tensor_and_basis(self):
        tensor = np.array(self.stress_tensor_mpa)
        n,s = np.array(self.normal_end),np.array(self.slip_end)
        if np.max(np.abs(tensor)) > 10000 or abs(self.pore_pressure_change_mpa) > 10000:
            raise ValueError("Stress changes must lie within +/-10000 MPa")
        if not np.allclose(tensor,tensor.T,atol=1e-8,rtol=0):
            raise ValueError("Stress tensor must be symmetric")
        if not np.isclose(np.linalg.norm(n),1,atol=1e-6) or not np.isclose(np.linalg.norm(s),1,atol=1e-6) or abs(n@s)>1e-6:
            raise ValueError("Normal and slip must be orthogonal unit vectors")
        return self


class StressScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(min_length=1, max_length=500)
    samples: list[StressSample] = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def unique_ids(self):
        if len({s.id for s in self.samples}) != len(self.samples):
            raise ValueError("Stress sample IDs must be unique")
        return self


def coulomb_hypotheses(scenario, profile):
    if scenario is None:
        return {"status": "stress_inputs_missing", "hypotheses": []}
    candidates = []
    for sample in scenario.samples:
        tensor,n,s = np.array(sample.stress_tensor_mpa),np.array(sample.normal_end),np.array(sample.slip_end)
        shear,normal = float(s@tensor@n),float(n@tensor@n)
        delta = shear+profile.friction_coefficient*(normal+sample.pore_pressure_change_mpa)
        if delta > 0:
            candidates.append({"id": sample.id, "latitude": sample.latitude,"longitude": sample.longitude,
                               "depth_km": sample.depth_km,"delta_coulomb_mpa": delta,
                               "shear_change_mpa": shear,"normal_change_mpa": normal})
    return {"status": "supplied_stress_scenario", "source": scenario.source,
            "hypotheses": sorted(candidates,key=lambda s:(-s["delta_coulomb_mpa"],s["id"]))[:20],
            "sample_count": len(scenario.samples), "friction_coefficient": profile.friction_coefficient,
            "convention": "east_north_down_tension_positive",
            "interpretation": "positive_stress_candidates_not_probabilities_or_civil_risk",
            "validated_forecast": False}
