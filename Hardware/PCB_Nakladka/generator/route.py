"""Prosty autorouter (siatka 0.1 mm, A*, 2 warstwy, trasy ortogonalne). GND zostaje dla wylewki."""
import heapq, sys, math
import numpy as np
import pcbnew

SRC = sys.argv[1]; DST = sys.argv[2]
board = pcbnew.LoadBoard(SRC)
mm = pcbnew.FromMM; tomm = pcbnew.ToMM
G = 0.1                      # krok siatki [mm]
TW, CLR, VIA_D, VIA_DR = 0.25, 0.2, 0.6, 0.3
SKIP = {"GND"}

bb = board.GetBoardEdgesBoundingBox()
X0, Y0 = tomm(bb.GetX()) - 1, tomm(bb.GetY()) - 1
X1, Y1 = tomm(bb.GetRight()) + 1, tomm(bb.GetBottom()) + 1
NX, NY = int((X1 - X0) / G) + 1, int((Y1 - Y0) / G) + 1
print("siatka", NX, NY)
F, B = 0, 1
LAY = [pcbnew.F_Cu, pcbnew.B_Cu]

def gx(x): return int(round((x - X0) / G))
def gy(y): return int(round((y - Y0) / G))

def rect_mask(arr, xa, ya, xb, yb, infl):
    ia, ib = max(0, gx(xa - infl)), min(NX - 1, gx(xb + infl))
    ja, jb = max(0, gy(ya - infl)), min(NY - 1, gy(yb + infl))
    if ia <= ib and ja <= jb:
        arr[ia:ib + 1, ja:jb + 1] = True

# --- zbierz pady ---
nets = {}      # nazwa -> {"pads": [...], }
pads = []
for fp in board.GetFootprints():
    for p in fp.Pads():
        r = p.GetBoundingBox()
        info = dict(net=p.GetNetname(), x=tomm(p.GetPosition().x), y=tomm(p.GetPosition().y),
                    box=(tomm(r.GetX()), tomm(r.GetY()), tomm(r.GetRight()), tomm(r.GetBottom())),
                    tht=p.GetAttribute() in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH),
                    npth=p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH, ref=fp.GetReference(), num=p.GetNumber())
        pads.append(info)

netnames = sorted(set(p["net"] for p in pads if p["net"]) )
masks = {}   # net -> [track_block_F, track_block_B, via_block_F, via_block_B]
def getm(n):
    if n not in masks:
        masks[n] = [np.zeros((NX, NY), bool) for _ in range(4)]
    return masks[n]

TRK_INF = CLR + TW / 2 + 0.02           # od miedzi innej sieci do osi trasy
VIA_INF = CLR + VIA_D / 2 + 0.02        # do środka przelotki

def add_pad_mask(p):
    n = p["net"] or "__none__"
    m = getm(n)
    xa, ya, xb, yb = p["box"]
    layers = [F, B] if p["tht"] else [F]
    for l in layers:
        rect_mask(m[l], xa, ya, xb, yb, TRK_INF)
        rect_mask(m[2 + l], xa, ya, xb, yb, VIA_INF)
for p in pads: add_pad_mask(p)

# krawędź płytki
edge = getm("__edge__")
ex0, ey0, ex1, ey1 = tomm(bb.GetX()), tomm(bb.GetY()), tomm(bb.GetRight()), tomm(bb.GetBottom())
for l in (F, B):
    for arr, inf in ((edge[l], 0.3 + TW / 2 + 0.05), (edge[2 + l], 0.3 + VIA_D / 2 + 0.05)):
        rect_mask(arr, ex0 - 2, ey0 - 2, ex1 + 2, ey0, inf)
        rect_mask(arr, ex0 - 2, ey1, ex1 + 2, ey1 + 2, inf)
        rect_mask(arr, ex0 - 2, ey0 - 2, ex0, ey1 + 2, inf)
        rect_mask(arr, ex1, ey0 - 2, ex1 + 2, ey1 + 2, inf)

tracks = []   # (net, layer, (x1,y1),(x2,y2))
vias = []     # (net, x, y)

def add_track_mask(net, l, a, b):
    m = getm(net)
    xa, xb = sorted((a[0], b[0])); ya, yb = sorted((a[1], b[1]))
    rect_mask(m[l], xa, ya, xb, yb, TW + CLR + 0.02)             # oś trasy obcej -> oś nowej
    rect_mask(m[2 + l], xa, ya, xb, yb, TW / 2 + CLR + VIA_D / 2 + 0.02)

def add_via_mask(net, x, y):
    m = getm(net)
    for l in (F, B):
        rect_mask(m[l], x, y, x, y, VIA_D / 2 + CLR + TW / 2 + 0.02)
        rect_mask(m[2 + l], x, y, x, y, VIA_D + CLR + 0.02)

def blocked_for(net):
    tb = [np.zeros((NX, NY), bool), np.zeros((NX, NY), bool)]
    vb = [np.zeros((NX, NY), bool), np.zeros((NX, NY), bool)]
    for n, m in masks.items():
        if n == net: continue
        for l in (F, B):
            tb[l] |= m[l]; vb[l] |= m[2 + l]
    return tb, vb

def astar(srcs, targets, center, tb, vb):
    """srcs: dict cell->layer set; targets: set((l,i,j)). Zwraca ścieżkę lista (l,i,j)."""
    tx, ty = center
    heap = []
    best = {}
    parent = {}
    for (l, i, j) in srcs:
        best[(l, i, j, -1)] = 0
        heapq.heappush(heap, (abs(i - tx) + abs(j - ty), 0, (l, i, j, -1)))
        parent[(l, i, j, -1)] = None
    VIA_COST, TURN, WRONG = 120, 4, 1
    while heap:
        f, g, st = heappop(heap) if False else heapq.heappop(heap)
        if best.get(st, 1e18) < g: continue
        l, i, j, d = st
        if (l, i, j) in targets:
            path = []
            s = st
            while s is not None:
                path.append(s[:3]); s = parent[s]
            return path[::-1]
        # ruchy: 0:+x 1:-x 2:+y 3:-y
        for nd, (di, dj) in enumerate(((1, 0), (-1, 0), (0, 1), (0, -1))):
            ni, nj = i + di, j + dj
            if not (0 <= ni < NX and 0 <= nj < NY): continue
            if tb[l][ni, nj] and (l, ni, nj) not in targets: continue
            c = 1
            if d != -1 and (nd // 2) != (d // 2): c += TURN
            horiz = nd < 2
            if (l == F) != horiz: c += WRONG
            ns = (l, ni, nj, nd); ng = g + c
            if ng < best.get(ns, 1e18):
                best[ns] = ng; parent[ns] = st
                heapq.heappush(heap, (ng + abs(ni - tx) + abs(nj - ty), ng, ns))
        # przelotka
        ol = 1 - l
        if not vb[l][i, j] and not vb[ol][i, j] and not tb[ol][i, j]:
            ns = (ol, i, j, -1); ng = g + VIA_COST
            if ng < best.get(ns, 1e18):
                best[ns] = ng; parent[ns] = st
                heapq.heappush(heap, (ng + abs(i - tx) + abs(j - ty), ng, ns))
    return None

def pad_cells(p):
    xa, ya, xb, yb = p["box"]
    cx, cy = p["x"], p["y"]
    hw, hh = (xb - xa) / 2, (yb - ya) / 2
    r = min(hw, hh) - 0.2
    cells = set()
    for i in range(gx(cx - hw), gx(cx + hw) + 1):
        for j in range(gy(cy - hh), gy(cy + hh) + 1):
            x, y = X0 + i * G, Y0 + j * G
            if abs(x - cx) <= hw - 0.25 and abs(y - cy) <= hh - 0.25 and math.hypot(x - cx, y - cy) <= max(r, 0.12) + max(hw, hh) - min(hw, hh):
                for l in ([F, B] if p["tht"] else [F]):
                    cells.add((l, i, j))
    if not cells:
        for l in ([F, B] if p["tht"] else [F]):
            cells.add((l, gx(cx), gy(cy)))
    return cells

def commit(net, path):
    # path: lista (l,i,j); zamień na odcinki i przelotki
    pts = [(l, X0 + i * G, Y0 + j * G) for l, i, j in path]
    segs = []
    k = 0
    while k < len(pts) - 1:
        l, x, y = pts[k]
        if pts[k + 1][0] != l:
            vias.append((net, x, y)); add_via_mask(net, x, y); k += 1; continue
        # rozciągnij prostą
        m = k + 1
        dx = pts[m][1] - x; dy = pts[m][2] - y
        while m + 1 < len(pts) and pts[m + 1][0] == l and \
              abs((pts[m + 1][1] - pts[m][1]) - dx) < 1e-9 and abs((pts[m + 1][2] - pts[m][2]) - dy) < 1e-9:
            m += 1
        segs.append((l, (x, y), (pts[m][1], pts[m][2])))
        k = m
    for l, a, b in segs:
        tracks.append((net, l, a, b)); add_track_mask(net, l, a, b)
    return pts

failed = []
route_nets = [n for n in netnames if n and n not in SKIP]
# kolejność: sieci o najmniejszym rozpiętości najpierw
def span(n):
    ps = [p for p in pads if p["net"] == n]
    xs = [p["x"] for p in ps]; ys = [p["y"] for p in ps]
    return (max(xs) - min(xs)) + (max(ys) - min(ys))
route_nets.sort(key=span)

for n in route_nets:
    ps = [p for p in pads if p["net"] == n]
    if len(ps) < 2: continue
    # drzewo: zaczynamy od pierwszego pada
    tree_cells = {}
    first = ps[0]
    for c in pad_cells(first): tree_cells[c] = 1
    left = ps[1:]
    stubs = []
    while left:
        tb, vb = blocked_for(n)
        # najbliższy pad do drzewa
        tx = [X0 + c[1] * G for c in tree_cells]; ty = [Y0 + c[2] * G for c in tree_cells]
        left.sort(key=lambda p: min(abs(p["x"] - a) + abs(p["y"] - b) for a, b in zip(tx[::7] or tx, ty[::7] or ty)))
        tgt = left.pop(0)
        targets = pad_cells(tgt)
        path = astar(tree_cells, targets, (gx(tgt["x"]), gy(tgt["y"])), tb, vb)
        if path is None:
            failed.append((n, tgt["ref"], tgt["num"])); continue
        commit(n, path)
        for (l, i, j) in path: tree_cells[(l, i, j)] = 1
        for c in targets: tree_cells[c] = 1
print("nieudane:", failed)

# --- zapis do płytki ---
netinfo = board.GetNetsByName()
def NI(name): return netinfo[name]
for n, l, a, b in tracks:
    t = pcbnew.PCB_TRACK(board)
    t.SetStart(pcbnew.VECTOR2I(mm(a[0]), mm(a[1]))); t.SetEnd(pcbnew.VECTOR2I(mm(b[0]), mm(b[1])))
    t.SetWidth(mm(TW)); t.SetLayer(LAY[l]); t.SetNet(NI(n)); board.Add(t)
for n, x, y in vias:
    v = pcbnew.PCB_VIA(board)
    v.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y))); v.SetWidth(mm(VIA_D)); v.SetDrill(mm(VIA_DR))
    v.SetViaType(pcbnew.VIATYPE_THROUGH); v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); v.SetNet(NI(n)); board.Add(v)
board.Save(DST)
print("tracks", len(tracks), "vias", len(vias))
