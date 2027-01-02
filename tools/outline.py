"""The outlines of a font's characters, and how much of each pixel a shape covers: FreeType, by way of ctypes, so that nothing has to be installed
for it. Lengths are in pixels, y goes up from the line that the letters stand on. A shape is a list of contours, a contour a list of points (x, y)."""
import ctypes as C
import math
from ctypes.util import find_library

ft = C.CDLL(find_library("freetype"))
Long, Int, Pointer, Short = C.c_long, C.c_int, C.c_void_p, C.c_short


class Generic(C.Structure):
    _fields_ = [("data", Pointer), ("end", Pointer)]


class Outline(C.Structure):
    _fields_ = [("contours", Short), ("points", Short), ("point", Pointer), ("tag", Pointer), ("end", Pointer), ("flags", Int)]


class Bitmap(C.Structure):
    _fields_ = [("rows", C.c_uint), ("width", C.c_uint), ("pitch", Int), ("buffer", Pointer), ("grays", C.c_ushort), ("mode", C.c_ubyte),
                ("palette_mode", C.c_ubyte), ("palette", Pointer)]


class Slot(C.Structure):
    _fields_ = [("library", Pointer), ("face", Pointer), ("next", Pointer), ("index", C.c_uint), ("generic", Generic), ("metrics", Long * 8),
                ("plain", Long), ("down", Long), ("advance", Long * 2), ("format", C.c_uint), ("bitmap", Bitmap), ("left", Int), ("top", Int),
                ("outline", Outline)]


class Face(C.Structure):
    _fields_ = [("faces", Long), ("index", Long), ("flags", Long), ("style", Long), ("glyphs", Long), ("names", C.c_char_p * 2), ("fixed", Int),
                ("sizes", Pointer), ("maps", Int), ("map", Pointer), ("generic", Generic), ("box", Long * 4), ("em", C.c_ushort), ("metrics", Short * 7),
                ("slot", C.POINTER(Slot))]


class Vector(C.Structure):
    _fields_ = [("x", Long), ("y", Long)]


class Axis(C.Structure):
    _fields_ = [("name", C.c_char_p), ("least", Long), ("usual", Long), ("most", Long), ("tag", C.c_ulong), ("text", C.c_uint)]


class Axes(C.Structure):
    """what can be chosen in a font file that holds many fonts: their weight, how wide they are"""
    _fields_ = [("n", C.c_uint), ("designs", C.c_uint), ("named", C.c_uint), ("axis", C.POINTER(Axis)), ("instance", Pointer)]


library = Pointer()
assert not ft.FT_Init_FreeType(C.byref(library))
ft.FT_Load_Char.argtypes = [C.POINTER(Face), C.c_ulong, C.c_int32]
ft.FT_Get_Char_Index.argtypes = [C.POINTER(Face), C.c_ulong]
NO_BITMAP, GRAY = 8, 2  # FT_LOAD_NO_BITMAP, FT_PIXEL_MODE_GRAY
DRAWN, ROWS = 2, 32 | 1 << 16  # FT_LOAD_NO_HINTING: as the font was drawn; FT_LOAD_FORCE_AUTOHINT and _TARGET_LIGHT: FreeType puts on the rows what is level
STEPS = 8  # straight pieces for each curve


class Font:
    """A font file at a size. The instructions in it are followed: they put what is level on the rows, and leave x alone. how: DRAWN or ROWS instead.
    axes: wght=.. and so on, for a file that leaves the choice."""
    def __init__(self, path, size, how=0, **axes):
        self.face, self.how = C.POINTER(Face)(), how
        assert not ft.FT_New_Face(library, str(path).encode(), Long(0), C.byref(self.face)), path
        if axes:
            self.choose({int.from_bytes(tag.encode(), "big"): v for tag, v in axes.items()})
        self.scale(size)

    def choose(self, axes):
        its = C.POINTER(Axes)()
        assert not ft.FT_Get_MM_Var(self.face, C.byref(its))
        all_ = its.contents.axis[:its.contents.n]
        assert axes.keys() <= {a.tag for a in all_}
        at = (Long * len(all_))(*(round(axes[a.tag] * 65536) if a.tag in axes else a.usual for a in all_))
        assert not ft.FT_Set_Var_Design_Coordinates(self.face, C.c_uint(len(all_)), at)

    def scale(self, size):
        assert not ft.FT_Set_Char_Size(self.face, Long(0), Long(round(size * 64)), 72, 72)

    def has(self, c):
        return ft.FT_Get_Char_Index(self.face, ord(c)) != 0

    def outline(self, c):
        """Its shape, and how far it is to the next letter: as it was drawn, and in whole pixels as the instructions want it."""
        assert not ft.FT_Load_Char(self.face, ord(c), NO_BITMAP | self.how), c
        slot = self.face.contents.slot.contents
        o, shape, first = slot.outline, [], 0
        at, tag, end = C.cast(o.point, C.POINTER(Vector)), C.cast(o.tag, C.POINTER(C.c_ubyte)), C.cast(o.end, C.POINTER(C.c_ushort))
        for k in range(o.contours):
            shape.append(flat([(at[i].x / 64, at[i].y / 64, tag[i] & 3) for i in range(first, end[k] + 1)]))
            first = end[k] + 1
        return [c for c in shape if len(c) > 2], slot.plain / 65536, round(slot.advance[0] / 64)


def flat(points):
    """A contour without curves. The third number tells what a point is: 1 on the contour, 0 and 2 the handle of a curve with one or two."""
    full = []
    for a, b in sides(points):
        full.append(a)
        if a[2] == b[2] == 0:  # the point between two handles is left out in the file
            full.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, 1))
    first = next(i for i, p in enumerate(full) if p[2] == 1)
    full = full[first:] + full[:first + 1]
    out, i = [], 0
    while i < len(full) - 1:
        n = {1: 1, 0: 2, 2: 3}[full[i + 1][2]]
        curve = full[i:i + n + 1]
        for k in range(STEPS if n > 1 else 1):
            t = k / STEPS
            part = [math.comb(n, j) * (1 - t) ** (n - j) * t ** j for j in range(n + 1)]
            out.append(tuple(math.fsum(p * q[axis] for p, q in zip(part, curve)) for axis in (0, 1)))
        i += n
    return [p for i, p in enumerate(out) if p != out[i - 1]]


def sides(contour):
    """from each point to the next one"""
    return zip(contour, contour[1:] + contour[:1])


def covered(shape, x0, y0, w, h):
    """How much of each pixel, 0 to 1, row by row from the top; (x0, y0) is the lower left corner."""
    n, k = sum(map(len, shape)), 0
    at, end = (Vector * n)(), (C.c_ushort * len(shape))()
    for i, c in enumerate(shape):
        for x, y in c:
            at[k] = Vector(round((x - x0) * 64), round((y - y0) * 64))
            k += 1
        end[i] = k - 1
    px, on = (C.c_ubyte * (w * h))(), (C.c_ubyte * n)(*[1] * n)
    o = Outline(len(shape), n, C.cast(at, Pointer), C.cast(on, Pointer), C.cast(end, Pointer), 0)
    b = Bitmap(h, w, w, C.cast(px, Pointer), 256, GRAY, 0, None)
    assert not ft.FT_Outline_Get_Bitmap(library, C.byref(o), C.byref(b))
    return [v / 255 for v in px]


def turned(shape):
    """across for along"""
    return [[(y, x) for x, y in c] for c in shape]


def reach(shape):
    """from where to where in x; the same of turned() in y"""
    xs = [x for c in shape for x, _ in c]
    return min(xs), max(xs)


def moved(shape, dx, dy=0, wide=1):
    """wide: first so many times as wide"""
    return [[(x * wide + dx, y + dy) for x, y in c] for c in shape]
