"""Pure builders for the v2 portfolio view (risk map, factor chart, alert/constituency/entry-point
formatting). No Streamlit session state here, so everything is unit-testable."""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

import altair as alt
import pandas as pd

TIER_COLORS = {"Critical": "#c62f2f", "High": "#e5672a", "Watch": "#d9a521", "Low": "#7d8796"}
TIER_RGB = {"Critical": [198, 47, 47], "High": [229, 103, 42], "Watch": [217, 165, 33], "Low": [125, 135, 150]}
COMPONENT_LABELS = {"stakes": "Stakes (severity x exposure)", "stage": "Process stage",
                    "timing": "Time to vote", "momentum": "Momentum (news + social)"}
COMPONENT_COLORS = ["#3b74c4", "#8fb1e3", "#9aa3ad", "#cfd5dc"]
FRAME_NAMES = {"economic": "economic", "housing": "housing", "local_control": "local-control",
               "neighborhood": "neighborhood", "fairness": "fairness"}


def short_city(city: str) -> str:
    return str(city or "").split(",")[0]


def delta_text(r: dict) -> str:
    d = r.get("delta")
    if d is None or d == 0:
        return ""
    return f"▲ {d}" if d > 0 else f"▼ {-d}"


GOOD_GREEN = "#2fae6b"


def map_frame(risk: list[dict], profile: dict, good: dict[str, str] | None = None) -> pd.DataFrame:
    """`good`: {item_id: hover text} for markets with good news (a favourable rule passed); drawn green."""
    good = good or {}
    rows = []
    for r in risk:
        if r.get("lat") is None:
            continue
        rev = float(((profile.get("cities") or {}).get(r["city"]) or {}).get("annual_revenue_usd") or 1e5)
        rows.append({"city": short_city(r["city"]), "full_city": r["city"], "lat": r["lat"], "lon": r["lon"],
                     "score": r["score"], "tier": r["tier"], "radius": 25000 + 9000 * math.sqrt(rev / 1e6),
                     "size": 120 + 60 * math.sqrt(rev / 1e6), "color": TIER_RGB[r["tier"]],
                     "label": f"{short_city(r['city'])}  {r['score']}",
                     "watchlist": ("public sources" if not r.get("simulated", True) else
                                   "watchlist only" if not r.get("investigable", True) else "investigable"),
                     "drivers": "; ".join(x.rsplit(' (+', 1)[0] for x in r.get("drivers", [])[:2]),
                     "good": r.get("item_id") in good, "good_news": good.get(r.get("item_id"), "")})
    return pd.DataFrame(rows)


STATES = {"AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
          "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida",
          "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa",
          "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
          "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri",
          "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
          "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio",
          "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
          "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
          "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming"}
GEO = Path(__file__).parent / "data" / "geo" / "us-states.json"   # us-atlas states-10m (public domain)


@lru_cache(maxsize=1)
def _states_topo() -> dict:
    return json.loads(GEO.read_text())


CHAR_DEG, LABEL_H, GAP = 0.62, 1.5, 1.35   # label size in lon/lat degrees at national zoom (approximate)


def _boxes_overlap(a: tuple, b: tuple) -> bool:
    return not (a[1] <= b[0] or b[1] <= a[0] or a[3] <= b[2] or b[3] <= a[2])


def _label_positions(df: pd.DataFrame) -> pd.DataFrame:
    """Place labels without overlaps: highest risk first, each tries right, left, above, below its dot and
    takes the first spot that hits no placed label and no other city's dot."""
    dots = [(r["lon"] - .8, r["lon"] + .8, r["lat"] - .7, r["lat"] + .7) for _, r in df.iterrows()]
    placed, rows = [], []
    for _, r in df.sort_values("score", ascending=False).iterrows():
        w, lon, lat = CHAR_DEG * len(str(r["label"])), r["lon"], r["lat"]
        own = (lon - .8, lon + .8, lat - .7, lat + .7)
        options = [(lon + GAP, lat, "left", (lon + GAP, lon + GAP + w, lat - LABEL_H / 2, lat + LABEL_H / 2)),
                   (lon - GAP, lat, "right", (lon - GAP - w, lon - GAP, lat - LABEL_H / 2, lat + LABEL_H / 2)),
                   (lon, lat + 1.7, "center", (lon - w / 2, lon + w / 2, lat + .95, lat + .95 + LABEL_H)),
                   (lon, lat - 1.8, "center", (lon - w / 2, lon + w / 2, lat - 1.05 - LABEL_H, lat - 1.05))]
        choice = options[0]
        for opt in options:
            inside = opt[3][0] >= -124.5 and opt[3][1] <= -66.5 and opt[3][2] >= 24.5 and opt[3][3] <= 49.5
            if inside and not any(_boxes_overlap(opt[3], x) for x in placed) and \
                    not any(_boxes_overlap(opt[3], d) for d in dots if d != own):
                choice = opt
                break
        placed.append(choice[3])
        rows.append({**r.to_dict(), "llon": choice[0], "llat": choice[1], "align": choice[2]})
    return pd.DataFrame(rows)


def heat_map(df: pd.DataFrame, height: int = 430):
    """Risk heatmap: each watched market's state shaded by its risk index (light = low, deep red = critical),
    a dot per city sized by score, and non-overlapping labels. Unwatched states stay neutral."""
    df = df.copy()
    df["state"] = [STATES.get(str(c).rsplit(",", 1)[-1].strip(), "") for c in df["full_city"]]
    by_state = df.sort_values("score").drop_duplicates("state", keep="last")
    topo = alt.InlineData(values=_states_topo(), format=alt.DataFormat(type="topojson", feature="states"))
    proj = {"type": "albersUsa"}
    lower48 = "indexof(['Alaska', 'Hawaii', 'Puerto Rico'], datum.properties.name) < 0"
    base = alt.Chart(topo).mark_geoshape(fill="#8b93a1", fillOpacity=0.10, stroke="#8b93a1", strokeOpacity=0.28,
                                          strokeWidth=0.5).transform_filter(lower48).project(**proj)
    heat = alt.Chart(topo).mark_geoshape(stroke="#ffffff", strokeWidth=0.8, strokeOpacity=0.6).encode(
        color=alt.Color("score:Q", scale=alt.Scale(domain=[0, 29.9, 30, 55, 75, 100],
                                                   range=["#4f5866", "#6a717c", "#d9a521", "#e5672a", "#c62f2f",
                                                          "#8f1d1d"], interpolate="rgb"),
                        legend=None),
        tooltip=[alt.Tooltip("full_city:N", title="Market"), alt.Tooltip("score:Q", title="Risk index"),
                 alt.Tooltip("tier:N", title="Tier"), alt.Tooltip("drivers:N", title="Drivers")],
    ).transform_lookup(lookup="properties.name",
                       from_=alt.LookupData(by_state, "state", ["score", "tier", "full_city", "drivers"])
                       ).transform_filter("isValid(datum.score)").project(**proj)
    pts = alt.Chart(df).mark_circle(stroke="#ffffff", strokeWidth=1.2, opacity=1).encode(
        longitude="lon:Q", latitude="lat:Q",
        size=alt.Size("score:Q", scale=alt.Scale(domain=[0, 100], range=[25, 150]), legend=None),
        color=alt.Color("tier:N", scale=alt.Scale(domain=list(TIER_COLORS), range=list(TIER_COLORS.values())),
                        legend=None),
        tooltip=[alt.Tooltip("full_city:N", title="Market"), alt.Tooltip("score:Q", title="Risk index"),
                 alt.Tooltip("tier:N", title="Tier"), alt.Tooltip("drivers:N", title="Drivers")]).project(**proj)
    tip = [alt.Tooltip("full_city:N", title="Market"), alt.Tooltip("good_news:N", title="Good news"),
           alt.Tooltip("score:Q", title="Risk index"), alt.Tooltip("tier:N", title="Tier"),
           alt.Tooltip("drivers:N", title="Drivers")]
    good = df[df["good"]] if "good" in df else df.iloc[0:0]
    ring = alt.Chart(good).mark_circle(filled=False, stroke=GOOD_GREEN, strokeWidth=2.2, size=420, opacity=0.9
                                       ).encode(longitude="lon:Q", latitude="lat:Q", tooltip=tip).project(**proj)
    halo = alt.Chart(good).mark_circle(color=GOOD_GREEN, opacity=0.16, size=900).encode(
        longitude="lon:Q", latitude="lat:Q").project(**proj)
    gdot = alt.Chart(good).mark_circle(color=GOOD_GREEN, stroke="#ffffff", strokeWidth=1.2, opacity=1, size=110
                                       ).encode(longitude="lon:Q", latitude="lat:Q", tooltip=tip).project(**proj)
    hot = df[df["score"] >= 55]
    glow = alt.Chart(hot).mark_circle(opacity=0.22).encode(
        longitude="lon:Q", latitude="lat:Q",
        size=alt.Size("score:Q", scale=alt.Scale(domain=[55, 100], range=[500, 1100]), legend=None),
        color=alt.Color("tier:N", scale=alt.Scale(domain=list(TIER_COLORS), range=list(TIER_COLORS.values())),
                        legend=None)).project(**proj)
    lab = _label_positions(df)
    layers = [base, heat] + ([glow] if not hot.empty else []) + [pts] + \
        ([halo, ring, gdot] if not good.empty else [])
    for align in ("center", "left", "right"):
        sub = lab[lab["align"] == align]
        if sub.empty:
            continue
        layers.append(alt.Chart(sub).mark_text(align=align, baseline="middle", fontSize=12, fontWeight=600,
                                               stroke="#0e1117", strokeWidth=3.5, strokeOpacity=0.7).encode(
            longitude="llon:Q", latitude="llat:Q", text="label:N").project(**proj))
        layers.append(alt.Chart(sub).mark_text(align=align, baseline="middle", fontSize=12, fontWeight=600,
                                               color="#f5f6f8").encode(
            longitude="llon:Q", latitude="llat:Q", text="label:N").project(**proj))
    return alt.layer(*layers).resolve_scale(size="independent", color="independent").properties(
        height=height).configure_view(stroke=None)


def heat_legend(good: bool = False) -> str:
    """HTML legend for heat_map (tier thresholds from config.TIERS); `good` adds the good-news marker."""
    g = ("<span class='pp-legend-good'><i></i>Good news: a favourable rule passed (hover for what)</span>"
         if good else "")
    return ("<div class='pp-legend'><span class='pp-legend-bar'></span>"
            "<span class='pp-legend-ticks'><span>Low</span><span>Watch 30</span><span>High 55</span>"
            f"<span>Critical 75</span></span>{g}</div>")


def altair_map(df: pd.DataFrame):
    """Kept for callers that want the plain dot map."""
    return heat_map(df, 330)


def factor_chart(risk: list[dict], live: bool = False):
    names = {**COMPONENT_LABELS, "momentum": "Momentum (news only)"} if live else COMPONENT_LABELS
    rows = []
    order = [short_city(r["city"]) for r in risk]
    for r in risk:
        for k, v in r["components"].items():
            rows.append({"city": short_city(r["city"]), "factor": names[k], "points": v,
                         "score": r["score"], "tier": r["tier"]})
    df = pd.DataFrame(rows)
    bars = alt.Chart(df).mark_bar(size=16).encode(
        y=alt.Y("city:N", sort=order, title=None),
        x=alt.X("sum(points):Q", title="Risk index (points)", scale=alt.Scale(domain=[0, 100])),
        color=alt.Color("factor:N", scale=alt.Scale(domain=list(names.values()), range=COMPONENT_COLORS),
                        legend=alt.Legend(orient="bottom", title=None, columns=2)),
        order=alt.Order("factor:N"),
        tooltip=["city:N", "factor:N", alt.Tooltip("points:Q", format=".1f"), "score:Q"])
    rules = alt.Chart(pd.DataFrame({"x": [30, 55, 75], "t": ["Watch", "High", "Critical"]})).mark_rule(
        strokeDash=[3, 3], color="#999").encode(x="x:Q")
    labels = alt.Chart(pd.DataFrame({"x": [30, 55, 75], "t": ["Watch", "High", "Critical"]})).mark_text(
        dy=-6, fontSize=10, color="#888", align="left", dx=3).encode(x="x:Q", y=alt.value(0), text="t:N")
    return (bars + rules + labels).properties(height=max(200, 30 * len(order) + 40))


def movability_class(m: str) -> str:
    return {"most movable": "acc", "movable": "acc", "somewhat": "", "hard to move": "warn"}.get(m, "")


def constituency_line(c: dict) -> str:
    frame = FRAME_NAMES.get(c.get("best_frame") or "", c.get("best_frame") or "best")
    return f"Moves most on the {frame} angle ({c['best_lift']:+.2f} pts)"


def when_text(days: int | None) -> str:
    if days is None:
        return "no fixed date"
    if days == 0:
        return "today"
    if days < 0:
        return "yesterday" if days == -1 else f"{-days} days ago"
    return "tomorrow" if days == 1 else f"in {days} days"
