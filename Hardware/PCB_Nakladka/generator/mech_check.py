import pcbnew, math, sys
b=pcbnew.LoadBoard(sys.argv[1]); t=pcbnew.ToMM; OX,OY=130,100
edge=b.GetBoardEdgesBoundingBox(); EX0,EY0,EX1,EY1=t(edge.GetX())-OX,t(edge.GetY())-OY,t(edge.GetRight())-OX,t(edge.GetBottom())-OY
print(f"płytka: {EX1-EX0:.1f} x {EY1-EY0:.1f} mm")
NUC=(-35.0,-41.25,35.0,41.25)
boxes={}
for f in b.GetFootprints():
    r=f.GetReference()
    cy=f.GetCourtyard(pcbnew.F_CrtYd)
    if cy.OutlineCount()==0: bb=f.GetBoundingBox(False,False)
    else: bb=cy.BBox()
    boxes[r]=(t(bb.GetX())-OX,t(bb.GetY())-OY,t(bb.GetRight())-OX,t(bb.GetBottom())-OY)
    # kierunek wejścia przewodu: lokalne (0,+4.6) -> global
    if r.startswith('J'):
        p0=f.GetPosition(); a=math.radians(f.GetOrientationDegrees())
        # KiCad: obrót CCW na ekranie z osią y w dół
        dx,dy=4.6*math.sin(a), 4.6*math.cos(a)
        ex,ey=t(p0.x)-OX+dx, t(p0.y)-OY+dy
        d={'L':ex-EX0,'R':EX1-ex,'B':EY1-ey}
        side=min(d,key=d.get)
        print(f"{r}: wejście przewodu w stronę krawędzi {side}, odległość czoła od krawędzi {d[side]:.1f} mm")
def ov(a,c): return a[0]<c[2] and c[0]<a[2] and a[1]<c[3] and c[1]<a[3]
for r,bx in boxes.items():
    if r=='U1': continue
    if ov(bx,NUC) and not r.startswith('H'): print("POD NUCLEO:",r,bx)
    if bx[0]<EX0 or bx[2]>EX1 or bx[1]<EY0 or bx[3]>EY1: print("POZA PŁYTKĄ:",r,[round(v,1) for v in bx])
ks=[k for k in boxes if k!='U1']
for i,a in enumerate(ks):
    for c in ks[i+1:]:
        if ov(boxes[a],boxes[c]): print("KOLIZJA courtyard:",a,c)
