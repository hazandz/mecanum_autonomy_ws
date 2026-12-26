"""Đo ngoại tuyến sau bước, không truyền kết quả vào môi trường."""
from decimal import Decimal as D, localcontext


def classify(rows, goal, reason, bounds):
    with localcontext(prec=160):
        gx, gy = map(lambda x:D(str(x)), goal)
        need = D(".25")
        def distance(x,y):
            return ((x-gx)**2+(y-gy)**2).sqrt()
        def progress(start,x,y,d):
            return x-start[0]>=need and start[1]-d>=need

        rear = D(str(bounds[1]))+D(".23") if bounds else None
        minimum = min(row[-1] for row in rows)
        crossing = advanced = zone = joint = None
        returned = unsafe = False
        for t,(x0,y0),(x,y),f,hit,c in rows:
            unsafe |= hit or max(abs(x),abs(y))>=4
            d = distance(x,y)
            if zone is None and d<=D(".15"):
                zone = t
            if rear is not None and crossing is None and x>rear:
                crossing = (x,d,t)
            if crossing:
                returned |= x<=rear
                # Chỉ tick đầu toàn thân đã qua mới là mốc tính cả hai đại lượng.
                if advanced is None and progress(crossing,x,y,d):
                    advanced = t
                if advanced is not None and d<=D(".15") and joint is None:
                    joint = t
        clean = (advanced is not None and minimum>=D(".10") and not returned
                 and not unsafe and reason not in ("collision","OOB"))
        return dict(gap=float(minimum),zone=zone,pass_tick=crossing[2] if crossing else None,
                    advance_tick=advanced,returned=returned,clean=clean,
                    clean_zone=clean and joint is not None,goal=reason=="goal")

