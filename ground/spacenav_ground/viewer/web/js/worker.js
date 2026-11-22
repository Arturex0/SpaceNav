// Runs the flight analysis off the UI thread.
import { analyse } from './analysis.js';

self.onmessage = (e) => {
  const { id, cols, head, opts } = e.data;
  try {
    const r = analyse(cols, head, opts);
    const transfer = [];
    if (r.series) for (const v of Object.values(r.series)) if (v && v.buffer && !transfer.includes(v.buffer)) transfer.push(v.buffer);
    for (const k of ['pathIdx', 'baroAgl', 'gpsAgl', 'gpsE', 'gpsN']) if (r[k] && r[k].buffer && !transfer.includes(r[k].buffer)) transfer.push(r[k].buffer);
    self.postMessage({ id, result: r }, transfer);
  } catch (err) {
    self.postMessage({ id, error: `${err && err.message}\n${err && err.stack}` });
  }
};
