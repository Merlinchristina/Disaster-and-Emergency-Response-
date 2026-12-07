"""OSRM and OpenStreetMap-based routing engine adapter with segment blockage exclusion."""

from __future__ import annotations

import json
import math
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

# Haversine distance in meters between two (lat, lon) coordinates
def haversine_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0  # Earth radius in meters
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(delta_lambda / 2.0) ** 2)
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return r * c


def point_distance_to_segment_m(
    p_lat: float, p_lon: float,
    a_lat: float, a_lon: float,
    b_lat: float, b_lon: float
) -> float:
    """Approximate distance in meters from point P to line segment AB."""
    ab_dist = haversine_distance_m(a_lat, a_lon, b_lat, b_lon)
    if ab_dist < 1e-6:
        return haversine_distance_m(p_lat, p_lon, a_lat, a_lon)

    # Use planar projection approximation locally for parameter t
    dx = (b_lon - a_lon) * math.cos(math.radians((a_lat + b_lat) / 2.0))
    dy = b_lat - a_lat
    if dx == 0 and dy == 0:
        return haversine_distance_m(p_lat, p_lon, a_lat, a_lon)

    px = (p_lon - a_lon) * math.cos(math.radians((a_lat + b_lat) / 2.0))
    py = p_lat - a_lat

    t = max(0.0, min(1.0, (px * dx + py * dy) / (dx * dx + dy * dy)))
    proj_lat = a_lat + t * (b_lat - a_lat)
    proj_lon = a_lon + t * (b_lon - a_lon)
    return haversine_distance_m(p_lat, p_lon, proj_lat, proj_lon)


def path_intersects_blockage(
    route_coords: list[tuple[float, float]],  # list of (lon, lat)
    blockage_lat: float,
    blockage_lon: float,
    buffer_radius_m: float = 75.0,
) -> bool:
    """Check if any segment in the route polyline comes within buffer_radius_m of a blockage."""
    for i in range(len(route_coords) - 1):
        p1_lon, p1_lat = route_coords[i]
        p2_lon, p2_lat = route_coords[i + 1]
        dist = point_distance_to_segment_m(
            blockage_lat, blockage_lon,
            p1_lat, p1_lon,
            p2_lat, p2_lon
        )
        if dist <= buffer_radius_m:
            return True
    return False


def query_osrm_route(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    osrm_base_url: str = "https://router.project-osrm.org",
    profile: str = "car",
    timeout_seconds: int = 8,
) -> dict[str, Any] | None:
    """
    Query an OSRM routing server (OpenStreetMap / ODbL licensed).
    Returns GeoJSON LineString coordinates, distance in meters, and duration in seconds.
    """
    # OSRM coordinate format: {longitude},{latitude};{longitude},{latitude}
    url = (
        f"{osrm_base_url.rstrip('/')}/route/v1/{profile}/"
        f"{origin_lon:.6f},{origin_lat:.6f};{dest_lon:.6f},{dest_lat:.6f}"
        f"?overview=full&geometries=geojson&alternatives=true"
    )
    req = Request(url, headers={"User-Agent": "ResQCommand-DisasterPlatform/1.0", "Accept": "application/json"})
    try:
        with urlopen(req, timeout=timeout_seconds) as response:
            data = json.loads(response.read().decode("utf-8"))
            if data.get("code") == "Ok" and data.get("routes"):
                return data
    except (HTTPError, URLError, TimeoutError, OSError, ValueError):
        return None
def select_safe_alternative_route(
    routes: list[dict[str, Any]],
    confirmed_blockages: list[dict[str, Any]],
    buffer_radius_m: float = 75.0,
) -> dict[str, Any] | None:
    """
    Given a list of candidate routes from OSRM/routing provider,
    find the first route that does not intersect any confirmed blockage.
    Returns the safe route dict or None if all candidates intersect a confirmed blockage.
    """
    for route in routes:
        geometry = route.get("geometry", {})
        coords = geometry.get("coordinates", [])
        if not coords or len(coords) < 2:
            continue
        
        # Check against all confirmed blockages
        is_blocked = False
        for blockage in confirmed_blockages:
            b_lat = blockage.get("latitude")
            b_lon = blockage.get("longitude")
            if b_lat is None or b_lon is None:
                continue
            if path_intersects_blockage(coords, b_lat, b_lon, buffer_radius_m):
                is_blocked = True
                break
        
        if not is_blocked:
            return {
                "route_found": True,
                "distance_m": route.get("distance", 0.0),
                "duration_s": route.get("duration", 0.0),
                "geometry": geometry,
                "avoided_blockage_ids": [b["id"] for b in confirmed_blockages if "id" in b],
            }
    return None
