// Talking to the viewer's local server.

const params = new URLSearchParams(location.search);
export const TOKEN = params.get('token') || '';
export const OPEN_ON_START = params.get('open');

function headers(extra = {}) { return { 'X-Token': TOKEN, ...extra }; }

async function check(r) {
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try { const j = await r.json(); if (j.error) msg = j.error; } catch { /* not json */ }
    throw new Error(msg);
  }
  return r;
}

export async function get(path) {
  const r = await check(await fetch(path, { headers: headers() }));
  return r.json();
}

export async function post(path, body = {}) {
  const r = await check(await fetch(path, { method: 'POST', headers: headers({ 'Content-Type': 'application/json' }), body: JSON.stringify(body) }));
  return r.json();
}

export async function upload(file, onProgress) {
  // XHR for upload progress.
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open('POST', `/api/upload?name=${encodeURIComponent(file.name)}`);
    x.setRequestHeader('X-Token', TOKEN);
    x.upload.onprogress = (e) => e.lengthComputable && onProgress && onProgress(e.loaded / e.total);
    x.onload = () => (x.status < 300 ? resolve(JSON.parse(x.responseText)) : reject(new Error(x.responseText || x.statusText)));
    x.onerror = () => reject(new Error('upload failed'));
    x.send(file);
  });
}

export async function waitJob(id, onProgress) {
  for (;;) {
    const j = await get(`/api/job/${id}`);
    onProgress && onProgress(j);
    if (j.done) {
      if (j.error) throw new Error(j.error);
      return j.result;
    }
    await new Promise((r) => setTimeout(r, j.frac > 0.85 ? 25 : 60));
  }
}

const DTYPES = {
  f8: Float64Array, f4: Float32Array, u1: Uint8Array, i1: Int8Array, u2: Uint16Array, i2: Int16Array,
  u4: Uint32Array, i4: Int32Array, i8: BigInt64Array, u8: BigUint64Array,
};

// The decoded log, as typed-array views straight onto the downloaded buffer.
export async function fetchLog(id, onProgress) {
  const r = await check(await fetch(`/api/log/${id}/data`, { headers: headers() }));
  const total = Number(r.headers.get('Content-Length')) || 0;
  let buf;
  if (r.body && total && onProgress) {
    const reader = r.body.getReader();
    const out = new Uint8Array(total);
    let got = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      out.set(value, got);
      got += value.length;
      onProgress(got / total);
    }
    buf = out.buffer;
  } else {
    buf = await r.arrayBuffer();
  }
  const hl = new DataView(buf).getUint32(0, true);
  const head = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, hl)));
  const base = 4 + hl;
  const cols = {};
  for (const c of head.columns) {
    const T = DTYPES[c.dtype];
    if (!T) continue;
    cols[c.name] = new T(buf, base + c.offset, c.length);
  }
  return { head, cols, buffer: buf };
}
