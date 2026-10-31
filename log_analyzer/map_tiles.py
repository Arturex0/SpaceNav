"""Minimal XYZ map-tile fetcher for matplotlib backgrounds.

Downloads web-mercator tiles covering a box, stitches them into one image and
returns it with its extent in web-mercator metres (EPSG:3857), so it can be
drawn with `ax.imshow(img, extent=extent)`. Tiles are cached on disk in
.tile_cache/ so repeat runs work offline.

DynamicBasemap keeps an axes' background at a tile zoom that matches the
current view, re-fetching in the background as the user zooms and pans.
"""

import io
import math
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

CACHE_DIR = Path(__file__).resolve().parent / ".tile_cache"
USER_AGENT = "SpaceNav-log-analyzer/1.0 (personal flight log viewer)"
EARTH_R = 6378137.0
ORIGIN = math.pi * EARTH_R  # 20037508.34 m

PROVIDERS = {
    "satellite": {
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/"
               "World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "max_zoom": 19,
        "attribution": "Tiles © Esri — Source: Esri, Maxar, Earthstar "
                       "Geographics, and the GIS User Community",
    },
    "osm": {
        "url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        "max_zoom": 19,
        "attribution": "© OpenStreetMap contributors",
    },
    "topo": {
        "url": "https://tile.opentopomap.org/{z}/{x}/{y}.png",
        "max_zoom": 17,
        "attribution": "© OpenStreetMap contributors, SRTM | "
                       "© OpenTopoMap (CC-BY-SA)",
    },
}


def to_mercator(lat, lon):
    """lat/lon degrees (scalars or arrays) -> web-mercator metres."""
    lat = np.radians(np.asarray(lat, dtype=float))
    lon = np.radians(np.asarray(lon, dtype=float))
    return EARTH_R * lon, EARTH_R * np.log(np.tan(math.pi / 4 + lat / 2))


def _tile_xy(lat, lon, z):
    n = 2 ** z
    x = (lon + 180.0) / 360.0 * n
    y = (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n
    return x, y


def _merc_to_tile(x, y, z):
    """Web-mercator metres -> fractional tile coordinates at zoom z."""
    n = 2 ** z
    return (x + ORIGIN) / (2 * ORIGIN) * n, (ORIGIN - y) / (2 * ORIGIN) * n


def _get_tile(provider, z, x, y):
    path = CACHE_DIR / provider / str(z) / str(x) / f"{y}.png"
    if path.is_file():
        return Image.open(path).convert("RGB")
    url = PROVIDERS[provider]["url"].format(z=z, x=x, y=y)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as r:
        img = Image.open(io.BytesIO(r.read())).convert("RGB")
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return img


def zoom_for_span(span_m, px, provider="satellite"):
    """Tile zoom at which a span of span_m mercator metres covers ~px pixels."""
    # ceil: never show tiles stretched beyond their native resolution
    z = math.ceil(math.log2(px * 2 * ORIGIN / (256 * max(span_m, 1e-3))))
    return max(1, min(z, PROVIDERS[provider]["max_zoom"]))


def fetch_mercator(x0, x1, y0, y1, provider, zoom, max_tiles=150):
    """Fetch tiles covering a mercator box. Lowers the zoom if the box would
    need more than max_tiles. Returns (image, extent, zoom)."""
    zoom = min(zoom, PROVIDERS[provider]["max_zoom"])
    while True:
        fx0, fy0 = _merc_to_tile(x0, y1, zoom)  # top-left
        fx1, fy1 = _merc_to_tile(x1, y0, zoom)  # bottom-right
        tx0, ty0 = max(int(fx0), 0), max(int(fy0), 0)
        tx1, ty1 = min(int(fx1), 2 ** zoom - 1), min(int(fy1), 2 ** zoom - 1)
        if (tx1 - tx0 + 1) * (ty1 - ty0 + 1) <= max_tiles or zoom <= 1:
            break
        zoom -= 1

    coords = [(tx, ty) for tx in range(tx0, tx1 + 1) for ty in range(ty0, ty1 + 1)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        tiles = list(pool.map(lambda c: _get_tile(provider, zoom, *c), coords))
    mosaic = Image.new("RGB", ((tx1 - tx0 + 1) * 256, (ty1 - ty0 + 1) * 256))
    for (tx, ty), tile in zip(coords, tiles):
        mosaic.paste(tile, ((tx - tx0) * 256, (ty - ty0) * 256))

    size = 2 * ORIGIN / 2 ** zoom  # tile edge in mercator metres
    extent = (-ORIGIN + tx0 * size, -ORIGIN + (tx1 + 1) * size,
              ORIGIN - (ty1 + 1) * size, ORIGIN - ty0 * size)
    return np.asarray(mosaic), extent, zoom


class DynamicBasemap:
    """Tile background for a matplotlib axes in web-mercator coordinates that
    follows the view: after a zoom or pan settles, tiles at the matching zoom
    level are fetched in a background thread and swapped in.

    Pass `zoom` to pin the tile zoom level (tiles still follow panning).
    """

    MARGIN = 0.15  # fetch this much extra around the view, for small pans

    def __init__(self, ax, provider="satellite", zoom=None):
        self.ax, self.provider, self.fixed_zoom = ax, provider, zoom
        self.attribution = PROVIDERS[provider]["attribution"]
        self.im = None
        self.zoom = None
        self.extent = None
        self._gen = 0                  # request counter, to drop stale results
        self._future = None
        self._pool = ThreadPoolExecutor(max_workers=1)
        canvas = ax.figure.canvas
        self._debounce = canvas.new_timer(interval=250)
        self._debounce.single_shot = True
        self._debounce.add_callback(self._request)
        self._poll = canvas.new_timer(interval=50)
        self._poll.add_callback(self._check)
        ax.callbacks.connect("xlim_changed", self._on_view)
        ax.callbacks.connect("ylim_changed", self._on_view)
        canvas.mpl_connect("resize_event", self._on_view)
        ax.basemap = self  # callbacks hold weak refs; keep this object alive

    def _target(self):
        """(box, zoom) wanted for the current view."""
        (x0, x1), (y0, y1) = self.ax.get_xlim(), self.ax.get_ylim()
        if self.fixed_zoom is not None:
            z = self.fixed_zoom
        else:
            px = max(self.ax.bbox.width, self.ax.bbox.height, 100)
            z = zoom_for_span(max(x1 - x0, y1 - y0), px, self.provider)
        mx, my = (x1 - x0) * self.MARGIN, (y1 - y0) * self.MARGIN
        return (x0 - mx, x1 + mx, y0 - my, y1 + my), z, (x0, x1, y0, y1)

    def _covers(self, view, z):
        if self.extent is None or z != self.zoom:
            return False
        x0, x1, y0, y1 = view
        e = self.extent
        return e[0] <= x0 and x1 <= e[1] and e[2] <= y0 and y1 <= e[3]

    def load_now(self):
        """Fetch synchronously for the current view (initial draw / saving)."""
        box, z, _ = self._target()
        img, extent, z = fetch_mercator(*box, self.provider, z)
        self._apply(img, extent, z)
        return z

    def _on_view(self, *_):
        self._debounce.stop()
        self._debounce.start()

    def _request(self):
        box, z, view = self._target()
        if self._covers(view, z):
            return
        self._gen += 1
        gen = self._gen
        self._future = (gen, self._pool.submit(fetch_mercator, *box, self.provider, z))
        self._poll.start()

    def _check(self):
        if self._future is None or not self._future[1].done():
            return
        self._poll.stop()
        gen, fut = self._future
        self._future = None
        if gen != self._gen:
            return
        try:
            img, extent, z = fut.result()
        except Exception as e:  # network trouble: keep the current image
            print(f"tile fetch failed: {e}", file=sys.stderr)
            return
        self._apply(img, extent, z)
        self.ax.figure.canvas.draw_idle()

    def _apply(self, img, extent, z):
        xlim, ylim = self.ax.get_xlim(), self.ax.get_ylim()
        if self.im is None:
            self.im = self.ax.imshow(img, extent=extent, interpolation="bilinear",
                                     zorder=0)
        else:
            self.im.set_data(img)
            self.im.set_extent(extent)
        # imshow/set_extent may autoscale; keep the user's view
        self.ax.set_xlim(xlim, emit=False)
        self.ax.set_ylim(ylim, emit=False)
        self.extent, self.zoom = extent, z
