"""Ingest explicit velocity observations; do not invent plate velocities or frames."""
from datetime import datetime
from typing import Literal
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, model_validator

Vector = tuple[float, float, float]


class VelocityObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    timestamp: AwareDatetime
    moving_velocity_mm_year: Vector
    reference_velocity_mm_year: Vector


class GeodeticSeries(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    source: str = Field(min_length=1, max_length=500)
    reference_frame: str = Field(min_length=1, max_length=100)
    moving_plate: Literal["Cocos", "Nazca"]
    reference_plate: Literal["Panama Block"] = "Panama Block"
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    # Vectors must be in a common local east/north/up basis, at this location.
    normal_enu: Vector
    observations: list[VelocityObservation] = Field(min_length=2, max_length=10000)

    @model_validator(mode="after")
    def valid_geometry_and_time(self):
        if not np.isclose(np.linalg.norm(self.normal_enu), 1, atol=1e-6):
            raise ValueError("normal_enu must be a unit vector")
        if any(b.timestamp <= a.timestamp for a, b in zip(self.observations, self.observations[1:])):
            raise ValueError("Observation timestamps must be strictly increasing")
        return self


def integrate_convergence(series: GeodeticSeries):
    """Trapezoidal integral over sampled coverage only; mm/year times Julian years."""
    samples = series.observations
    normal = np.array(series.normal_enu)
    rates = np.array([np.dot(np.array(s.moving_velocity_mm_year)-s.reference_velocity_mm_year, normal) for s in samples])
    intervals = np.array([(b.timestamp-a.timestamp).total_seconds() / (365.25*86400) for a,b in zip(samples, samples[1:])])
    return {
        "status": "observed_velocity_integral", "source": series.source,
        "reference_frame": series.reference_frame, "moving_plate": series.moving_plate,
        "reference_plate": series.reference_plate, "latitude": series.latitude,
        "longitude": series.longitude, "basis": "east_north_up", "normal_enu": series.normal_enu,
        "start": samples[0].timestamp.isoformat(), "end": samples[-1].timestamp.isoformat(),
        "relative_velocity_mm_year": (np.array(samples[-1].moving_velocity_mm_year)-samples[-1].reference_velocity_mm_year).tolist(),
        "projected_displacement_mm": float(np.sum((rates[:-1]+rates[1:])*0.5*intervals)),
        "sample_count": len(samples), "max_gap_days": float(intervals.max()*365.25),
        "interpretation": "relative_displacement_not_elastic_energy_or_strain",
        "elastic_strain_available": False,
    }

# Registry separates import-ready providers from documented access dependencies.
PROVIDERS = [
    {"id": "unr_midas", "name": "Nevada Geodetic Laboratory · MIDAS", "kind": "station_velocities",
     "status": "adapter_ready", "url": "https://geodesy.unr.edu/PlugNPlayPortal.php",
     "reference_frame": "IGS20", "citation": "https://doi.org/10.1002/2015JB012552"},
    {"id": "gsrm_euler", "name": "GSRM · Euler plate model", "kind": "long_term_kinematic_model",
     "status": "adapter_ready", "url": "https://geodesy.unr.edu/GSRM/poles.IGS08",
     "reference_frame": "IGS08", "citation": "https://doi.org/10.1002/2014GC005407"},
    {"id": "normalized_json", "name": "GNSS / velocity JSON", "kind": "normalized_velocity_series",
     "status": "adapter_ready", "url": "", "reference_frame": "explicit_per_import"},
    {"id": "earthscope", "name": "EarthScope · NOTA / GNSS", "kind": "gnss_observations",
     "status": "authentication_and_processing_required", "url": "https://docs.earthscope.org/sdk/gnss-obs-tutorial",
     "reference_frame": "requires_solution_processing"},
]


class ProviderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    provider: Literal["unr_midas", "gsrm_euler"]
    latitude: float = Field(default=7.8, ge=-90, le=90)
    longitude: float = Field(default=-80.5, ge=-180, le=180)


def parse_midas(text):
    """Official 27-column MIDAS format: m/year -> mm/year; regional stations."""
    result = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        columns = line.split()
        if len(columns) < 27:
            raise ValueError("Unexpected MIDAS format")
        lat,lon = float(columns[24]),(float(columns[25])+180)%360-180
        if not 5 <= lat <= 12 or not -85 <= lon <= -76:
            continue
        velocity = [float(x)*1000 for x in columns[8:11]]
        uncertainty = [float(x)*1000 for x in columns[11:14]]
        numeric = velocity+uncertainty+[lat,lon,float(columns[2]),float(columns[3])]
        if not np.isfinite(numeric).all() or min(uncertainty)<0 or float(columns[3])<=float(columns[2]):
            raise ValueError("Invalid MIDAS values")
        result.append({"id": columns[0], "latitude": lat,"longitude": lon,
                       "velocity_enu_mm_year": velocity, "uncertainty_enu_mm_year": uncertainty,
                       "start_decimal_year": float(columns[2]),"end_decimal_year": float(columns[3])})
    if not result:
        raise ValueError("No regional MIDAS stations")
    return result


def euler_velocity(pole, latitude, longitude):
    """omega cross r on a 6371 km sphere; deg/Myr -> local ENU mm/year."""
    pole_lat,pole_lon,rate = pole
    phi,lam = np.radians([pole_lat,pole_lon])
    omega = np.radians(rate)/1e6*np.array([np.cos(phi)*np.cos(lam),np.cos(phi)*np.sin(lam),np.sin(phi)])
    lat,lon = np.radians([latitude,longitude])
    up = np.array([np.cos(lat)*np.cos(lon),np.cos(lat)*np.sin(lon),np.sin(lat)])
    east,north = np.array([-np.sin(lon),np.cos(lon),0]),np.array([-np.sin(lat)*np.cos(lon),-np.sin(lat)*np.sin(lon),np.cos(lat)])
    velocity = np.cross(omega,up*6371e6)
    return [float(velocity@east),float(velocity@north),float(velocity@up)]


def parse_euler_poles(text, latitude, longitude):
    poles = {}
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        c = line.split()
        if len(c) != 4:
            raise ValueError("Unexpected Euler pole format")
        pole = [float(x) for x in c[:3]]
        if not np.isfinite(pole).all() or abs(pole[0])>90 or abs(pole[1])>180:
            raise ValueError("Invalid Euler pole")
        poles[c[3]] = pole
    if not {"CO","NZ","PM"}.issubset(poles):
        raise ValueError("Required plate poles missing")
    velocities = {plate: euler_velocity(poles[code],latitude,longitude) for plate,code in [("Cocos","CO"),("Nazca","NZ"),("Panama Block","PM")]}
    return {"latitude": latitude,"longitude": longitude,"velocities_enu_mm_year": velocities,
            "relative_to_panama_mm_year": {plate:(np.array(velocities[plate])-velocities["Panama Block"]).tolist() for plate in ["Cocos","Nazca"]},
            "interpretation": "long_term_rigid_plate_model_not_current_strain"}


def fetch_provider(request: ProviderRequest):
    import httpx
    from datetime import timezone
    urls = {"unr_midas": "https://geodesy.unr.edu/gps_timeseries/IGS20/midas/midas.IGS.txt",
            "gsrm_euler": "https://geodesy.unr.edu/GSRM/poles.IGS08"}
    # Fixed HTTPS origins; no arbitrary URLs or silent substitution between frames.
    url = urls[request.provider]
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        response = client.get(url)
        response.raise_for_status()
    result = {"stations": parse_midas(response.text)} if request.provider == "unr_midas" else parse_euler_poles(response.text,request.latitude,request.longitude)
    provider = next(p for p in PROVIDERS if p["id"] == request.provider)
    return dict(result, provider=request.provider, source=url, reference_frame=provider["reference_frame"],
                fetched_at=datetime.now(timezone.utc).isoformat(), citation=provider["citation"],
                basis="east_north_up", elastic_strain_available=False)
