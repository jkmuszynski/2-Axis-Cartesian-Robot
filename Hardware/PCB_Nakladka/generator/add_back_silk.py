import pcbnew, sys
b=pcbnew.LoadBoard(sys.argv[1]); mm=pcbnew.FromMM
def txt(s,x,y,size,th):
    t=pcbnew.PCB_TEXT(b); t.SetText(s); t.SetLayer(pcbnew.B_SilkS); t.SetMirrored(True)
    t.SetPosition(pcbnew.VECTOR2I(mm(130+x),mm(100+y))); t.SetTextSize(pcbnew.VECTOR2I(mm(size),mm(size)))
    t.SetTextThickness(mm(th)); t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_CENTER); b.Add(t)
txt("Jakub Muszyński", 0, -31.0, 2.5, 0.35)
txt("JLCJLCJLCJLC", 0, -25.5, 1.0, 0.15)   # miejsce na numer zamówienia JLCPCB
b.Save(sys.argv[2])
