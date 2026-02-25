/* ==========================================================================
   EV Drive Analysis Dashboard — Script
   ========================================================================== */

// ---------- Chart.js global dark theme ----------
Chart.defaults.color = '#94a3b8';
Chart.defaults.borderColor = 'rgba(255,255,255,0.06)';
Chart.defaults.plugins.legend.labels.usePointStyle = true;
Chart.defaults.plugins.legend.labels.pointStyle = 'circle';
Chart.defaults.plugins.legend.labels.padding = 16;
Chart.defaults.plugins.legend.labels.font = { family: 'Inter', size: 11 };
Chart.defaults.plugins.tooltip.backgroundColor = 'rgba(15, 23, 42, 0.92)';
Chart.defaults.plugins.tooltip.titleColor = '#f1f5f9';
Chart.defaults.plugins.tooltip.bodyColor = '#cbd5e1';
Chart.defaults.plugins.tooltip.borderColor = 'rgba(255,255,255,0.08)';
Chart.defaults.plugins.tooltip.borderWidth = 1;
Chart.defaults.plugins.tooltip.cornerRadius = 8;
Chart.defaults.plugins.tooltip.padding = 10;
Chart.defaults.plugins.tooltip.titleFont = { family: 'Inter', weight: '600', size: 12 };
Chart.defaults.plugins.tooltip.bodyFont = { family: 'Inter', size: 11 };
Chart.defaults.elements.point.radius = 4;
Chart.defaults.elements.point.hoverRadius = 6;
Chart.defaults.elements.bar.borderRadius = 4;
Chart.defaults.scales.linear = Chart.defaults.scales.linear || {};

// Palette for charts
const palette = {
  blue: '#38bdf8',
  blueFill: 'rgba(56,189,248,0.15)',
  cyan: '#22d3ee',
  green: '#34d399',
  greenFill: 'rgba(52,211,153,0.15)',
  violet: '#a78bfa',
  violetFill: 'rgba(167,139,250,0.15)',
  rose: '#fb7185',
  roseFill: 'rgba(251,113,133,0.15)',
  amber: '#fbbf24',
  orange: '#fb923c',
  grid: 'rgba(255,255,255,0.04)',
  gridBorder: 'rgba(255,255,255,0.08)',
};

// Dark map tile
const DARK_TILE_URL = 'https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png';
const DARK_TILE_ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright">OSM</a> &copy; <a href="https://carto.com/">CARTO</a>';

// Vehicle color palette for multi-vehicle charts
const vehicleColors = [
  { main: '#38bdf8', fill: 'rgba(56,189,248,0.25)', border: 'rgba(56,189,248,0.5)' },
  { main: '#34d399', fill: 'rgba(52,211,153,0.25)', border: 'rgba(52,211,153,0.5)' },
  { main: '#fb7185', fill: 'rgba(251,113,133,0.25)', border: 'rgba(251,113,133,0.5)' },
  { main: '#fbbf24', fill: 'rgba(251,191,36,0.25)', border: 'rgba(251,191,36,0.5)' },
  { main: '#a78bfa', fill: 'rgba(167,139,250,0.25)', border: 'rgba(167,139,250,0.5)' },
  { main: '#fb923c', fill: 'rgba(251,146,60,0.25)', border: 'rgba(251,146,60,0.5)' },
  { main: '#22d3ee', fill: 'rgba(34,211,238,0.25)', border: 'rgba(34,211,238,0.5)' },
  { main: '#f472b6', fill: 'rgba(244,114,182,0.25)', border: 'rgba(244,114,182,0.5)' },
];

function getVehicleColor(index) {
  return vehicleColors[index % vehicleColors.length];
}

const state = {
  drives: [],
  charging: [],
  roundTrips: [],
  vehicles: [],
  sort: {
    drives: { key: 'start_time', direction: 'desc' },
    charging: { key: 'start_time', direction: 'desc' },
    roundTrips: { key: 'start_time', direction: 'desc' },
  },
  chartFilters: {
    minDistanceKm: 2,
    percentile: 95,
    excludeOutliers: true,
  },
  selectedChargingSessions: [],
  selectedRoundTrip: null,
  charts: {},
  map: null,
  rtMap: null,
  driveLayer: null,
  driveSelectionLayer: null,
  rtLayer: null,
};

const el = {
  filterForm: document.getElementById('filter-form'),
  resetButton: document.getElementById('reset-button'),
  startDate: document.getElementById('start-date'),
  endDate: document.getElementById('end-date'),
  stats: document.getElementById('stats-container'),
  driveBody: document.getElementById('drive-table-body'),
  driveCount: document.getElementById('drive-count'),
  chargingBody: document.getElementById('charging-table-body'),
  chargingSummary: document.getElementById('charging-summary'),
  rtBody: document.getElementById('rt-table-body'),
  rtDetails: document.getElementById('rt-details'),
  plannerForm: document.getElementById('planner-form'),
  plannerDate: document.getElementById('planner-date'),
  plannerDestination: document.getElementById('planner-destination'),
  plannerStartSoc: document.getElementById('planner-start-soc'),
  plannerReserveSoc: document.getElementById('planner-reserve-soc'),
  plannerResult: document.getElementById('planner-result'),
  chartFilterForm: document.getElementById('chart-filter-form'),
  chartMinDistance: document.getElementById('chart-min-distance'),
  chartPercentile: document.getElementById('chart-percentile'),
  chartOutliersToggle: document.getElementById('chart-outliers-toggle'),
  chartFilterReset: document.getElementById('chart-filter-reset'),
  statusDot: document.querySelector('.status-dot'),
  statusText: document.getElementById('status-text'),
};

// ---------- Utility functions ----------

function fmtNumber(value, digits = 1) {
  return Number.isFinite(Number(value)) ? Number(value).toFixed(digits) : '–';
}

function fmtDate(value) {
  if (!value) return '–';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('de-DE');
}

function toNumber(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function quantile(values, percentile) {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const index = (percentile / 100) * (sorted.length - 1);
  const lower = Math.floor(index);
  const upper = Math.ceil(index);
  if (lower === upper) return sorted[lower];
  const weight = index - lower;
  return sorted[lower] * (1 - weight) + sorted[upper] * weight;
}

function compareValues(a, b, direction = 'asc') {
  const sign = direction === 'asc' ? 1 : -1;
  if (a == null && b == null) return 0;
  if (a == null) return 1;
  if (b == null) return -1;

  const aNum = Number(a);
  const bNum = Number(b);
  const bothNumeric = Number.isFinite(aNum) && Number.isFinite(bNum);
  if (bothNumeric) {
    return (aNum - bNum) * sign;
  }

  const aDate = Date.parse(a);
  const bDate = Date.parse(b);
  if (!Number.isNaN(aDate) && !Number.isNaN(bDate)) {
    return (aDate - bDate) * sign;
  }

  return String(a).localeCompare(String(b), 'de', { sensitivity: 'base' }) * sign;
}

function getSortedRows(tableName, rows) {
  const sortCfg = state.sort[tableName];
  const indexed = rows.map((row, originalIndex) => ({ row, originalIndex }));
  if (!sortCfg?.key) return indexed;
  return indexed.sort((a, b) => compareValues(a.row[sortCfg.key], b.row[sortCfg.key], sortCfg.direction));
}

function updateSortIndicators() {
  document.querySelectorAll('.table-sort').forEach((button) => {
    const indicator = button.querySelector('.sort-indicator');
    if (!indicator) return;
    const table = button.dataset.table;
    const key = button.dataset.key;
    const sortCfg = state.sort[table];
    if (sortCfg?.key === key) {
      indicator.textContent = sortCfg.direction === 'asc' ? '▲' : '▼';
    } else {
      indicator.textContent = '';
    }
  });
}

function getQuery() {
  const params = new URLSearchParams();
  if (el.startDate.value && el.endDate.value) {
    params.set('start_date', el.startDate.value);
    params.set('end_date', el.endDate.value);
  }
  const vehicleSel = document.getElementById('vehicle-select');
  if (vehicleSel && vehicleSel.value) {
    params.set('vehicle_id', vehicleSel.value);
  }
  return params.toString();
}

async function fetchJson(path, query = '') {
  const sep = query ? `?${query}` : '';
  const res = await fetch(`${path}${sep}`);
  if (!res.ok) {
    throw new Error(`Fehler beim Laden von ${path}: ${res.status}`);
  }
  return res.json();
}

function setStatus(type, text) {
  if (el.statusDot) {
    el.statusDot.className = 'status-dot' + (type === 'ok' ? ' connected' : type === 'error' ? ' error' : '');
  }
  if (el.statusText) el.statusText.textContent = text;
}

// ---------- Metric icons (inline SVG) ----------
const metricIcons = {
  drives: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--accent-blue)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 17h2c.6 0 1-.4 1-1v-3c0-.9-.7-1.7-1.5-1.9C18.7 10.6 16 10 16 10s-1.3-1.4-2.2-2.3c-.5-.4-1.1-.7-1.8-.7H5c-.6 0-1.1.4-1.4.9l-1.5 2.8A3.3 3.3 0 0 0 2 12v4c0 .6.4 1 1 1h2"/><circle cx="7" cy="17" r="2"/><path d="M9 17h6"/><circle cx="17" cy="17" r="2"/></svg>',
  distance: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--accent-green)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6L6 18"/><path d="M8 6h10v10"/></svg>',
  duration: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--accent-violet)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>',
  consumption: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--accent-amber)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg>',
  avgDistance: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--accent-rose)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>',
};

// ---------- Rendering ----------

function renderStats(stats) {
  const metrics = [
    { label: 'Fahrten', value: stats.total_drives, digits: 0, icon: metricIcons.drives },
    { label: 'Gesamtdistanz (km)', value: stats.total_distance, digits: 1, icon: metricIcons.distance },
    { label: 'Gesamtdauer (h)', value: stats.total_duration_hours, digits: 1, icon: metricIcons.duration },
    { label: 'Ø Verbrauch (kWh/100km)', value: stats.avg_consumption, digits: 1, icon: metricIcons.consumption },
    { label: 'Ø Distanz/Fahrt (km)', value: stats.avg_distance, digits: 1, icon: metricIcons.avgDistance },
  ];

  el.stats.innerHTML = metrics
    .map(({ label, value, digits, icon }) => `
      <div class="col-12 col-sm-6 col-xl stats-metric">
        <div class="card shadow-sm metric-card h-100">
          <div class="card-body d-flex align-items-start gap-3">
            <div class="metric-icon mt-1" style="opacity:0.7;flex-shrink:0">${icon}</div>
            <div>
              <div class="metric-value">${fmtNumber(value, digits)}</div>
              <div class="metric-label">${label}</div>
            </div>
          </div>
        </div>
      </div>
    `)
    .join('');

  // Per-vehicle stats breakdown
  const perVehicle = stats.per_vehicle || [];
  const container = document.getElementById('vehicle-stats-container');
  if (!container) return;
  if (perVehicle.length <= 1) {
    container.innerHTML = '';
    return;
  }

  container.innerHTML = `
    <div class="card shadow-sm">
      <div class="card-header d-flex align-items-center gap-2" style="cursor:pointer" data-bs-toggle="collapse" data-bs-target="#vehicle-stats-collapse">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="var(--accent-violet)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 17h2c.6 0 1-.4 1-1v-3c0-.9-.7-1.7-1.5-1.9C18.7 10.6 16 10 16 10s-1.3-1.4-2.2-2.3c-.5-.4-1.1-.7-1.8-.7H5c-.6 0-1.1.4-1.4.9l-1.5 2.8A3.3 3.3 0 0 0 2 12v4c0 .6.4 1 1 1h2"/><circle cx="7" cy="17" r="2"/><path d="M9 17h6"/><circle cx="17" cy="17" r="2"/></svg>
        Statistiken pro Fahrzeug
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" class="ms-auto"><polyline points="6 9 12 15 18 9"/></svg>
      </div>
      <div class="collapse show" id="vehicle-stats-collapse">
        <div class="card-body p-0">
          <div class="table-responsive">
            <table class="table table-sm table-hover mb-0">
              <thead class="table-light">
                <tr>
                  <th>Fahrzeug</th>
                  <th class="text-end">Fahrten</th>
                  <th class="text-end">Distanz (km)</th>
                  <th class="text-end">Dauer (h)</th>
                  <th class="text-end">Ø Verbrauch</th>
                  <th class="text-end">Ø Distanz</th>
                </tr>
              </thead>
              <tbody>
                ${perVehicle.map((v, idx) => {
                  const color = getVehicleColor(idx);
                  return `
                    <tr>
                      <td><span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${color.main};margin-right:6px"></span>${v.vehicle_name || 'Unbekannt'}</td>
                      <td class="text-end">${fmtNumber(v.total_drives, 0)}</td>
                      <td class="text-end">${fmtNumber(v.total_distance, 1)}</td>
                      <td class="text-end">${fmtNumber(v.total_duration_hours, 1)}</td>
                      <td class="text-end">${fmtNumber(v.avg_consumption, 1)}</td>
                      <td class="text-end">${fmtNumber(v.avg_distance, 1)}</td>
                    </tr>
                  `;
                }).join('')}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  `;
}

function initMaps() {
  if (!state.map) {
    state.map = L.map('map', { zoomControl: true }).setView([51.2, 10.4], 6);
    L.tileLayer(DARK_TILE_URL, { attribution: DARK_TILE_ATTR, maxZoom: 19 }).addTo(state.map);
    state.driveLayer = L.markerClusterGroup();
    state.map.addLayer(state.driveLayer);
    state.driveSelectionLayer = L.layerGroup().addTo(state.map);
  }

  if (!state.rtMap) {
    state.rtMap = L.map('rt-map', { zoomControl: true }).setView([51.2, 10.4], 6);
    L.tileLayer(DARK_TILE_URL, { attribution: DARK_TILE_ATTR, maxZoom: 19 }).addTo(state.rtMap);
    state.rtLayer = L.layerGroup().addTo(state.rtMap);
  }
}

function renderDrivesTable() {
  const sortedDrives = getSortedRows('drives', state.drives);
  el.driveBody.innerHTML = sortedDrives
    .map(({ row: drive, originalIndex }) => `
      <tr data-idx="${originalIndex}">
        <td>${drive.vehicle_name || '–'}</td>
        <td>${fmtDate(drive.start_time)}</td>
        <td>${drive.start_address || '–'}</td>
        <td>${drive.end_address || '–'}</td>
        <td>${fmtNumber(drive.distance, 1)}</td>
        <td>${fmtNumber(drive.duration, 0)}</td>
        <td>${fmtNumber(drive.energy_consumption, 1)}</td>
      </tr>
    `)
    .join('');
  el.driveCount.textContent = `${sortedDrives.length} Einträge`;
}

function renderChargingTable() {
  const sortedCharging = getSortedRows('charging', state.charging);
  el.chargingBody.innerHTML = sortedCharging
    .map(({ row: session, originalIndex }) => `
      <tr data-idx="${originalIndex}">
        <td>${session.vehicle_name || '–'}</td>
        <td>${fmtDate(session.start_time)}</td>
        <td>${session.location_name || '–'}</td>
        <td>${fmtNumber(session.duration, 2)}</td>
        <td>${fmtNumber(session.energy_charged, 2)}</td>
        <td>${fmtNumber(session.avg_charge_power, 2)}</td>
      </tr>
    `)
    .join('');
}

function renderRoundTripTable() {
  const sortedRoundTrips = getSortedRows('roundTrips', state.roundTrips);
  el.rtBody.innerHTML = sortedRoundTrips
    .map(({ row: trip, originalIndex }) => `
      <tr data-idx="${originalIndex}">
        <td>${trip.vehicle_name || '–'}</td>
        <td>${fmtDate(trip.start_time)}</td>
        <td>${trip.drive_count ?? '–'}</td>
        <td>${trip.charging_session_count ?? '–'}</td>
        <td>${fmtNumber(trip.total_distance, 1)}</td>
      </tr>
    `)
    .join('');
}

function renderDriveMap() {
  state.driveLayer.clearLayers();
  state.driveSelectionLayer?.clearLayers();
  const markers = [];
  state.drives.forEach((drive) => {
    if (drive.start_latitude && drive.start_longitude) {
      const marker = L.circleMarker([drive.start_latitude, drive.start_longitude], {
        radius: 5,
        color: palette.blue,
        weight: 1.5,
        fillColor: palette.blue,
        fillOpacity: 0.6,
      }).bindPopup(`
        <strong>${fmtDate(drive.start_time)}</strong><br>
        ${drive.start_address || 'Start'} → ${drive.end_address || '?'}<br>
        <span style="opacity:0.7">${fmtNumber(drive.distance,1)} km · ${fmtNumber(drive.energy_consumption,1)} kWh/100km</span>
      `);
      markers.push(marker);
      state.driveLayer.addLayer(marker);
    }
  });
  if (markers.length) {
    const group = L.featureGroup(markers);
    state.map.fitBounds(group.getBounds().pad(0.2));
  }
}

function onSelectDrive(index) {
  const drive = state.drives[index];
  if (!drive) return;

  [...el.driveBody.querySelectorAll('tr')].forEach((tr) => tr.classList.remove('selected-row'));
  el.driveBody.querySelector(`tr[data-idx="${index}"]`)?.classList.add('selected-row');

  state.driveSelectionLayer?.clearLayers();
  const points = [];

  if (drive.start_latitude && drive.start_longitude) {
    const startPoint = [drive.start_latitude, drive.start_longitude];
    points.push(startPoint);
    L.circleMarker(startPoint, {
      radius: 10,
      color: palette.green,
      weight: 2,
      fillColor: palette.green,
      fillOpacity: 0.8,
    }).bindTooltip('Start', { permanent: false }).addTo(state.driveSelectionLayer);
  }

  if (drive.end_latitude && drive.end_longitude) {
    const endPoint = [drive.end_latitude, drive.end_longitude];
    points.push(endPoint);
    L.circleMarker(endPoint, {
      radius: 10,
      color: palette.rose,
      weight: 2,
      fillColor: palette.rose,
      fillOpacity: 0.8,
    }).bindTooltip('Ziel', { permanent: false }).addTo(state.driveSelectionLayer);
  }

  if (points.length > 1) {
    L.polyline(points, { color: palette.blue, weight: 3, dashArray: '8 6', opacity: 0.8 }).addTo(state.driveSelectionLayer);
    state.map.fitBounds(L.latLngBounds(points).pad(0.3));
  } else if (points.length === 1) {
    state.map.setView(points[0], 13);
  }
}

function renderRoundTripMap(trip) {
  state.rtLayer.clearLayers();
  if (!trip || !trip.drives?.length) return;

  // Ensure the map knows its real size (it may be in a freshly-shown tab)
  state.rtMap.invalidateSize();

  const linePoints = [];
  trip.drives.forEach((drive, i) => {
    if (drive.start_latitude && drive.start_longitude) {
      linePoints.push([drive.start_latitude, drive.start_longitude]);
      // Mark waypoints
      L.circleMarker([drive.start_latitude, drive.start_longitude], {
        radius: 6,
        color: i === 0 ? palette.green : palette.cyan,
        weight: 2,
        fillColor: i === 0 ? palette.green : palette.cyan,
        fillOpacity: 0.7,
      }).bindTooltip(i === 0 ? 'Start' : `Waypoint ${i}`).addTo(state.rtLayer);
    }
    if (drive.end_latitude && drive.end_longitude) {
      linePoints.push([drive.end_latitude, drive.end_longitude]);
    }
  });

  // Mark last point
  const lastDrive = trip.drives[trip.drives.length - 1];
  if (lastDrive?.end_latitude && lastDrive?.end_longitude) {
    L.circleMarker([lastDrive.end_latitude, lastDrive.end_longitude], {
      radius: 6,
      color: palette.rose,
      weight: 2,
      fillColor: palette.rose,
      fillOpacity: 0.7,
    }).bindTooltip('Ende').addTo(state.rtLayer);
  }

  if (linePoints.length > 1) {
    const line = L.polyline(linePoints, {
      color: palette.violet,
      weight: 3,
      opacity: 0.8,
    }).addTo(state.rtLayer);
    state.rtMap.fitBounds(line.getBounds().pad(0.2));
  }
}

function destroyChart(name) {
  if (state.charts[name]) {
    state.charts[name].destroy();
    state.charts[name] = null;
  }
}

// Common axis style for dark theme
function darkScaleOptions(xTitle, yTitle) {
  return {
    scales: {
      x: {
        title: { display: !!xTitle, text: xTitle || '', color: '#94a3b8', font: { family: 'Inter', size: 11 } },
        grid: { color: palette.grid, borderColor: palette.gridBorder },
        ticks: { color: '#64748b', font: { family: 'Inter', size: 10 } },
      },
      y: {
        title: { display: !!yTitle, text: yTitle || '', color: '#94a3b8', font: { family: 'Inter', size: 11 } },
        grid: { color: palette.grid, borderColor: palette.gridBorder },
        ticks: { color: '#64748b', font: { family: 'Inter', size: 10 } },
      },
    },
  };
}

// ---------- Trend-line helpers ----------

/** Simple linear regression on {x, y} points. Returns { slope, intercept }. */
function linearRegression(points) {
  const n = points.length;
  if (n < 2) return null;
  let sx = 0, sy = 0, sxx = 0, sxy = 0;
  for (const p of points) { sx += p.x; sy += p.y; sxx += p.x * p.x; sxy += p.x * p.y; }
  const denom = n * sxx - sx * sx;
  if (Math.abs(denom) < 1e-12) return null;
  const slope = (n * sxy - sx * sy) / denom;
  const intercept = (sy - slope * sx) / n;
  return { slope, intercept };
}

/** Build a trend-line dataset for a scatter chart.
 *  points: [{x,y}], color: string, label: string */
function scatterTrendDataset(points, color, label = 'Trend') {
  const reg = linearRegression(points);
  if (!reg) return null;
  const xs = points.map((p) => p.x).sort((a, b) => a - b);
  const xMin = xs[0], xMax = xs[xs.length - 1];
  return {
    label,
    type: 'line',
    data: [{ x: xMin, y: reg.slope * xMin + reg.intercept }, { x: xMax, y: reg.slope * xMax + reg.intercept }],
    borderColor: color,
    borderWidth: 2,
    borderDash: [8, 4],
    pointRadius: 0,
    pointHoverRadius: 0,
    fill: false,
    order: 0,  // draw on top
  };
}

/** Build a moving-average trend-line dataset for a bar chart.
 *  values: number[], window: int, color: string */
function movingAvgDataset(values, windowSize, color, label = 'Trend') {
  const avg = [];
  for (let i = 0; i < values.length; i++) {
    const start = Math.max(0, i - windowSize + 1);
    const slice = values.slice(start, i + 1);
    avg.push(slice.reduce((a, b) => a + b, 0) / slice.length);
  }
  return {
    label,
    type: 'line',
    data: avg,
    borderColor: color,
    borderWidth: 2,
    borderDash: [8, 4],
    pointRadius: 0,
    pointHoverRadius: 0,
    fill: false,
    order: 0,
  };
}

function renderCharts() {
  const minDistanceKm = Math.max(0, toNumber(el.chartMinDistance?.value) ?? state.chartFilters.minDistanceKm);
  const percentile = Math.min(100, Math.max(80, toNumber(el.chartPercentile?.value) ?? state.chartFilters.percentile));
  const excludeOutliers = Boolean(el.chartOutliersToggle?.checked);

  state.chartFilters = { minDistanceKm, percentile, excludeOutliers };

  const chartDrives = state.drives
    .filter((d) => {
      const distance = toNumber(d.distance);
      const consumption = toNumber(d.energy_consumption);
      return distance != null && consumption != null && distance >= minDistanceKm;
    })
    .map((d) => ({
      ...d,
      distance: toNumber(d.distance),
      energy_consumption: toNumber(d.energy_consumption),
      avg_speed: toNumber(d.avg_speed),
      avg_temp_celsius: toNumber(d.avg_temp_celsius ?? d.start_temp_celsius),
    }));

  let filteredDrives = chartDrives;
  if (excludeOutliers && chartDrives.length > 4) {
    const speedValues = chartDrives.map((d) => d.avg_speed).filter((v) => v != null);
    const tempValues = chartDrives.map((d) => d.avg_temp_celsius).filter((v) => v != null);
    const consumptionValues = chartDrives.map((d) => d.energy_consumption).filter((v) => v != null);
    const distanceValues = chartDrives.map((d) => d.distance).filter((v) => v != null);

    const limits = {
      speed: quantile(speedValues, percentile),
      temp: quantile(tempValues, percentile),
      consumption: quantile(consumptionValues, percentile),
      distance: quantile(distanceValues, percentile),
    };

    filteredDrives = chartDrives.filter((d) => (
      (limits.speed == null || d.avg_speed == null || d.avg_speed <= limits.speed)
      && (limits.temp == null || d.avg_temp_celsius == null || d.avg_temp_celsius <= limits.temp)
      && (limits.consumption == null || d.energy_consumption <= limits.consumption)
      && (limits.distance == null || d.distance <= limits.distance)
    ));
  }

  // --- Group drives by vehicle ---
  const vehicleGroups = {};
  filteredDrives.forEach((d) => {
    const vName = d.vehicle_name || 'Unbekannt';
    if (!vehicleGroups[vName]) vehicleGroups[vName] = [];
    vehicleGroups[vName].push(d);
  });
  const vehicleNames = Object.keys(vehicleGroups).sort();
  const multiVehicle = vehicleNames.length > 1;

  // Collect all month labels + per-vehicle counts and distance sums
  const allMonths = new Set();
  const byMonthPerVehicle = {};      // {vName: {month: count}}
  const distMonthPerVehicle = {};    // {vName: {month: totalKm}}
  vehicleNames.forEach((vName) => {
    byMonthPerVehicle[vName] = {};
    distMonthPerVehicle[vName] = {};
    vehicleGroups[vName].forEach((d) => {
      const key = (d.start_time || '').slice(0, 7);
      if (!key) return;
      allMonths.add(key);
      byMonthPerVehicle[vName][key] = (byMonthPerVehicle[vName][key] || 0) + 1;
      distMonthPerVehicle[vName][key] = (distMonthPerVehicle[vName][key] || 0) + (d.distance || 0);
    });
  });
  const monthLabels = [...allMonths].sort();

  // -- Drives per month (stacked bar per vehicle + trend) --
  destroyChart('drives');
  const drivesCtx = document.getElementById('drives-chart').getContext('2d');

  const barDatasets = vehicleNames.map((vName, idx) => {
    const color = getVehicleColor(idx);
    return {
      label: vName,
      data: monthLabels.map((m) => byMonthPerVehicle[vName][m] || 0),
      backgroundColor: color.main,
      borderColor: color.border,
      borderWidth: 1,
      borderRadius: 6,
      borderSkipped: false,
    };
  });

  // Add a trend line (moving average of total drives per month)
  const totalDrivesPerMonth = monthLabels.map((m) =>
    vehicleNames.reduce((sum, vn) => sum + (byMonthPerVehicle[vn][m] || 0), 0)
  );
  if (monthLabels.length >= 3) {
    barDatasets.push(movingAvgDataset(totalDrivesPerMonth, 3, palette.amber, 'Trend'));
  }

  state.charts.drives = new Chart(drivesCtx, {
    type: 'bar',
    data: { labels: monthLabels, datasets: barDatasets },
    options: {
      ...darkScaleOptions(null, null),
      plugins: { legend: { display: true } },
      scales: {
        ...darkScaleOptions(null, null).scales,
        x: { ...darkScaleOptions(null, null).scales?.x, stacked: true },
        y: { ...darkScaleOptions(null, null).scales?.y, stacked: true },
      },
      animation: { duration: 800, easing: 'easeOutQuart' },
    },
  });

  // -- Distance per month (stacked bar per vehicle + trend) --
  destroyChart('distance');
  const distCtx = document.getElementById('distance-chart').getContext('2d');

  const distBarDatasets = vehicleNames.map((vName, idx) => {
    const color = getVehicleColor(idx);
    return {
      label: vName,
      data: monthLabels.map((m) => Math.round((distMonthPerVehicle[vName][m] || 0) * 10) / 10),
      backgroundColor: color.fill,
      borderColor: color.main,
      borderWidth: 1,
      borderRadius: 6,
      borderSkipped: false,
    };
  });

  const totalDistPerMonth = monthLabels.map((m) =>
    vehicleNames.reduce((sum, vn) => sum + (distMonthPerVehicle[vn][m] || 0), 0)
  );
  if (monthLabels.length >= 3) {
    distBarDatasets.push(movingAvgDataset(totalDistPerMonth, 3, palette.amber, 'Trend'));
  }

  state.charts.distance = new Chart(distCtx, {
    type: 'bar',
    data: { labels: monthLabels, datasets: distBarDatasets },
    options: {
      ...darkScaleOptions(null, 'km'),
      plugins: { legend: { display: true } },
      scales: {
        ...darkScaleOptions(null, 'km').scales,
        x: { ...darkScaleOptions(null, 'km').scales?.x, stacked: true },
        y: { ...darkScaleOptions(null, 'km').scales?.y, stacked: true },
      },
      animation: { duration: 800, easing: 'easeOutQuart' },
    },
  });

  // -- Consumption vs Speed (per vehicle + trend lines) --
  destroyChart('consumption');
  const speedDatasets = vehicleNames.map((vName, idx) => {
    const color = getVehicleColor(idx);
    return {
      label: vName,
      data: vehicleGroups[vName]
        .filter((d) => d.avg_speed != null && d.energy_consumption != null)
        .map((d) => ({ x: d.avg_speed, y: d.energy_consumption })),
      backgroundColor: color.main,
      borderColor: color.border,
      borderWidth: 1,
      pointRadius: 4,
      pointHoverRadius: 7,
    };
  });

  // Add trend lines per vehicle
  vehicleNames.forEach((vName, idx) => {
    const pts = vehicleGroups[vName]
      .filter((d) => d.avg_speed != null && d.energy_consumption != null)
      .map((d) => ({ x: d.avg_speed, y: d.energy_consumption }));
    const color = getVehicleColor(idx);
    const trend = scatterTrendDataset(pts, color.main, `${vName} Trend`);
    if (trend) speedDatasets.push(trend);
  });

  state.charts.consumption = new Chart(document.getElementById('consumption-chart'), {
    type: 'scatter',
    data: { datasets: speedDatasets },
    options: {
      ...darkScaleOptions('Ø km/h', 'kWh/100km'),
      plugins: { legend: { display: true } },
      animation: { duration: 700, easing: 'easeOutQuart' },
    },
  });

  // -- Consumption vs Temp (per vehicle + trend lines) --
  destroyChart('consumptionTemp');
  const tempDatasets = vehicleNames.map((vName, idx) => {
    const color = getVehicleColor(idx);
    return {
      label: vName,
      data: vehicleGroups[vName]
        .filter((d) => d.avg_temp_celsius != null && d.energy_consumption != null)
        .map((d) => ({ x: d.avg_temp_celsius, y: d.energy_consumption })),
      backgroundColor: color.main,
      borderColor: color.border,
      borderWidth: 1,
      pointRadius: 4,
      pointHoverRadius: 7,
    };
  });

  vehicleNames.forEach((vName, idx) => {
    const pts = vehicleGroups[vName]
      .filter((d) => d.avg_temp_celsius != null && d.energy_consumption != null)
      .map((d) => ({ x: d.avg_temp_celsius, y: d.energy_consumption }));
    const color = getVehicleColor(idx);
    const trend = scatterTrendDataset(pts, color.main, `${vName} Trend`);
    if (trend) tempDatasets.push(trend);
  });

  state.charts.consumptionTemp = new Chart(document.getElementById('consumption-temp-chart'), {
    type: 'scatter',
    data: { datasets: tempDatasets },
    options: {
      ...darkScaleOptions('°C', 'kWh/100km'),
      plugins: { legend: { display: true } },
      animation: { duration: 700, easing: 'easeOutQuart' },
    },
  });
}

// Color palette for comparing multiple charging sessions
const chargingCompareColors = [
  { main: '#38bdf8', fill: 'rgba(56,189,248,0.15)', scatter: 'rgba(56,189,248,0.7)' },
  { main: '#34d399', fill: 'rgba(52,211,153,0.15)', scatter: 'rgba(52,211,153,0.7)' },
  { main: '#fb7185', fill: 'rgba(251,113,133,0.15)', scatter: 'rgba(251,113,133,0.7)' },
  { main: '#fbbf24', fill: 'rgba(251,191,36,0.15)', scatter: 'rgba(251,191,36,0.7)' },
  { main: '#a78bfa', fill: 'rgba(167,139,250,0.15)', scatter: 'rgba(167,139,250,0.7)' },
  { main: '#fb923c', fill: 'rgba(251,146,60,0.15)', scatter: 'rgba(251,146,60,0.7)' },
  { main: '#22d3ee', fill: 'rgba(34,211,238,0.15)', scatter: 'rgba(34,211,238,0.7)' },
  { main: '#f472b6', fill: 'rgba(244,114,182,0.15)', scatter: 'rgba(244,114,182,0.7)' },
];

function chargingSessionLabel(session, idx) {
  const loc = session.location_name || '';
  const date = fmtDate(session.start_time);
  const short = loc.length > 25 ? loc.slice(0, 22) + '…' : loc;
  return short ? `${short} (${date})` : date;
}

/**
 * Render charts for one or more selected charging sessions.
 * @param {Array<{session, points}>} entries — array of { session, points } objects
 */
function renderChargingDetail(entries = []) {
  // --- Summary panel ---
  if (!entries.length) {
    el.chargingSummary.innerHTML = '<span style="opacity:0.5">Ladevorgang(e) auswählen, um Zeitreihen zu sehen. Klicken zum Auswählen, erneut klicken zum Abwählen.</span>';
  } else {
    const clearBtn = '<button class="btn btn-sm btn-outline-secondary ms-auto" id="clear-charging-selection">Auswahl aufheben</button>';
    const header = `<div class="d-flex align-items-center mb-2"><strong>${entries.length} Ladevorgang${entries.length > 1 ? 'gänge' : ''} ausgewählt</strong>${clearBtn}</div>`;
    const cards = entries.map((e, i) => {
      const c = chargingCompareColors[i % chargingCompareColors.length];
      return `<div class="d-flex align-items-start gap-2 mb-1" style="border-left:3px solid ${c.main};padding-left:8px">
        <div style="min-width:0">
          <span style="font-size:0.72rem;color:${c.main};font-weight:600">${chargingSessionLabel(e.session, i)}</span><br>
          <span style="font-size:0.68rem;color:var(--text-muted)">${fmtNumber(e.session.energy_charged, 2)} kWh · Ø ${fmtNumber(e.session.avg_charge_power, 1)} kW${e.session.vehicle_name ? ' · ' + e.session.vehicle_name : ''}</span>
        </div>
      </div>`;
    }).join('');
    el.chargingSummary.innerHTML = header + cards;
    document.getElementById('clear-charging-selection')?.addEventListener('click', clearChargingSelection);
  }

  destroyChart('socTime');
  destroyChart('powerSoc');
  destroyChart('batteryTemp');

  if (!entries.length) return;

  const multi = entries.length > 1;

  // --- SOC vs. Time chart (always elapsed minutes from session start) ---
  const socDatasets = entries.map((e, i) => {
    const c = chargingCompareColors[i % chargingCompareColors.length];
    const label = multi ? chargingSessionLabel(e.session, i) : 'SOC (%)';
    const t0 = e.points.length ? new Date(e.points[0].time).getTime() : 0;
    return {
      label,
      data: e.points.map(p => ({ x: (new Date(p.time).getTime() - t0) / 60000, y: p.soc })),
      borderColor: c.main,
      backgroundColor: c.fill,
      fill: !multi,
      tension: 0.3,
      borderWidth: 2,
      pointRadius: 0,
      pointHitRadius: 8,
    };
  });

  const socOpts = darkScaleOptions('Minuten', 'SOC (%)');
  socOpts.scales.x.type = 'linear';
  socOpts.scales.x.min = 0;
  state.charts.socTime = new Chart(document.getElementById('soc-vs-time-chart'), {
    type: 'line',
    data: { datasets: socDatasets },
    options: {
      ...socOpts,
      plugins: { legend: { display: multi } },
      animation: { duration: 600 },
    },
  });

  // --- Power vs SOC chart (connected dots, no trend lines) ---
  const powerDatasets = entries.map((e, i) => {
    const c = chargingCompareColors[i % chargingCompareColors.length];
    const label = multi ? chargingSessionLabel(e.session, i) : 'Leistung (kW)';
    const pts = e.points
      .filter(p => Number.isFinite(Number(p.power)) && Number(p.power) > 0 && Number.isFinite(Number(p.soc)))
      .map(p => ({ x: Number(p.soc), y: Number(p.power) }));
    return {
      label,
      data: pts,
      borderColor: c.main,
      backgroundColor: c.scatter,
      borderWidth: 2,
      pointRadius: 3,
      pointHoverRadius: 6,
      showLine: true,
      tension: 0.2,
      fill: false,
    };
  });

  state.charts.powerSoc = new Chart(document.getElementById('power-vs-soc-chart'), {
    type: 'scatter',
    data: { datasets: powerDatasets },
    options: {
      ...darkScaleOptions('SOC (%)', 'kW'),
      plugins: { legend: { display: multi } },
      animation: { duration: 600 },
    },
  });

  // --- Battery temperature chart ---
  const tempCard = document.getElementById('battery-temp-card');
  const anyTemp = entries.some(e => e.points.some(p => Number.isFinite(Number(p.battery_temp))));
  if (tempCard) tempCard.style.display = anyTemp ? '' : 'none';

  if (anyTemp) {
    const tempDatasets = entries.map((e, i) => {
      const c = chargingCompareColors[i % chargingCompareColors.length];
      const label = multi ? chargingSessionLabel(e.session, i) : 'Bat. Temp. (°C)';
      const t0 = e.points.length ? new Date(e.points[0].time).getTime() : 0;
      return {
        label,
        data: e.points.map(p => ({ x: (new Date(p.time).getTime() - t0) / 60000, y: Number.isFinite(Number(p.battery_temp)) ? Number(p.battery_temp) : null })),
        borderColor: c.main,
        backgroundColor: c.fill,
        fill: !multi,
        tension: 0.3,
        borderWidth: 2,
        pointRadius: 0,
        pointHitRadius: 8,
        spanGaps: true,
      };
    });

    const tempOpts = darkScaleOptions('Minuten', '°C');
    tempOpts.scales.x.type = 'linear';
    tempOpts.scales.x.min = 0;
    const tempConfig = {
      type: 'line',
      data: { datasets: tempDatasets },
      options: {
        ...tempOpts,
        plugins: { legend: { display: multi } },
        animation: { duration: 600 },
      },
    };

    state.charts.batteryTemp = new Chart(document.getElementById('battery-temp-chart'), tempConfig);
  }
}

async function onSelectCharging(index) {
  const session = state.charging[index];
  if (!session) return;

  // Toggle selection — if already selected, deselect it
  const existingIdx = state.selectedChargingSessions.findIndex(s => s.index === index);
  if (existingIdx !== -1) {
    state.selectedChargingSessions.splice(existingIdx, 1);
    el.chargingBody.querySelector(`tr[data-idx="${index}"]`)?.classList.remove('selected-row');
    renderChargingDetail(state.selectedChargingSessions);
    return;
  }

  // Add selection highlight
  el.chargingBody.querySelector(`tr[data-idx="${index}"]`)?.classList.add('selected-row');

  // Show loading state
  el.chargingSummary.innerHTML = '<span style="opacity:0.5"><i class="spinner-border spinner-border-sm me-1"></i>Lade Daten…</span>';

  try {
    const qp = new URLSearchParams({ start: session.start_time, end: session.end_time });
    const vid = session.vehicle_id || document.getElementById('vehicle-select')?.value;
    if (vid) qp.set('vehicle_id', vid);
    const detail = await fetchJson('/api/charging_session_details', qp.toString());
    const points = Array.isArray(detail) ? detail : [];

    state.selectedChargingSessions.push({ index, session, points });
    renderChargingDetail(state.selectedChargingSessions);
  } catch (err) {
    console.error('Charging detail load failed:', err, 'Session:', session?.start_time);
    el.chargingBody.querySelector(`tr[data-idx="${index}"]`)?.classList.remove('selected-row');
    // Still render what we have
    renderChargingDetail(state.selectedChargingSessions);
  }
}

function clearChargingSelection() {
  state.selectedChargingSessions = [];
  [...el.chargingBody.querySelectorAll('tr')].forEach(tr => tr.classList.remove('selected-row'));
  renderChargingDetail([]);
}

function onSelectRoundTrip(index) {
  const trip = state.roundTrips[index];
  if (!trip) return;
  [...el.rtBody.querySelectorAll('tr')].forEach((tr) => tr.classList.remove('selected-row'));
  el.rtBody.querySelector(`tr[data-idx="${index}"]`)?.classList.add('selected-row');

  el.rtDetails.innerHTML = `
    <div class="d-flex flex-wrap gap-3 mb-2">
      <div><span class="d-block" style="font-size:0.68rem;color:var(--text-muted);text-transform:uppercase;letter-spacing:0.05em">Start</span><strong>${fmtDate(trip.start_time)}</strong></div>
      <div><span class="d-block" style="font-size:0.68rem;color:var(--text-muted);text-transform:uppercase;letter-spacing:0.05em">Ende</span><strong>${fmtDate(trip.end_time)}</strong></div>
    </div>
    <div class="row g-2 mt-1">
      <div class="col-6"><span style="font-size:0.68rem;color:var(--text-muted);text-transform:uppercase">Distanz</span><br><strong style="color:var(--accent-green)">${fmtNumber(trip.total_distance, 1)} km</strong></div>
      <div class="col-6"><span style="font-size:0.68rem;color:var(--text-muted);text-transform:uppercase">Fahrten</span><br><strong style="color:var(--accent-blue)">${trip.drive_count ?? '–'}</strong></div>
      <div class="col-6"><span style="font-size:0.68rem;color:var(--text-muted);text-transform:uppercase">Ladungen</span><br><strong style="color:var(--accent-amber)">${trip.charging_session_count ?? '–'}</strong></div>
      <div class="col-6"><span style="font-size:0.68rem;color:var(--text-muted);text-transform:uppercase">Ø Geschwindigkeit</span><br><strong style="color:var(--accent-violet)">${fmtNumber(trip.avg_speed, 1)} km/h</strong></div>
      <div class="col-6"><span style="font-size:0.68rem;color:var(--text-muted);text-transform:uppercase">SOC/100km</span><br><strong style="color:var(--accent-rose)">${fmtNumber(trip.soc_per_100km, 1)}</strong></div>
    </div>
  `;
  renderRoundTripMap(trip);
}

function renderPlannerResult(result) {
  if (!result) {
    el.plannerResult.innerHTML = '<span style="opacity:0.5">Keine Prognose vorhanden.</span>';
    return;
  }

  const stops = (result.stop_plan || []).map((stop) => `
    <li class="mb-1">
      <strong style="color:var(--accent-amber)">Stopp ${stop.stop}:</strong>
      ankommen bei ~<span style="color:var(--accent-rose)">${fmtNumber(stop.arrive_soc_percent, 1)}%</span>
      → laden auf <span style="color:var(--accent-green)">${fmtNumber(stop.charge_to_soc_percent, 1)}%</span>
    </li>
  `).join('');

  el.plannerResult.innerHTML = `
    <div class="alert alert-success mb-3">
      <strong>${result.destination}</strong><br>
      <span style="opacity:0.8">${fmtNumber(result.estimated_route_distance_km, 1)} km · ${fmtNumber(result.predicted_consumption_kwh_100km, 1)} kWh/100km</span>
    </div>
    <div class="row g-2">
      <div class="col-6 col-md-3">
        <span style="font-size:0.68rem;color:var(--text-muted);text-transform:uppercase">Wetter</span><br>
        <strong>${result.forecast_temperature_c == null ? '–' : `${fmtNumber(result.forecast_temperature_c, 1)} °C`}</strong>
      </div>
      <div class="col-6 col-md-3">
        <span style="font-size:0.68rem;color:var(--text-muted);text-transform:uppercase">Energiebedarf</span><br>
        <strong style="color:var(--accent-amber)">${fmtNumber(result.estimated_energy_needed_kwh, 2)} kWh</strong>
      </div>
      <div class="col-6 col-md-3">
        <span style="font-size:0.68rem;color:var(--text-muted);text-transform:uppercase">Ankunft SOC</span><br>
        <strong style="color:${result.estimated_arrival_soc_percent < 15 ? 'var(--accent-rose)' : 'var(--accent-green)'}">${fmtNumber(result.estimated_arrival_soc_percent, 1)}%</strong>
      </div>
      <div class="col-6 col-md-3">
        <span style="font-size:0.68rem;color:var(--text-muted);text-transform:uppercase">Ladestopps</span><br>
        <strong style="color:var(--accent-blue)">${result.recommended_stops}</strong>
      </div>
    </div>
    ${stops ? `<ul class="mt-2 mb-0" style="list-style:none;padding-left:0">${stops}</ul>` : '<p class="mt-2 mb-0" style="opacity:0.6">Keine Ladestopps erforderlich.</p>'}
  `;
}

async function handlePlannerSubmit(event) {
  event.preventDefault();
  el.plannerResult.innerHTML = '<span class="loading-pulse">Berechne Prognose ...</span>';

  try {
    const payload = {
      trip_date: el.plannerDate.value,
      destination: el.plannerDestination.value.trim(),
      start_soc: Number(el.plannerStartSoc.value || 80),
      reserve_soc: Number(el.plannerReserveSoc.value || 12),
    };

    const response = await fetch('/api/trip_planner', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    const result = await response.json();
    if (!response.ok) {
      throw new Error(result.error || 'Planung fehlgeschlagen');
    }
    renderPlannerResult(result);
  } catch (error) {
    el.plannerResult.innerHTML = `<div class="alert alert-danger mb-0">${error.message}</div>`;
  }
}

function registerEvents() {
  el.filterForm.addEventListener('submit', (e) => {
    e.preventDefault();
    loadDashboard();
  });

  el.resetButton.addEventListener('click', () => {
    el.startDate.value = '';
    el.endDate.value = '';
    loadDashboard();
  });

  el.chargingBody.addEventListener('click', (e) => {
    const row = e.target.closest('tr[data-idx]');
    if (row) onSelectCharging(Number(row.dataset.idx));
  });

  el.driveBody.addEventListener('click', (e) => {
    const row = e.target.closest('tr[data-idx]');
    if (row) onSelectDrive(Number(row.dataset.idx));
  });

  el.rtBody.addEventListener('click', (e) => {
    const row = e.target.closest('tr[data-idx]');
    if (row) onSelectRoundTrip(Number(row.dataset.idx));
  });

  document.querySelectorAll('.table-sort').forEach((button) => {
    button.addEventListener('click', () => {
      const tableName = button.dataset.table;
      const key = button.dataset.key;
      const current = state.sort[tableName] || { key: null, direction: 'asc' };
      const direction = current.key === key && current.direction === 'asc' ? 'desc' : 'asc';
      state.sort[tableName] = { key, direction };

      if (tableName === 'drives') renderDrivesTable();
      if (tableName === 'charging') renderChargingTable();
      if (tableName === 'roundTrips') renderRoundTripTable();
      updateSortIndicators();
    });
  });

  if (el.chartFilterForm) {
    el.chartFilterForm.addEventListener('input', () => renderCharts());
  }

  if (el.chartFilterReset) {
    el.chartFilterReset.addEventListener('click', () => {
      el.chartMinDistance.value = '2';
      el.chartPercentile.value = '95';
      el.chartOutliersToggle.checked = true;
      renderCharts();
    });
  }

  if (el.plannerForm) {
    el.plannerForm.addEventListener('submit', handlePlannerSubmit);
  }

  // Fix Leaflet maps in hidden tabs — invalidateSize when tab becomes visible
  document.querySelectorAll('button[data-bs-toggle="tab"]').forEach((tab) => {
    tab.addEventListener('shown.bs.tab', (e) => {
      const target = e.target.getAttribute('data-bs-target');
      if (target === '#drives-view' && state.map) {
        setTimeout(() => state.map.invalidateSize(), 50);
      }
      if (target === '#round-trips-view' && state.rtMap) {
        setTimeout(() => state.rtMap.invalidateSize(), 50);
      }
    });
  });
}

async function loadDashboard() {
  const query = getQuery();
  setStatus('loading', 'Loading...');
  try {
    const [drives, stats, charging, roundTrips] = await Promise.all([
      fetchJson('/api/drives', query),
      fetchJson('/api/stats', query),
      fetchJson('/api/charging_sessions', query),
      fetchJson('/api/round_trips', query),
    ]);

    state.drives = Array.isArray(drives) ? drives : [];
    state.charging = Array.isArray(charging) ? charging : [];
    state.roundTrips = Array.isArray(roundTrips) ? roundTrips : [];

    renderStats(stats || {});
    renderDrivesTable();
    renderChargingTable();
    renderRoundTripTable();
    renderDriveMap();
    renderCharts();
    updateSortIndicators();
    state.selectedChargingSessions = [];
    renderChargingDetail([]);
    el.rtDetails.innerHTML = '<span style="opacity:0.5">Rundtrip auswählen.</span>';
    state.rtLayer.clearLayers();

    const total = state.drives.length + state.charging.length;
    setStatus('ok', `${total} records loaded`);
  } catch (error) {
    el.stats.innerHTML = `<div class="col-12"><div class="alert alert-danger">${error.message}</div></div>`;
    setStatus('error', 'Connection failed');
  }
}

document.addEventListener('DOMContentLoaded', async () => {
  if (el.plannerDate) {
    el.plannerDate.value = new Date().toISOString().slice(0, 10);
  }
  // Load vehicle list for the selector
  try {
    const vehicles = await fetchJson('/api/vehicles');
    state.vehicles = Array.isArray(vehicles) ? vehicles : [];
    const sel = document.getElementById('vehicle-select');
    if (sel && state.vehicles.length) {
      state.vehicles.forEach(v => {
        const opt = document.createElement('option');
        opt.value = v.id;
        opt.textContent = v.name;
        sel.appendChild(opt);
      });
      // Re-trigger dashboard when vehicle selection changes
      sel.addEventListener('change', () => loadDashboard());
    }
  } catch (e) { /* vehicles API not available yet – ignore */ }
  initMaps();
  registerEvents();
  loadDashboard();
});
