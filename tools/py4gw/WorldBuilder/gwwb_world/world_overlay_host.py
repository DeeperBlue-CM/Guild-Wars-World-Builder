"""Py4GW painter for the explored-area layer on the in-game mission map.

Uses only public Py4GW drawing: ``DXOverlay`` retained geometry in world space,
with the transform and clip rectangle of Py4GW's own Map Overlay terrain
(``py4gwcorelib_src/map_overlay/terrain.py``, mission mode). The geometry is
sent to the overlay once per layer change; each frame only sets the transform
and renders. No game file, texture or native library is touched.
"""

GWINCH_ZOOM = 100.0  # Py4GW's terrain divides the adjusted map zoom by 100.


def argb(rgba):
    r, g, b, a = (max(0, min(255, int(v))) for v in rgba)
    return (a << 24) | (r << 16) | (g << 8) | b


class MissionMapPainter:
    """One retained DXOverlay per layer, drawn in a fixed order."""

    def __init__(self, map_api, make_renderer, vec2, projection):
        self.map = map_api
        self._make = make_renderer
        self._vec2 = vec2
        self.proj = projection
        self.layers = {}   # name -> [renderer, quads]
        self.order = []
        self.map_id = None

    @classmethod
    def from_host(cls):
        """Raises ImportError outside Py4GW, or when its drawing modules moved."""
        from Py4GWCoreLib.DXOverlay import DXOverlay
        from Py4GWCoreLib.Map import Map
        from Py4GWCoreLib.py4gwcorelib_src.map_overlay.projection import AxisAlignedProjection
        from PyOverlay import Vec2f
        return cls(Map, DXOverlay, Vec2f, AxisAlignedProjection())

    def _renderer(self, name):
        entry = self.layers.get(name)
        if entry is None:
            renderer = self._make()
            renderer.world_space.set_world_space(True)
            entry = self.layers[name] = [renderer, 0]
        return entry

    def set_layers(self, map_id, layers):
        """layers: [(name, quads in host XY, rgba)], back to front."""
        vec2 = self._vec2
        self.order = []
        for name, quads, rgba in layers:
            entry = self._renderer(name)
            shapes = [[vec2(float(x), float(y)) for x, y in quad] for quad in quads]
            entry[0].set_primitives(shapes, argb(rgba))
            entry[1] = len(shapes)
            self.order.append(name)
        self.map_id = map_id

    def clear(self):
        for entry in self.layers.values():
            entry[0].set_primitives([], 0)
            entry[1] = 0
        self.order, self.map_id = [], None

    def draw(self, map_id):
        """Draw when the mission map of ``map_id`` is open. Returns True when drawn."""
        if map_id is None or map_id != self.map_id or not any(self.layers[n][1] for n in self.order):
            return False
        mission = self.map.MissionMap
        if not mission.IsWindowOpen() or self.map.GetMapID() != map_id:
            return False
        proj = self.proj
        if not proj.refresh():
            return False
        origin_x, origin_y = proj.game_to_screen(0.0, 0.0)
        zoom = mission.GetAdjustedZoom(proj.zoom, zoom_offset=0.0) / GWINCH_ZOOM
        for name in self.order:
            renderer, quads = self.layers[name]
            if not quads:
                continue
            renderer.inverse_rendering(False)
            renderer.mask.set_rectangle_mask(True)
            renderer.mask.set_rectangle_mask_bounds(proj.left, proj.top, proj.width, proj.height)
            renderer.world_space.set_pan(origin_x, origin_y)
            renderer.world_space.set_zoom(zoom)
            renderer.world_space.set_scale(proj.scale_x)
            renderer.render()
        return True
