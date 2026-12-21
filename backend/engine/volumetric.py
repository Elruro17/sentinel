"""Local geometric exploration, not fault inversion or seismic prediction."""
import numpy as np
from sklearn.decomposition import PCA
from scipy.spatial import Delaunay, QhullError
from engine.clustering import EARTH_RADIUS_KM
from engine.fault_inversion import seismic_moment_nm


def local_coordinates(events):
    if not events:
        return {"latitude": 0, "longitude": 0}, np.empty((0, 3))
    lat = np.radians([e["latitude"] for e in events])
    lon = np.radians([e["longitude"] for e in events])
    center_lon = np.arctan2(np.sin(lon).mean(), np.cos(lon).mean())
    center_lat = np.arctan2(np.sin(lat).mean(), np.sqrt((np.cos(lat)*np.cos(lon)).mean()**2 + (np.cos(lat)*np.sin(lon)).mean()**2))
    delta = lon - center_lon
    east = np.cos(lat) * np.sin(delta)
    north = np.cos(center_lat)*np.sin(lat) - np.sin(center_lat)*np.cos(lat)*np.cos(delta)
    angle = np.arccos(np.clip(np.sin(center_lat)*np.sin(lat)+np.cos(center_lat)*np.cos(lat)*np.cos(delta), -1, 1))
    factor = np.ones_like(angle)
    np.divide(angle, np.sin(angle), out=factor, where=np.abs(angle) > 1e-10)
    points = np.column_stack((EARTH_RADIUS_KM*factor*east, EARTH_RADIUS_KM*factor*north, [e["depth"] for e in events]))
    return {"latitude": float(np.degrees(center_lat)), "longitude": float(np.degrees(center_lon))}, points


def fit_plane(points, ids, residual_km=1.0):
    """Seeded three-point RANSAC with orthogonal PCA refinement and quality gates."""
    if len(points) < 6:
        return {"status": "insufficient_points"}
    rng = np.random.default_rng(42)
    best = np.zeros(len(points), dtype=bool)
    best_error = float("inf")
    for _ in range(128):
        a, b, c = points[rng.choice(len(points), 3, replace=False)]
        normal = np.cross(b-a, c-a)
        norm = np.linalg.norm(normal)
        if norm < 1e-8:
            continue
        distance = np.abs((points-a) @ (normal/norm))
        mask = distance <= residual_km
        error = float(np.mean(distance[mask]**2))
        if mask.sum() > best.sum() or (mask.sum() == best.sum() and error < best_error):
            best, best_error = mask, error
    if best.sum() < max(6, np.ceil(len(points)*0.7)):
        return {"status": "weak_consensus"}
    inliers = points[best]
    pca = PCA(n_components=3).fit(inliers)
    variance = pca.explained_variance_
    if variance[0] < 1e-8 or variance[1] / variance[0] < 0.02:
        return {"status": "degenerate_geometry"}
    if variance[2] / variance[1] > 0.2:
        return {"status": "diffuse_geometry"}
    normal = pca.components_[2].copy()
    if normal[2] < 0:
        normal *= -1
    projected = (inliers-pca.mean_) @ pca.components_[:2].T
    lo, hi = projected.min(axis=0), projected.max(axis=0)
    corners = [pca.mean_ + u*pca.components_[0] + v*pca.components_[1] for u,v in [(lo[0],lo[1]),(hi[0],lo[1]),(hi[0],hi[1]),(lo[0],hi[1])]]
    dip = float(np.degrees(np.arccos(np.clip(abs(normal[2]),0,1))))
    # Unoriented strike in east/north/down coordinates; no geological slip sense.
    strike = None if dip < 0.1 else float(np.degrees(np.arctan2(normal[1], -normal[0])) % 180)
    return {"status": "candidate", "method": "RANSAC_orthogonal_PCA", "corners": [c.tolist() for c in corners],
            "strike_deg": strike, "dip_deg": dip, "inlier_count": int(best.sum()), "sample_count": len(points),
            "inlier_ids": [identity for identity, flag in zip(ids, best) if flag],
            "rms_km": float(np.sqrt(np.mean(((inliers-pca.mean_) @ normal)**2))),
            "extent_km": (hi-lo).tolist(), "residual_threshold_km": residual_km,
            "constant_depth": bool(np.ptp(inliers[:, 2]) < 1e-8),
            "location_uncertainty": "unavailable", "interpretation": "geometric_candidate_only"}


def triangulate_layer(points, ids, horizontal_km=25, vertical_km=3):
    """Piecewise linear observed-depth mesh, without unsupported long edges."""
    # Partition before XY triangulation: stacked observations must not erase
    # one another or obstruct valid neighborhoods on a different depth sheet.
    ordered = sorted(zip(points, ids), key=lambda pair: (pair[0][2], pair[1]))
    sheets = []
    for point, identity in ordered:
        if not sheets or point[2] - sheets[-1][0][0][2] > vertical_km:
            sheets.append([])
        sheets[-1].append((point, identity))
    output = {"vertices": [], "vertex_event_ids": [], "triangles": [],
              "ambiguous_observations": 0, "interpretation": "interpolated_observed_depth_only",
              "method": "depth_partitioned_delaunay", "horizontal_limit_km": horizontal_km,
              "vertical_limit_km": vertical_km, "sheets": [], "rejected_horizontal": 0,
              "supported_event_count": 0}
    supported = set()
    for sheet in sheets:
        locations = {}
        for point, identity in sheet:
            locations.setdefault(tuple(point[:2]), []).append((point[2], identity))
        vertices, memberships = [], []
        for xy, samples in sorted(locations.items()):
            vertices.append([*xy, float(np.mean([sample[0] for sample in samples]))])
            memberships.append([sample[1] for sample in samples])
        offset = len(output["vertices"])
        output["vertices"].extend(vertices)
        output["vertex_event_ids"].extend(memberships)
        report = {"min_depth": float(sheet[0][0][2]), "max_depth": float(sheet[-1][0][2]),
                  "observations": len(sheet), "locations": len(vertices), "triangles": 0}
        output["sheets"].append(report)
        if len(vertices) < 3:
            report["status"] = "insufficient_support"
            continue
        coordinates = np.array(vertices)
        try:
            triangles = Delaunay(coordinates[:, :2]).simplices
        except QhullError:
            report["status"] = "degenerate_geometry"
            continue
        for triangle in triangles:
            samples = coordinates[triangle]
            horizontal = np.linalg.norm(samples[:, None, :2]-samples[None, :, :2], axis=2)
            if horizontal.max() <= horizontal_km and np.ptp(samples[:,2]) <= vertical_km:
                output["triangles"].append((triangle + offset).tolist())
                report["triangles"] += 1
                supported.update(identity for index in triangle for identity in memberships[index])
            else:
                output["rejected_horizontal"] += 1
        report["status"] = "modeled" if report["triangles"] else "unsupported_edges"
    output["supported_event_count"] = len(supported)
    output["unsupported_event_count"] = len(ids) - len(supported)
    status = "modeled" if output["triangles"] else (
        "unsupported_edges" if any(s["status"] == "unsupported_edges" for s in output["sheets"]) else
        "degenerate_geometry" if any(s["status"] == "degenerate_geometry" for s in output["sheets"]) else
        "insufficient_support")
    return dict(output, status=status)


def model_volume(events, groups, eps_km=25, depth_eps_km=3, profile=None):
    ordered = sorted(events, key=lambda e: e["id"])
    origin, points = local_coordinates(ordered)
    lookup = {e["id"]: p for e,p in zip(ordered,points)}
    voxels = {}
    for event, point in zip(ordered, points):
        key = tuple(np.floor(point).astype(int))
        voxel = voxels.setdefault(key, {"center": (np.array(key)+0.5).tolist(), "count": 0, "event_ids": [], "max_magnitude": event["magnitude"]})
        voxel["count"] += 1
        voxel["event_ids"].append(event["id"])
        voxel["max_magnitude"] = max(voxel["max_magnitude"], event["magnitude"])
        moment = seismic_moment_nm(event["magnitude"], event.get("magnitude_type"))
        voxel.setdefault("moment_nm", 0.0)
        voxel.setdefault("moment_event_count", 0)
        if moment is not None:
            voxel["moment_nm"] += moment
            voxel["moment_event_count"] += 1
    planes = []
    layer_meshes = []
    for group in groups:
        plane = fit_plane(np.array([lookup[i] for i in group["event_ids"]]), group["event_ids"], profile.plane_residual_km if profile else 1.0)
        plane.update(group_id=group["id"], color=group["color"], number=group["number"])
        planes.append(plane)
        mesh = triangulate_layer(np.array([lookup[i] for i in group["event_ids"]]), group["event_ids"], eps_km, depth_eps_km)
        mesh.update(group_id=group["id"], color=group["color"], number=group["number"])
        layer_meshes.append(mesh)
    eligible = sum(v["moment_event_count"] for v in voxels.values())
    weighted = bool(profile and profile.moment_weighting and eligible)
    for voxel in voxels.values():
        voxel["moment_nm"] = voxel["moment_nm"] if voxel["moment_event_count"] else None
        voxel["weight"] = voxel["moment_nm"] if weighted else voxel["count"]
    return {"coordinate_system": "local_azimuthal_equidistant_east_north_depth_km", "origin": origin,
            "points": [{"id": e["id"], "position": p.tolist()} for e,p in zip(ordered,points)],
            "voxel_size_km": 1, "voxel_weight": "seismic_moment_nm" if weighted else "observation_count", "voxels": list(voxels.values()),
            "planes": planes, "layer_meshes": layer_meshes, "moment_weighting_available": bool(eligible),
            "moment_coverage": {"eligible_events": eligible, "total_events": len(events), "unknown_or_non_mw": len(events)-eligible},
            "profile": profile.model_dump() if profile else None}
