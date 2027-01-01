// Drawing code for the live demo: the network picture and the throughput chart.
const INK = '#eef2ee', DIM = '#a9b5ae', FONT = '"DM Sans","Segoe UI",system-ui,sans-serif';
const HUE = ['', '#4a9bf5', '#ff8347', '#14cfa8', '#ffb92e', '#f58fb8', '#58c96a', '#a99bff', '#ff7475'];

// Match the canvas to its size on screen, so lines and text stay sharp.
function sized(canvas) {
  const w = canvas.clientWidth, h = canvas.clientHeight, r = devicePixelRatio || 1;
  if (canvas.width !== Math.round(w * r) || canvas.height !== Math.round(h * r)) {
    canvas.width = Math.round(w * r); canvas.height = Math.round(h * r);
  }
  const g = canvas.getContext('2d'); g.setTransform(r, 0, 0, r, 0, 0); g.clearRect(0, 0, w, h);
  return [g, w, h];
}

const spots = {};                      // where each peer is drawn now; it glides to its place

// peers: [{n, state, frac, label}], cells: chunk -> peer number (negative = in flight)
function drawNetwork(canvas, { peers, cells, big, small }) {
  const [g, w, h] = sized(canvas), x0 = w / 2, y0 = h / 2, R = Math.min(w, h) * .205;
  g.textAlign = 'center'; g.textBaseline = 'middle';
  g.strokeStyle = 'rgba(238,242,238,.07)'; g.lineWidth = 1;
  for (let k = 1; k < 6; k++) { g.beginPath(); g.arc(x0, y0, R + k * Math.max(w, h) * .085, 0, 7); g.stroke(); }

  peers.forEach((p, i) => {
    const a = -Math.PI / 2 + (i + (peers.length === 2 ? .5 : 0)) * 2 * Math.PI / peers.length;
    const tx = x0 + Math.cos(a) * (w / 2 - 50), ty = y0 + Math.sin(a) * (h / 2 - 52);
    const s = spots[p.n] ||= { x: x0, y: y0 };
    s.x += (tx - s.x) * .12; s.y += (ty - s.y) * .12;
    const dx = x0 - s.x, dy = y0 - s.y, len = Math.hypot(dx, dy) || 1, ux = dx / len, uy = dy / len;
    const at = t => [s.x + ux * (24 + t * (len - R - 40)), s.y + uy * (24 + t * (len - R - 40))];
    const live = p.state === 'online', col = live ? HUE[p.n] : p.state === 'frozen' ? '#8fb6d9' : '#66736c';
    const [ax, ay] = at(0), [bx, by] = at(1);

    g.strokeStyle = col; g.globalAlpha = .35; g.lineWidth = 2; g.setLineDash(live ? [] : [5, 7]);
    g.beginPath(); g.moveTo(ax, ay); g.lineTo(bx, by); g.stroke(); g.setLineDash([]);
    if (p.frac != null) {              // the chunk on its way, placed by how much has arrived
      const [px, py] = at(p.frac);
      g.globalAlpha = .95; g.lineWidth = 4; g.lineCap = 'round';
      g.beginPath(); g.moveTo(ax, ay); g.lineTo(px, py); g.stroke();
      g.globalAlpha = 1; g.fillStyle = col; g.shadowColor = col; g.shadowBlur = 16;
      g.beginPath(); g.roundRect(px - 9, py - 9, 18, 18, 5); g.fill(); g.shadowBlur = 0;
    }
    g.globalAlpha = 1; g.fillStyle = col; g.beginPath(); g.arc(s.x, s.y, 23, 0, 7); g.fill();
    g.fillStyle = '#0b1420'; g.font = `700 19px ${FONT}`; g.fillText(p.state === 'killed' ? '×' : p.n, s.x, s.y + 1);
    g.fillStyle = live ? INK : DIM; g.font = `500 14px ${FONT}`; g.fillText(p.label, s.x, s.y + (dy > h * .2 ? -36 : 36));
  });
  for (const n in spots) if (!peers.some(p => p.n === +n)) delete spots[n];

  // The downloader: a ring with one segment for each chunk, in the sender's colour.
  g.fillStyle = '#0b100e'; g.beginPath(); g.arc(x0, y0, R + 8, 0, 7); g.fill();
  const step = 2 * Math.PI / cells.length, gap = step * .16;
  g.lineWidth = Math.max(9, R * .17); g.lineCap = 'butt';
  cells.forEach((c, i) => {
    g.strokeStyle = c > 0 ? HUE[c] : c < 0 ? 'rgba(238,242,238,.45)' : 'rgba(238,242,238,.13)';
    g.beginPath(); g.arc(x0, y0, R - 2, -Math.PI / 2 + i * step + gap, -Math.PI / 2 + (i + 1) * step - gap); g.stroke();
  });
  g.fillStyle = INK; g.font = `700 ${Math.round(R * .5)}px ${FONT}`; g.fillText(big, x0, y0 - R * .1);
  g.fillStyle = DIM; g.font = `500 14px ${FONT}`; g.fillText(small, x0, y0 + R * .36);
}

// Stacked throughput over time. samples: [{t, v: {peer: MB/s}}], top: highest value to show
function drawFlow(canvas, samples, top) {
  const [g, w, h] = sized(canvas), L = 34, B = 24, T = 10;
  const end = Math.max(4, samples.length ? samples.at(-1).t : 0);
  const X = t => L + t / end * (w - L - 6), Y = v => h - B - v / top * (h - B - T);
  g.font = `500 13px ${FONT}`; g.textBaseline = 'middle'; g.lineWidth = 1;
  for (let k = 0; k <= 2; k++) {
    const v = top * k / 2;
    g.strokeStyle = 'rgba(238,242,238,.12)'; g.beginPath(); g.moveTo(L, Y(v)); g.lineTo(w - 6, Y(v)); g.stroke();
    g.fillStyle = DIM; g.textAlign = 'right'; g.fillText(+v.toFixed(1), L - 8, Y(v));
  }
  g.textAlign = 'left'; g.fillText('0 s', L, h - 9); g.textAlign = 'right'; g.fillText(end.toFixed(0) + ' s', w - 6, h - 9);
  if (samples.length < 2) return;
  const base = samples.map(() => 0);
  for (let n = 1; n <= 8; n++) {
    if (!samples.some(s => s.v[n])) continue;
    const upper = samples.map((s, i) => base[i] + (s.v[n] || 0));
    g.fillStyle = HUE[n]; g.globalAlpha = .88; g.beginPath();
    samples.forEach((s, i) => g[i ? 'lineTo' : 'moveTo'](X(s.t), Y(upper[i])));
    for (let i = samples.length - 1; i >= 0; i--) g.lineTo(X(samples[i].t), Y(base[i]));
    g.fill(); g.globalAlpha = 1; upper.forEach((v, i) => base[i] = v);
  }
}
