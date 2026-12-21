"""Depth-aware descriptive clustering; no forecasting or hazard inference."""
import json
from hashlib import sha256
from math import atan2, cos, degrees, radians, sin, sqrt

import numpy as np
from sklearn.cluster import DBSCAN
from sklearn.metrics.pairwise import haversine_distances

EARTH_RADIUS_KM = 6371.0088
COLORS = ["#65d8d0", "#f5b965", "#ab9cf4", "#79b6f2", "#ef9fb7", "#a7d47c"]


def cluster_events(events, eps_km=25.0, min_samples=3, depth_eps_km=3.0):
    """Return summaries and memberships for exactly the supplied observations.

    Neighbors must satisfy both horizontal and vertical tolerances. These are
    neighbor distances, not group extents. Time is filtered, not a distance.
    Sorted IDs stabilize border-point assignment for a fixed event set.
    """
    ordered = sorted(events, key=lambda event: event["id"])
    output = {"method": "DBSCAN", "metric": "max_normalized_horizontal_vertical", "scope": "filtered_observations",
              "parameters": {"eps_km": eps_km, "min_samples": min_samples, "depth_eps_km": depth_eps_km},
              "groups": [], "noise_count": len(ordered), "analyzed_count": len(ordered)}
    memberships = {event["id"]: None for event in ordered}
    if len(ordered) < min_samples:
        return output, memberships
    coordinates = np.radians([[event["latitude"], event["longitude"]] for event in ordered])
    horizontal = haversine_distances(coordinates) * EARTH_RADIUS_KM / eps_km
    depths_array = np.array([event["depth"] for event in ordered])
    distances = np.maximum(horizontal, np.abs(depths_array[:, None] - depths_array) / depth_eps_km)
    np.fill_diagonal(distances, 0)
    labels = DBSCAN(eps=1.0, min_samples=min_samples, metric="precomputed", n_jobs=1).fit_predict(distances)
    groups = []
    for label in sorted(set(labels) - {-1}):
        members = [event for event, assigned in zip(ordered, labels) if assigned == label]
        ids = [event["id"] for event in members]
        # JSON-style separation prevents ambiguous ID concatenation.
        identity = "group:" + sha256(json.dumps(ids).encode()).hexdigest()[:12]
        x = y = z = 0.0
        for event in members:
            lat, lon = radians(event["latitude"]), radians(event["longitude"])
            x += cos(lat) * cos(lon)
            y += cos(lat) * sin(lon)
            z += sin(lat)
        depths = [event["depth"] for event in members]
        timestamps = [event["timestamp"] for event in members]
        groups.append({"id": identity, "event_ids": ids, "count": len(members),
                       "latitude": degrees(atan2(z, sqrt(x*x + y*y))),
                       "longitude": degrees(atan2(y, x)),
                       "max_magnitude": max(event["magnitude"] for event in members),
                       "min_depth": min(depths), "max_depth": max(depths),
                       "first_event": min(timestamps), "last_event": max(timestamps)})
        for event_id in ids:
            memberships[event_id] = identity
    groups.sort(key=lambda group: (-group["count"], group["id"]))
    for index, group in enumerate(groups):
        group.update(number=index + 1, color=COLORS[index % len(COLORS)])
    output.update(groups=groups, noise_count=int(np.sum(labels == -1)))
    return output, memberships
