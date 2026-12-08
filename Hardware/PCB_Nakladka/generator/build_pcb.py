import sys, math
import pcbnew
from design import *

FP = "/usr/share/kicad/footprints"
OX, OY = 130.0, 100.0           # punkt (0,0) nakładki na arkuszu
mm = pcbnew.FromMM

def V(x, y):
    return pcbnew.VECTOR2I(mm(OX + x), mm(OY + y))

board = pcbnew.BOARD()
nets = {}
def net(name):
    if name not in nets:
        n = pcbnew.NETINFO_ITEM(board, name)
        board.Add(n)
        nets[name] = n
    return nets[name]

def load(lib, name, ref, val, x, y, rot=0, flip=False):
    fp = pcbnew.FootprintLoad(f"{FP}/{lib}.pretty" if not lib.startswith("/") else lib, name)
    fp.SetFPID(pcbnew.LIB_ID(lib.split("/")[-1].replace(".pretty", ""), name))
    fp.SetReference(ref)
    fp.SetValue(val)
    fp.SetPosition(V(x, y))
    fp.SetOrientationDegrees(rot)
    fp.Value().SetVisible(False)
    if ref[0] in "JUH": fp.Reference().SetVisible(False)
    else: fp.Reference().SetTextSize(pcbnew.VECTOR2I(mm(0.8), mm(0.8)))
    board.Add(fp)
    return fp

def setnet(fp, padnum, netname):
    for p in fp.Pads():
        if p.GetNumber() == str(padnum):
            p.SetNet(net(netname))
            return
    raise KeyError((fp.GetReference(), padnum))

def text(s, x, y, rot=0, size=0.9, layer=pcbnew.F_SilkS, just=pcbnew.GR_TEXT_H_ALIGN_LEFT):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(s)
    t.SetPosition(V(x, y))
    t.SetLayer(layer)
    t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
    t.SetTextThickness(mm(0.15))
    t.SetTextAngleDegrees(rot)
    t.SetHorizJustify(just)
    board.Add(t)

# ---------- obrys ----------
X0, X1, Y0, Y1 = -56.6, 56.6, -40.0, 67.0
def edge(a, b, c, d):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(V(a, b)); s.SetEnd(V(c, d))
    s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(mm(0.1))
    board.Add(s)
edge(X0, Y0, X1, Y0); edge(X1, Y0, X1, Y1); edge(X1, Y1, X0, Y1); edge(X0, Y1, X0, Y0)

# ---------- gniazda Nucleo ----------
nuc = load("/home/claude/pcb/Nakladka.pretty", "Nucleo_Morpho_Sockets", "U1", "NUCLEO-F303RE", 0, 0)
for netname, pin in MCU_NETS.items():
    setnet(nuc, MORPHO[pin], netname)
setnet(nuc, MORPHO["+3V3"], "+3V3")
setnet(nuc, MORPHO["GND_A"], "GND")
setnet(nuc, MORPHO["GND_B"], "GND")

# ---------- złącza ----------
PITCH, GAP = 5.08, 6.8
FPN = lambda n: f"TerminalBlock_Phoenix_MKDS-1,5-{n}-5.08_1x0{n}_P5.08mm_Horizontal"
conn_pos = {}   # ref -> (strona, [pozycje padów], kierunek do wnętrza)
def place_side(side, refs, start, fixed):
    cur = start
    for ref in refs:
        c = [c for c in CONNECTORS if c[0] == ref][0]
        n = len(c[3])
        if side == "L":
            rot, pad1 = 270, (fixed, cur); step = (0, 1); inward = (1, 0)
        elif side == "R":
            rot = 90; pad1 = (fixed, cur + (n - 1) * PITCH); step = (0, -1); inward = (-1, 0)
        else:
            rot, pad1 = 0, (cur, fixed); step = (1, 0); inward = (0, -1)
        fp = load("TerminalBlock_Phoenix", FPN(n), ref, f"MKDS 1,5/{n}-5,08", *pad1, rot)
        pos = []
        for i, (pname, netname) in enumerate(c[3]):
            setnet(fp, i + 1, netname)
            pos.append((pad1[0] + step[0] * PITCH * i, pad1[1] + step[1] * PITCH * i))
        conn_pos[ref] = (side, pos, inward)
        cur += (n - 1) * PITCH + GAP

place_side("L", ["J1", "J2", "J3", "J4"], -29.5, -49.3)
place_side("R", ["J9", "J10", "J11", "J12", "J13", "J14"], -29.5, 49.3)
nb = sum((len(c[3]) - 1) * PITCH for c in CONNECTORS if c[2] == "B") + 3 * GAP
place_side("B", ["J5", "J6", "J7", "J8", "J15", "J16"], -51.0, 57.5)

# opisy na silk: nazwy pinów przy padzie, tytuł wzdłuż zewnętrznego brzegu
CEN = pcbnew.GR_TEXT_H_ALIGN_CENTER
for ref, title, side, pins in CONNECTORS:
    s_, pos, inward = conn_pos[ref]
    for (pname, netname), (px, py) in zip(pins, pos):
        if s_ == "L":
            text(pname, px + 2.1, py, 0, 0.8)
        elif s_ == "R":
            text(pname, px - 2.1, py, 0, 0.8, just=pcbnew.GR_TEXT_H_ALIGN_RIGHT)
        else:
            text(pname, px, py - 2.1, 90, 0.8, just=pcbnew.GR_TEXT_H_ALIGN_RIGHT)
    mx = sum(p[0] for p in pos) / len(pos); my = sum(p[1] for p in pos) / len(pos)
    if s_ == "L":
        text(f"{ref} {title}", -55.3, my, 90, 0.9, just=CEN)
    elif s_ == "R":
        text(f"{ref} {title}", 55.3, my, 90, 0.9, just=CEN)
    else:
        text(f"{ref} {title}", mx, 64.6, 0, 0.9, just=CEN)

# ---------- pasywy ----------
# do którego pinu złącza "należy" element i w którym slocie (0 = bliżej złącza)
def owner(netname):
    for ref, title, side, pins in CONNECTORS:
        for i, (pn, nn) in enumerate(pins):
            if nn == netname:
                return ref, i
    return None

slot_used = {}
FPR = ("Resistor_SMD", "R_0805_2012Metric")
FPC = ("Capacitor_SMD", "C_0805_2012Metric")
FPC8 = ("Capacitor_SMD", "C_0805_2012Metric")

# jawne przypisanie: ref -> (złącze, indeks pinu, slot, odsunięcie w rzędzie)
PLACE = {
    "R1": ("J1", 0, 0, 0), "R2": ("J1", 1, 0, 0),
    "R3": ("J5", 0, 0, 0), "R4": ("J5", 1, 0, 0),
    "R5": ("J3", 0, 0, 0), "C1": ("J3", 0, 1, 0),
    "R6": ("J4", 0, 0, 0), "C2": ("J4", 0, 1, 0),
    "R7": ("J7", 0, 0, 0), "C3": ("J7", 0, 1, 0),
    "R8": ("J8", 0, 0, 0), "C4": ("J8", 0, 1, 0),
    "R9": ("J9", 0, 0, 0), "R10": ("J10", 0, 0, 0),
    "R14": ("J11", 0, 0, 0), "C5": ("J11", 0, 1, 0), "R11": ("J11", 1, 0, 0),
    "R15": ("J12", 0, 0, 0), "C6": ("J12", 0, 1, 0), "R12": ("J12", 1, 0, 0),
    "R16": ("J13", 0, 0, 0), "C7": ("J13", 0, 1, 0), "R13": ("J13", 1, 0, 0),
    "R17": ("J14", 2, 0, 0), "R18": ("J14", 3, 0, 0),
        "R19": ("J15", 0, 0, 0), "R20": ("J15", 1, 0, 0),
    "R21": ("J16", 0, 0, 0), "R22": ("J16", 1, 0, 0), "R23": ("J16", 2, 0, 0),
}
D0, D1 = 8.0, 12.2
for ref, val, kind, n1, n2, desc in PASSIVES:
    if ref in PLACE:
        cref, idx, slot, _ = PLACE[ref]
        side, pos, inward = conn_pos[cref]
        px, py = pos[idx]
        d = (D0, D1)[slot]
        x, y = px + inward[0] * d, py + inward[1] * d
        rot = {"L": 0, "R": 180, "B": 90}[side]

    if ref in ("C8", "C9"):
        x, y, rot = -37.6, (8.6 if ref == "C8" else 12.0), 0
    lib, name = {"R": FPR, "C": FPC, "C8": FPC}[kind]
    fp = load(lib, name, ref, val, x, y, rot)
    setnet(fp, 1, n1)
    setnet(fp, 2, n2)
    if ref in DNP:
        fp.SetAttributes(fp.GetAttributes() | pcbnew.FP_EXCLUDE_FROM_BOM | pcbnew.FP_EXCLUDE_FROM_POS_FILES); fp.SetValue("DNP "+val)

# ---------- otwory montażowe ----------
for i, (x, y) in enumerate([(-52.8, -36.2), (52.8, -36.2), (-52.8, 36.0), (50.0, 63.0)]):
    load("MountingHole", "MountingHole_3.2mm_M3", f"H{i+1}", "M3", x, y)

# otwory pod dystanse Nucleo (pozycje z footprintu ST_NUCLEO-F303RE z biblioteki użytkownika)
for i, (x, y) in enumerate([(-24.13, -13.32), (24.13, -12.05), (8.89, 38.75)]):
    load("MountingHole", "MountingHole_3.2mm_M3", f"H{i+5}", "M3 dystans Nucleo", x, y)

# ---------- reguły ----------
ds = board.GetDesignSettings()
ds.SetCopperLayerCount(2)
ds.m_TrackMinWidth = mm(0.15)
ds.m_MinClearance = mm(0.2)
ds.m_ViasMinSize = mm(0.5)
ds.m_MinThroughDrill = mm(0.3)
ds.m_CopperEdgeClearance = mm(0.3)
nc = ds.m_NetSettings.m_DefaultNetClass
nc.SetClearance(mm(0.2)); nc.SetTrackWidth(mm(0.25))
nc.SetViaDiameter(mm(0.6)); nc.SetViaDrill(mm(0.3))

board.Save("/home/claude/pcb/nakladka_unrouted.kicad_pcb")
print("zapisano; sieci:", len(nets), "footprinty:", len(list(board.GetFootprints())))
