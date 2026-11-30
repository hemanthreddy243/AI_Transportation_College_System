import { useEffect, useMemo, useState } from "react";
import L from "leaflet";
import { CircleMarker, MapContainer, Marker, Polyline, TileLayer, Tooltip, useMap, useMapEvents } from "react-leaflet";

export const ROUTE_COLORS = ["#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c", "#0891b2", "#db2777", "#65a30d", "#7c3aed", "#ca8a04", "#92400e", "#115e59", "#1e3a8a", "#a21caf"];

const busIcon = (label, color = "#111827", faded = false) =>
  L.divIcon({
    className: "",
    html: `<div class="bus-pin${faded ? " faded" : ""}" style="background:${color}"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-1px;margin-right:4px"><path d="M8 6v6M16 6v6M2 12h19.6M18 18h3s.5-1.7.8-2.8c.1-.4.2-.8.2-1.2 0-.4-.1-.8-.2-1.2l-1.4-5C20.1 6.8 19.1 6 18 6H4a2 2 0 0 0-2 2v10h3"/><circle cx="7" cy="18" r="2"/><path d="M9 18h5"/><circle cx="16" cy="18" r="2"/></svg>${label ?? ""}</div>`,
    iconSize: null,
    iconAnchor: [20, 14],
  });

const campusIcon = L.divIcon({
  className: "",
  html: `<div class="campus-pin"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-1px;margin-right:4px"><path d="M22 10 12 5 2 10l10 5 10-5z"/><path d="M6 12v5c3 3 9 3 12 0v-5"/></svg>Campus</div>`,
  iconSize: null,
  iconAnchor: [36, 14],
});

function FitBounds({ points }) {
  const map = useMap();
  const key = JSON.stringify(points);
  useEffect(() => {
    if (points.length > 1) map.fitBounds(points, { padding: [30, 30] });
    else if (points.length === 1) map.setView(points[0], 14);
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

// ---- side-by-side lanes for routes that share a road (metro-map style) ----
const LANE_GAP_PX = 5;
const vkey = (p) => `${p[0].toFixed(5)},${p[1].toFixed(5)}`;

// For every segment of every route: how many routes use that same stretch of road, and this route's slot among them.
function laneSlots(routes) {
  const segKey = (a, b) => { const ka = vkey(a), kb = vkey(b); return ka < kb ? `${ka}|${kb}` : `${kb}|${ka}`; };
  const users = new Map();
  routes.forEach((r, i) => {
    for (let j = 0; j < r.points.length - 1; j++) {
      const k = segKey(r.points[j], r.points[j + 1]);
      if (!users.has(k)) users.set(k, new Set());
      users.get(k).add(i);
    }
  });
  return routes.map((r, i) => {
    const slots = [];
    for (let j = 0; j < r.points.length - 1; j++) {
      const u = [...users.get(segKey(r.points[j], r.points[j + 1]))].sort((a, b) => a - b);
      slots.push(u.indexOf(i) - (u.length - 1) / 2); // 0 when the road isn't shared
    }
    return slots;
  });
}

// Shift each segment sideways by its slot, in screen pixels at the current zoom. The normal is
// direction-independent, so two buses driving the same road in opposite directions still get separate lanes.
function offsetLine(map, zoom, points, slots) {
  if (points.length < 2 || slots.every((s) => s === 0)) return points;
  const px = points.map((p) => map.project(p, zoom));
  const shifts = slots.map((slot, j) => {
    const a = px[j], b = px[j + 1];
    let dx = b.x - a.x, dy = b.y - a.y;
    const len = Math.hypot(dx, dy);
    if (!slot || len === 0) return null;
    dx /= len; dy /= len;
    if (dx < 0 || (dx === 0 && dy < 0)) { dx = -dx; dy = -dy; }
    return [-dy * slot * LANE_GAP_PX, dx * slot * LANE_GAP_PX];
  });
  return px.map((p, j) => {
    // a vertex moves by the average shift of the segments touching it (an unshifted segment counts as zero)
    const around = j === 0 ? [shifts[0]] : j === shifts.length ? [shifts[j - 1]] : [shifts[j - 1], shifts[j]];
    if (!around.some(Boolean)) return points[j];
    const sx = around.reduce((t, s) => t + (s ? s[0] : 0), 0) / around.length;
    const sy = around.reduce((t, s) => t + (s ? s[1] : 0), 0) / around.length;
    const ll = map.unproject(L.point(p.x + sx, p.y + sy), zoom);
    return [ll.lat, ll.lng];
  });
}

function RouteLines({ routes, lanes }) {
  const map = useMap();
  const [zoom, setZoom] = useState(map.getZoom());
  useMapEvents({ zoomend: () => setZoom(map.getZoom()) });
  const slots = useMemo(() => (lanes ? laneSlots(routes) : null), [routes, lanes]);
  const lines = useMemo(
    () => routes.map((r, i) => (slots && !r.bold ? offsetLine(map, zoom, r.points, slots[i]) : r.points)),
    [routes, slots, zoom, map],
  );
  // faded routes underneath, the highlighted one on top
  const order = routes.map((r, i) => i).sort((a, b) => (routes[a].bold ? 1 : 0) - (routes[b].bold ? 1 : 0));
  return order.map((i) => {
    const r = routes[i];
    return (
      <Polyline key={`${i}-${r.bold ? "b" : r.faded ? "f" : "n"}`} positions={lines[i]}
        pathOptions={{ color: r.color, weight: r.bold ? 7 : r.weight || (lanes ? 4 : 5),
                       opacity: r.faded ? 0.18 : r.opacity ?? 0.85, dashArray: r.dash, lineJoin: "round" }}
        eventHandlers={r.onClick ? { click: r.onClick } : undefined}>
        {r.label && <Tooltip sticky>{r.label}</Tooltip>}
      </Polyline>
    );
  });
}

/**
 * stops:  [{id,name,lat,lng, label?, highlight?, faded?}]
 * routes: [{color, points:[[lat,lng],...], label, bold?, faded?, onClick?}]
 * lanes:  draw routes that share a road side by side so every colour stays visible
 * buses:  [{id, lat, lng, label, color}]
 */
export default function RouteMap({ stops = [], routes = [], buses = [], campus, height = 380, fit, lanes = false }) {
  // `fit`: fixed points to frame, so live updates don't keep re-zooming the map
  const fitPoints = fit || [
    ...stops.map((s) => [s.lat, s.lng]),
    ...routes.flatMap((r) => r.points),
    ...(campus ? [[campus.lat, campus.lng]] : []),
  ];
  const center = fitPoints[0] || [17.42, 78.55];

  return (
    <div className="map-wrap" style={{ height }}>
      <MapContainer center={center} zoom={12} style={{ height: "100%", width: "100%" }} scrollWheelZoom={false}>
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <FitBounds points={fitPoints} />
        <RouteLines routes={routes} lanes={lanes} />
        {stops.map((s) => (
          <CircleMarker
            key={s.id}
            center={[s.lat, s.lng]}
            radius={s.highlight ? 10 : 7}
            pathOptions={{ color: s.color || "#374151", fillColor: s.highlight ? "#facc15" : "#fff",
                           fillOpacity: s.faded ? 0.3 : 1, opacity: s.faded ? 0.3 : 1, weight: 3 }}
          >
            <Tooltip direction="top" offset={[0, -6]} permanent={Boolean(s.highlight)}>
              {s.name}{s.label ? ` · ${s.label}` : ""}
            </Tooltip>
          </CircleMarker>
        ))}
        {campus && <Marker position={[campus.lat, campus.lng]} icon={campusIcon} />}
        {buses.map((b) => (
          <Marker key={b.id} position={[b.lat, b.lng]} icon={busIcon(b.label, b.color, b.faded)} zIndexOffset={1000} />
        ))}
      </MapContainer>
    </div>
  );
}

// Real road path when available (from OSRM), otherwise straight lines between stops.
export function routeToLine(route, campus) {
  if (route.geometry?.length > 1) return route.geometry;
  return [...route.stops.map((s) => [s.lat, s.lng]), [campus.lat, campus.lng]];
}

const R = 6371000;
function metres(a, b) {
  const toRad = (d) => (d * Math.PI) / 180;
  const dLat = toRad(b[0] - a[0]), dLng = toRad(b[1] - a[1]);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(a[0])) * Math.cos(toRad(b[0])) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

// Evenly spaced points along a polyline (every `stepM` metres) - used to simulate a bus driving the road.
export function samplePath(points, stepM = 250) {
  if (points.length < 2) return points;
  const out = [points[0]];
  let carry = 0;
  for (let i = 0; i < points.length - 1; i++) {
    const a = points[i], b = points[i + 1];
    const len = metres(a, b);
    let d = stepM - carry;
    while (d < len) {
      const t = d / len;
      out.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
      d += stepM;
    }
    carry = len - (d - stepM);
  }
  out.push(points[points.length - 1]);
  return out;
}

// Split a polyline at a distance along it: [travelled, remaining]
export function splitAt(points, distM) {
  if (distM == null || points.length < 2) return [[], points];
  let acc = 0;
  for (let i = 0; i < points.length - 1; i++) {
    const a = points[i], b = points[i + 1];
    const len = metres(a, b);
    if (acc + len >= distM) {
      const t = len === 0 ? 0 : (distM - acc) / len;
      const mid = [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
      return [[...points.slice(0, i + 1), mid], [mid, ...points.slice(i + 1)]];
    }
    acc += len;
  }
  return [points, [points[points.length - 1]]];
}

export function fmtMinutes(min) {
  if (min == null) return "";
  const m = Math.round(min);
  return m < 60 ? `~${m} min` : `~${Math.floor(m / 60)} h ${m % 60} min`;
}
