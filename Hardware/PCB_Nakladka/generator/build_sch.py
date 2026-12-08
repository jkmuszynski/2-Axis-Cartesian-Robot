"""Schemat czytelny: Nucleo (CN7 po lewej, CN10 po prawej), przy każdej listwie jej kondycjonowanie."""
import re, uuid, math
from design import *

SYM = "/usr/share/kicad/symbols"
U = lambda: str(uuid.uuid4())

def grab(lib, name):
    t = open(f"{SYM}/{lib}.kicad_sym").read()
    i = t.index(f'(symbol "{name}"'); d = 0
    for j in range(i, len(t)):
        if t[j] == '(': d += 1
        elif t[j] == ')':
            d -= 1
            if d == 0: break
    return t[i:j + 1].replace(f'(symbol "{name}"', f'(symbol "{lib}:{name}"', 1)

def pins_of(blk):
    out = {}
    for m in re.finditer(r'\(pin \w+ \w+\s+\(at ([-\d.]+) ([-\d.]+) [-\d.]+\)\s+\(length [-\d.]+\)(?:\s+hide)?\s+\(name "[^"]*"[^)]*\)?[^(]*\(effects[^)]*\)+\s*\)\s*\(number "([^"]+)"', blk, re.S):
        out[m.group(3)] = (float(m.group(1)), float(m.group(2)))
    return out

# ---------- symbol Nucleo: lewa strona = CN7, prawa = CN10, kolejność jak na złączu ----------
def cn(num): return (num.split("_")[0], int(num.split("_")[1]))
rows = []
for net, pin in MCU_NETS.items(): rows.append((net, pin, MORPHO[pin]))
rows += [("+3V3", "+3V3", MORPHO["+3V3"]), ("GND", "GND", MORPHO["GND_A"]), ("GND", "GND", MORPHO["GND_B"])]
left = sorted([r for r in rows if r[2].startswith("CN7")], key=lambda r: cn(r[2])[1])
right = sorted([r for r in rows if r[2].startswith("CN10")], key=lambda r: cn(r[2])[1])
N = max(len(left), len(right))
P = 5.08
H = P * (N + 2)
nuc = (f'(symbol "Nakladka:NUCLEO_F303RE_morpho" (pin_names (offset 1.016)) (in_bom yes) (on_board yes)\n'
       f'(property "Reference" "U1" (at 0 {H/2+2.5:.2f} 0) (effects (font (size 1.27 1.27))))\n'
       f'(property "Value" "NUCLEO-F303RE" (at 0 {-H/2-2.5:.2f} 0) (effects (font (size 1.27 1.27))))\n'
       f'(property "Footprint" "Nakladka:Nucleo_Morpho_Sockets" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))\n'
       f'(property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))\n'
       f'(symbol "NUCLEO_F303RE_morpho_0_1" (rectangle (start -15.24 {H/2:.2f}) (end 15.24 {-H/2:.2f}) (stroke (width 0.254) (type default)) (fill (type background)))\n'
       f'(text "CN7" (at -10.16 {H/2-1.5:.2f} 0) (effects (font (size 1.524 1.524) bold)))\n'
       f'(text "CN10" (at 10.16 {H/2-1.5:.2f} 0) (effects (font (size 1.524 1.524) bold))))\n'
       f'(symbol "NUCLEO_F303RE_morpho_1_1"\n')
nucpin = {}
for side, lst in (("L", left), ("R", right)):
    for k, (net, pin, num) in enumerate(lst):
        y = H / 2 - P * (k + 2)
        x, a = (-20.32, 0) if side == "L" else (20.32, 180)
        nm = pin if pin not in ("GND", "+3V3") else pin
        nuc += (f'(pin passive line (at {x} {y:.2f} {a}) (length 5.08) (name "{nm}" (effects (font (size 1.016 1.016)))) '
                f'(number "{num}" (effects (font (size 1.016 1.016)))))\n')
        nucpin[num] = (x, y, side, net)
nuc += '))\n'

libs = {"Device:R": grab("Device", "R"), "Device:C": grab("Device", "C"),
        "power:GND": grab("power", "GND"), "power:+3V3": grab("power", "+3V3")}
for n in sorted({len(c[3]) for c in CONNECTORS}):
    libs[f"Connector:Screw_Terminal_01x{n:02d}"] = grab("Connector", f"Screw_Terminal_01x{n:02d}")
PIN = {k: pins_of(v) for k, v in libs.items()}

items = []
pwr = [0]
def tf(x, y, rot):  # obrót CCW w układzie symbolu (y w górę), zwraca przesunięcie ekranowe
    r = math.radians(rot); c, s = round(math.cos(r)), round(math.sin(r))
    return (x * c - y * s, -(x * s + y * c))

def inst(lib, ref, val, fp, x, y, rot=0, dnp=False, show_ref=True):
    if lib.startswith("Connector:"):
        rp, vp, rj = (x - 3.0, y - 4.0, "right"), (x - 3.0, y + 4.0, "right"), "right"
    elif rot in (90, 270):
        rp, vp, rj = (x, y - 3.2, ""), (x, y + 3.6, ""), ""
    else:
        rp, vp, rj = (x + 2.54, y - 1.27, "left"), (x + 2.54, y + 1.27, "left"), "left"
    items.append(
        f'(symbol (lib_id "{lib}") (at {x:.2f} {y:.2f} {rot}) (unit 1) (in_bom {"no" if dnp else "yes"}) (on_board yes) (dnp {"yes" if dnp else "no"}) (uuid {U()})\n'
        f'(property "Reference" "{ref}" (at {rp[0]:.2f} {rp[1]:.2f} 0) (effects (font (size 1.27 1.27)){(" (justify "+rj+")") if rj else ""}))\n'
        f'(property "Value" "{val}" (at {vp[0]:.2f} {vp[1]:.2f} 0) (effects (font (size 1.27 1.27)){(" (justify "+rj+")") if rj else ""}))\n'
        f'(property "Footprint" "{fp}" (at {x:.2f} {y:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
        f'(property "Datasheet" "" (at {x:.2f} {y:.2f} 0) (effects (font (size 1.27 1.27)) hide)))')
    if lib in PIN:
        return {p: (x + tf(px, py, rot)[0], y + tf(px, py, rot)[1]) for p, (px, py) in PIN[lib].items()}
    return {}

def wire(a, b):
    items.append(f'(wire (pts (xy {a[0]:.2f} {a[1]:.2f}) (xy {b[0]:.2f} {b[1]:.2f})) (stroke (width 0) (type default)) (uuid {U()}))')

def junction(p):
    items.append(f'(junction (at {p[0]:.2f} {p[1]:.2f}) (diameter 0) (color 0 0 0 0) (uuid {U()}))')

def label(name, x, y, side="R"):
    ang, j = (0, "left") if side == "R" else (180, "right")
    items.append(f'(label "{name}" (at {x:.2f} {y:.2f} {ang}) (effects (font (size 1.27 1.27)) (justify {j} bottom)) (uuid {U()}))')

def text(s, x, y, size=2.0, bold=False):
    items.append(f'(text "{s}" (at {x:.2f} {y:.2f} 0) (effects (font (size {size} {size}){" bold" if bold else ""}) (justify left bottom)) (uuid {U()}))')

def power(kind, x, y):
    """symbol GND (w dół) lub +3V3 (w górę); (x,y) = punkt przyłączenia."""
    pwr[0] += 1
    lib = "power:GND" if kind == "GND" else "power:+3V3"
    px, py = PIN[lib]["1"]
    items.append(
        f'(symbol (lib_id "{lib}") (at {x - px:.2f} {y + py:.2f} 0) (unit 1) (in_bom no) (on_board no) (dnp no) (uuid {U()})\n'
        f'(property "Reference" "#PWR0{pwr[0]:02d}" (at {x:.2f} {y:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
        f'(property "Value" "{kind}" (at {x + 2.54:.2f} {y:.2f} 0) (effects (font (size 1.27 1.27)) (justify left)))\n'
        f'(property "Footprint" "" (at {x:.2f} {y:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
        f'(property "Datasheet" "" (at {x:.2f} {y:.2f} 0) (effects (font (size 1.27 1.27)) hide)))')

PA = {p[0]: p for p in PASSIVES}
FP = {"R": "Resistor_SMD:R_0805_2012Metric", "C": "Capacitor_SMD:C_0805_2012Metric"}
def part(ref, x, y, rot):
    r, val, kind, n1, n2, d = PA[ref]
    k = "C" if kind in ("C", "C8") else "R"
    return inst(f"Device:{k}", ref, val, FP[k], x, y, rot, dnp=ref in DNP)

# ---------- Nucleo w środku ----------
CX, CY = 297.0, 150.0
inst("Nakladka:NUCLEO_F303RE_morpho", "U1", "NUCLEO-F303RE", "Nakladka:Nucleo_Morpho_Sockets", CX, CY)
text("NUCLEO-F303RE - wpinana w żeńskie gniazda 2x19 (CN7 / CN10), do wyjęcia", CX - 60, CY - H / 2 - 12, 2.5, True)
for num, (x, y, side, net) in nucpin.items():
    px, py = CX + x, CY - y
    if net in ("GND", "+3V3"):
        off = 20.32 if net == "GND" else 7.62
        e = (px + (-off if side == "L" else off), py)
        wire((px, py), e)
        power("GND" if net == "GND" else "+3V3", e[0], e[1])
        continue
    e = (px + (-12.7 if side == "L" else 12.7), py)
    wire((px, py), e)
    label(net, e[0], e[1], "L" if side == "L" else "R")

# ---------- szablony kanałów ----------
def term(ref, title, pins, x, y):
    n = len(pins)
    lib = f"Connector:Screw_Terminal_01x{n:02d}"
    m = inst(lib, ref, f"MKDS 1,5/{n}-5,08 (listwa śrubowa)", f"TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-{n}-5.08_1x0{n}_P5.08mm_Horizontal", x, y, 180)
    text(f"{ref}  {title}", x - 20, y - 2.54 * n / 2 - 6, 2.2, True)
    return m

def pullup(refR, node, up=12.7):
    """R od węzła (x,y) w górę do +3V3."""
    x, y = node
    m = part(refR, x, y - 3.81 - 0 + 0, 0)  # środek R tak, by pin2 (dół) = węzeł
    # pin1 (góra) = (x, y-7.62), pin2 (dół)=(x, y)... ustawiamy środek 3.81 nad węzłem
    return m

def vpart(ref, x, y_top, flip=False):
    """Część pionowa z górnym pinem w (x,y_top); zwraca (pin_gora, pin_dol). flip: pin 1 na dole."""
    m = part(ref, x, y_top + 3.81, 180 if flip else 0)
    return (m["2"], m["1"]) if flip else (m["1"], m["2"])

def hpart(ref, x_left, y, pin1_left=True):
    """Część pozioma: lewy pin w (x_left,y)."""
    m = part(ref, x_left + 3.81, y, 90 if pin1_left else 270)
    pts = sorted(m.values())
    return pts[0], pts[1]

def chan_pullup(ref_term_pin, net, refR, x, y, note=None):
    """Zacisk -> węzeł -> R do +3V3 (wejście kolektor otwarty)."""
    wire((x, y), (x + 5.08, y)); junction((x + 5.08, y))
    label(net, x + 5.08, y, "R") if False else None
    top, bot = vpart(refR, x + 5.08, y - 12.7)
    power("+3V3", top[0], top[1])
    wire(bot, (x + 5.08, y))
    label(net, x + 7.62, y, "R")
    wire((x + 5.08, y), (x + 7.62, y))
    if note: text(note, x + 20, y + 1.5, 1.5)

# ---------- układ bloków ----------
LBX, RBX = 55.0, 470.0   # kolumny lewa / prawa
def block_left(ref, y0):
    c = [c for c in CONNECTORS if c[0] == ref][0]
    _, title, side, pins = c
    n = len(pins)
    tx, ty = LBX, y0 + 2.54 * (n - 1) / 2
    m = term(ref, title, pins, tx, ty)
    return c, m

def draw_group(connectors, x0, y0, left=True):
    y = y0
    for ref in connectors:
        c = [c for c in CONNECTORS if c[0] == ref][0]
        _, title, side, pins = c
        n = len(pins)
        tx = x0
        m = term(ref, title, pins, tx, y + 8)
        cy = y + 22
        for i, (pname, net) in enumerate(pins):
            pin = m[str(i + 1)]
            # wyprowadzenie z zacisku do etykiety nazwy sieci po stronie zacisku
            e = (pin[0] + (30.48 if net == "GND" else 7.62), pin[1])
            wire(pin, e)
            if net in ("GND",):
                power("GND", e[0], e[1])
            elif net == "+3V3":
                wire(e, (e[0], e[1] + 10.16)); power("+3V3", e[0], e[1] + 10.16)
            else:
                label(net, e[0], e[1], "R")
        # kondycjonowanie: osobne wiersze
        for i, (pname, net) in enumerate(pins):
            if net in ("GND", "+3V3"): continue
            rx = x0 + 55
            ry = cy + i * 0
            cy = draw_channel(ref, i, pname, net, rx, cy)
        y = cy + 6
    return y

def draw_channel(ref, i, pname, net, x, y):
    """Rysuje kondycjonowanie dla sieci `net` złącza `ref` począwszy od (x,y); zwraca nowe y."""
    # znajdź pasywa dotykające sieci
    rel = [p for p in PASSIVES if net in (p[3], p[4])]
    in_net = net
    if net.endswith("_OUT") or net.endswith("_IN"):
        pass
    # --- wejścia z rezystorem szeregowym ---
    series = [p for p in PASSIVES if p[2] == "R" and net in (p[3], p[4]) and {p[3], p[4]} - {net} and ({p[3], p[4]} - {net}).pop() not in ("+3V3", "GND")]
    pull = [p for p in PASSIVES if p[3] == net and p[4] == "+3V3" and p[2] == "R"]
    if series:
        sr = series[0]
        out_net = (({sr[3], sr[4]}) - {net}).pop()
        # etykieta wejścia
        wire((x - 7.62, y), (x, y))
        label(net, x - 7.62, y, "L")
        node_in = (x, y)
        cur = node_in
        if pull:
            junction(cur)
            top, bot = vpart(pull[0][0], cur[0], cur[1] - 12.7, True)
            power("+3V3", top[0], top[1]); wire(bot, cur)
        l, r = hpart(sr[0], cur[0] + 2.54, y, sr[3] == net)
        wire(cur, l)
        node_out = (r[0] + 2.54, y)
        wire(r, node_out); junction(node_out)
        wire(node_out, (node_out[0] + 7.62, y)); label(out_net, node_out[0] + 7.62, y, "R")
        caps = [p for p in PASSIVES if p[2] in ("C",) and p[3] == out_net and p[4] == "GND"]
        if caps:
            top, bot = vpart(caps[0][0], node_out[0], y)
            wire(node_out, top); power("GND", bot[0], bot[1])
        return y + (28 if pull else 20)
    # --- pull-up bez szeregowego ---
    if pull:
        wire((x - 7.62, y), (x, y)); label(net, x - 7.62, y, "L")
        junction((x, y))
        top, bot = vpart(pull[0][0], x, y - 12.7, True)
        power("+3V3", top[0], top[1]); wire(bot, (x, y))
        wire((x, y), (x + 7.62, y)); label(net, x + 7.62, y, "R")
        return y + 24
    # --- sama etykieta (INT, LED, SCL/SDA bez rezystora) ---
    return y + 0

# Lewa kolumna (oś X), prawa kolumna (serwa, czujniki, TCS), dół (oś Y)
yL = draw_group(["J1", "J2", "J3", "J4"], 25, 30)
yR = draw_group(["J9", "J10", "J11", "J12", "J13", "J14"], 420, 30)
yB = draw_group(["J5", "J6"], 25, 250)
yB2 = draw_group(["J7", "J8"], 150, 250)
yB3 = draw_group(["J15", "J16"], 275, 250)
# blokowanie 3V3 (C8, C9)
for k, ref in enumerate(("C8", "C9")):
    x = 170 + k * 25
    top, bot = vpart(ref, x, 360)
    power("+3V3", top[0], top[1]); power("GND", bot[0], bot[1])
text("Blokowanie 3V3 (przy pinie +3V3 Nucleo)", 160, 350, 2.2, True)
text("OŚ X (lewa strona płytki)", 25, 24, 3, True)
text("SERWA / CZUJNIKI / TCS34725 (prawa strona)", 420, 24, 3, True)
text("OŚ Y, ENKODER 3, ZAPASOWE I/O (dół płytki)", 25, 243, 3, True)

out = ['(kicad_sch (version 20230121) (generator build_sch)', f'(uuid {U()})', '(paper "A2")', '(lib_symbols']
out += list(libs.values()) + [nuc, ')'] + items + [')']
open("nakladka.kicad_sch", "w").write("\n".join(out))
print("elementów:", len(items), "wys:", yL, yR, yB)
