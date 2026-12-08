import pcbnew,sys
b=pcbnew.LoadBoard(sys.argv[1]); mm=pcbnew.FromMM
for d in b.GetDrawings():
    if isinstance(d,pcbnew.PCB_TEXT) and d.GetLayer()==pcbnew.F_SilkS and abs(d.GetTextAngleDegrees()-90)<1:
        y=pcbnew.ToMM(d.GetPosition().y)-100
        if 54<y<56.5:
            p=d.GetPosition(); d.SetTextAngleDegrees(0); d.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_CENTER)
            d.SetPosition(pcbnew.VECTOR2I(p.x, pcbnew.FromMM(100+53.6)))
for f in b.GetFootprints():
    if f.GetReference()[0] in 'RC': f.Reference().SetTextSize(pcbnew.VECTOR2I(mm(0.8), mm(0.8)))
bb=b.GetBoardEdgesBoundingBox()
for lay in (pcbnew.F_Cu,pcbnew.B_Cu):
    z=pcbnew.ZONE(b); ls=pcbnew.LSET(); ls.AddLayer(lay); z.SetLayerSet(ls); z.SetNet(b.GetNetsByName()["GND"])
    z.SetMinThickness(mm(0.25)); z.SetLocalClearance(mm(0.3))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    x0,y0,x1,y1=[bb.GetX()+mm(0.3),bb.GetY()+mm(0.3),bb.GetRight()-mm(0.3),bb.GetBottom()-mm(0.3)]
    o=z.Outline(); o.NewOutline()
    for p in ((x0,y0),(x1,y0),(x1,y1),(x0,y1)): o.Append(int(p[0]),int(p[1]))
    b.Add(z)

# przelotki zszywające GND (siatka, tylko w wolnych miejscach)
import math
t=pcbnew.ToMM
GND=b.GetNetsByName()["GND"]
obst=[]
for f in b.GetFootprints():
    for p in f.Pads():
        r=p.GetBoundingBox(); hole = p.GetAttribute()==pcbnew.PAD_ATTRIB_NPTH
        c = 0.3+0.3+(0.6 if hole else 0)
        if p.GetNetname()=="GND" and not hole: c = 0.8   # odstęp otworów od padów GND
        obst.append((t(r.GetX()),t(r.GetY()),t(r.GetRight()),t(r.GetBottom()), c))
for tr in b.GetTracks():
    if tr.GetNetname()=="GND": continue
    if isinstance(tr,pcbnew.PCB_VIA):
        x,y=t(tr.GetPosition().x),t(tr.GetPosition().y); obst.append((x-0.3,y-0.3,x+0.3,y+0.3,0.3+0.3+0.05))
    else:
        obst.append(("seg",t(tr.GetStart().x),t(tr.GetStart().y),t(tr.GetEnd().x),t(tr.GetEnd().y),tr.GetWidth()/2e6+0.3+0.25+0.05))
def dseg(px,py,ax,ay,bx,by):
    dx,dy=bx-ax,by-ay; L=dx*dx+dy*dy
    u=0 if L==0 else max(0,min(1,((px-ax)*dx+(py-ay)*dy)/L))
    return math.hypot(px-(ax+u*dx),py-(ay+u*dy))
def free(x,y):
    for o in obst:
        if o[0]=="seg":
            if dseg(x,y,*o[1:5])<o[5]: return False
        else:
            xa,ya,xb,yb,c=o
            if xa-c<x<xb+c and ya-c<y<yb+c: return False
    return True
def addvia(x,y):
    v=pcbnew.PCB_VIA(b); v.SetPosition(pcbnew.VECTOR2I(mm(x),mm(y))); v.SetWidth(mm(0.6)); v.SetDrill(mm(0.3))
    v.SetViaType(pcbnew.VIATYPE_THROUGH); v.SetLayerPair(pcbnew.F_Cu,pcbnew.B_Cu); v.SetNet(GND); b.Add(v)
    obst.append((x-0.3,y-0.3,x+0.3,y+0.3,0.6))
# przelotka przy każdym padzie GND elementu SMD
smd_ok=0
for f in b.GetFootprints():
    for p in f.Pads():
        if p.GetNetname()!="GND" or p.GetAttribute()!=pcbnew.PAD_ATTRIB_SMD: continue
        px,py=t(p.GetPosition().x),t(p.GetPosition().y)
        done=False
        for r in (1.4,1.7,2.0,2.4):
            for k in range(16):
                a=k*math.pi/8; x,y=px+r*math.cos(a),py+r*math.sin(a)
                if free(x,y): addvia(x,y); done=True; break
            if done: break
        smd_ok+=done
        if not done: print("brak miejsca na przelotkę przy",f.GetReference(),p.GetNumber())
print("przelotki przy padach SMD:",smd_ok)
ex0,ey0,ex1,ey1=t(bb.GetX())+1.5,t(bb.GetY())+1.5,t(bb.GetRight())-1.5,t(bb.GetBottom())-1.5
n=0; y=ey0
while y<=ey1:
    x=ex0
    while x<=ex1:
        if free(x,y):
            v=pcbnew.PCB_VIA(b); v.SetPosition(pcbnew.VECTOR2I(mm(x),mm(y))); v.SetWidth(mm(0.6)); v.SetDrill(mm(0.3))
            v.SetViaType(pcbnew.VIATYPE_THROUGH); v.SetLayerPair(pcbnew.F_Cu,pcbnew.B_Cu); v.SetNet(GND); b.Add(v); n+=1
            obst.append((x-0.3,y-0.3,x+0.3,y+0.3,2.5))
        x+=7.5
    y+=7.5
print("przelotki GND:",n)
for f in b.GetFootprints():
    for p in f.Pads():
        if (f.GetReference()=="U1" or p.GetAttribute()==pcbnew.PAD_ATTRIB_SMD) and p.GetNetname()=="GND": p.SetZoneConnection(pcbnew.ZONE_CONNECTION_FULL)
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
b.Save(sys.argv[2])
