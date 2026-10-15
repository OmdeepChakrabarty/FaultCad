"""Deterministic kinematics + thermal estimates for the MVP.

Every public function returns labeled results. Nothing here calls the LLM or
reads geometry from disk.
"""
import math

LABEL = "verified-arithmetic"


def fourbar_positions(l_ground, l_crank, l_coupler, l_rocker, theta_deg):
    """Exact loop closure for a grounded four-bar.

    Returns (O0, O1, A, B) coordinates in mm, or None if no assembly
    (distance outside allowable range).
    """
    th = math.radians(theta_deg)
    O0 = (0.0, 0.0)
    O1 = (float(l_ground), 0.0)
    A = (l_crank * math.cos(th), l_crank * math.sin(th))
    d = math.hypot(A[0] - O1[0], A[1] - O1[1])
    if d < 1e-9 or d > l_coupler + l_rocker or d < abs(l_coupler - l_rocker):
        return None
    # angle between O1->A and O1->B from law of cosines.
    cosang = (d*d + l_rocker*l_rocker - l_coupler*l_coupler) / (2.0*d*l_rocker)
    cosang = max(-1.0, min(1.0, cosang))
    base = math.atan2(A[1] - O1[1], A[0] - O1[0])
    ang = base - math.acos(cosang)   # lower branch
    B = (O1[0] + l_rocker*math.cos(ang), O1[1] + l_rocker*math.sin(ang))
    return (O0, O1, A, B)


def _transmission_angle(l_ground, l_crank, l_coupler, l_rocker, theta_deg):
    sol = fourbar_positions(l_ground, l_crank, l_coupler, l_rocker, theta_deg)
    if sol is None:
        return None
    _, O1, A, B = sol
    v_c = (B[0] - A[0], B[1] - A[1])          # coupler
    v_o = (B[0] - O1[0], B[1] - O1[1])          # output (rocker)
    den = math.hypot(*v_c) * math.hypot(*v_o)
    if den == 0:
        return None
    cosmu = (v_c[0]*v_o[0] + v_c[1]*v_o[1]) / den
    cosmu = max(-1.0, min(1.0, cosmu))
    mu = math.degrees(math.acos(abs(cosmu)))
    return min(mu, 180.0 - mu)


def fourbar_min_transmission_angle(l_ground, l_crank, l_coupler, l_rocker, n=360):
    vals = [_transmission_angle(l_ground, l_crank, l_coupler, l_rocker, i*360.0/n)
            for i in range(n)]
    valid = [v for v in vals if v is not None]
    return (min(valid) if valid else None, len(valid), n)


def gear_ratio(z_driver, z_driven):
    if z_driver in (0, None) or z_driven in (0, None):
        return None
    return z_driven / z_driver


def shaft_power_loss_kw(power_kw, efficiency):
    if power_kw is None:
        return None
    return power_kw * (1.0 - efficiency)


THERMAL_SCENARIOS = {
    "nominal":  {"ambient_c": 25.0, "load_fraction": 1.0,  "h_w_per_m2k": 200.0,
                 "cooling": "sea-water coolant, normal flow", "eta_mesh": 0.96},
    "best":     {"ambient_c": 20.0, "load_fraction": 0.8,   "h_w_per_m2k": 350.0,
                 "cooling": "forced, clean filters, cold water", "eta_mesh": 0.97},
    "adverse":  {"ambient_c": 40.0, "load_fraction": 1.0,   "h_w_per_m2k": 100.0,
                 "cooling": "natural convection, degraded flow/filters", "eta_mesh": 0.94},
}


def thermal_engine_bay(rated_power_kw, scenario, area_m2, mass_kg, cp_j_per_kgk, missing_data):
    """Lumped-capacitance steady-state estimate. Labelled 'estimate'."""
    s = THERMAL_SCENARIOS.get(scenario, THERMAL_SCENARIOS["nominal"])
    power_kw = rated_power_kw * s["load_fraction"]
    eta = s["eta_mesh"]
    loss_kw = power_kw * (1.0 - eta)
    loss_w = loss_kw * 1000.0
    area = max(area_m2, 1e-4)
    h = s["h_w_per_m2k"]
    dt = loss_w / (h * area)
    steady_c = s["ambient_c"] + dt
    # transient time constant (lumped)
    tau_s = (mass_kg * cp_j_per_kgk) / (h * area)
    warnings = []
    if missing_data:
        warnings.extend(missing_data)
    if steady_c >= 100:
        status = "critical"
    elif steady_c >= 85:
        status = "warning"
    else:
        status = "acceptable"
    return {
        "label": "estimate",
        "model": "lumped-capacitance, 1-D convection, steady state",
        "scenario": scenario,
        "assumptions": s,
        "inputs": {"rated_power_kw": rated_power_kw, "area_m2": area_m2,
                   "mass_kg": mass_kg, "cp_j_per_kgk": cp_j_per_kgk},
        "power_loss_kw": round(loss_kw, 3),
        "temperature_rise_c": round(dt, 2),
        "steady_state_c": round(steady_c, 2),
        "time_constant_s": round(tau_s, 1),
        "status": status,
        "warnings": warnings,
        "refs": ["PR-THM-01", "PR-MAT-01"],
    }


def thermal_components(assembly_id, scenario, rated_power_kw, area_m2, mass_kg, cp_j_per_kgk, missing_data):
    """Allocate the lumped model across parts by declared heat-share weights.

    This is a *stated allocation heuristic*, not CFD. Parts with zero share sit
    at ambient. Weights are exposed in the response so the assumption is visible.
    """
    shares = {
        "ASM-ENGINE-BAY-01": {
            "engine-block-proxy": 0.62, "marine-gearbox-proxy": 0.18,
            "propeller-shaft-proxy": 0.12, "thrust-bearing-100mm": 0.08,
        },
        "ASM-GEARTRAIN-01": {
            "spur-gear-18t-m2": 0.15, "spur-gear-30t-m2": 0.15,
            "shaft-6mm": 0.20, "bearing-608zz": 0.50,
        },
    }
    total = thermal_engine_bay(rated_power_kw, scenario, area_m2, mass_kg, cp_j_per_kgk, missing_data)
    weights = shares.get(assembly_id, {})
    out = {}
    for part, share in weights.items():
        t = total["assumptions"]["ambient_c"] + total["temperature_rise_c"] * share
        out[part] = {"label": "estimate", "temperature_c": round(t, 2), "heat_share": share,
                     "status": "critical" if t >= 100 else "warning" if t >= 85 else "acceptable"}
    return out


def kinematics_engine_bay(angle_deg, gear_ratio):
    if gear_ratio in (None, 0):
        return {"label": "verified-arithmetic", "propeller_rpm_factor": None}
    return {
        "label": "verified-arithmetic",
        "propeller_rpm_factor": round(1.0 / gear_ratio, 6),
        "note": "propeller rpm / engine rpm = 1 / reduction ratio",
    }
