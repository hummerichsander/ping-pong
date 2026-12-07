import math, json
from PIL import Image
K = 2.778
im = Image.open("itp-logo.png").convert("RGBA"); W,H = im.size; px = im.load()
def maroon(x, y):
    X, Y = int(round(x*K)), int(round(y*K))
    if not (0 <= X < W and 0 <= Y < H): return False
    r,g,b,a = px[X,Y]; return a > 128 and r > g + 40
def covered(x, y, rad):
    if maroon(x,y): return True
    return any(maroon(x+rad*math.cos(2*math.pi*i/12), y+rad*math.sin(2*math.pi*i/12)) for i in range(12))
BALL = (956.7, 192.7)
G = 0.0004            # "gravity": curvature of every arc, in 1/pt
BOUNCE_X = 777.9 - ((293.7-168.0)/0.0004)**0.5   # where the ball hits the table (the baseline), between I and T
APEX = (777.9, 168.0) # apex of the arc after the bounce: just past the P's bowl
def drive(x):
    """A real bounce: in from the left, bounce on the baseline, rise through T and P, fly into the O."""
    if x >= BOUNCE_X:
        return APEX[1] + G*(x-APEX[0])**2
    mirror = BOUNCE_X - (APEX[0]-BOUNCE_X)   # elastic bounce: the incoming arc mirrors the outgoing one
    return APEX[1] + G*(x-mirror)**2
def smash(x):  # straight line through the middle of the letters and the bottom of the P's hole
    x1, y1 = 20, 160
    return y1 + (185.0-y1)*(x-x1)/(BALL[0]-x1)
def sample(f, x_start=20, x_end=BALL[0], step=1.0):
    pts=[]; x=x_start
    while x <= x_end: pts.append((x, f(x))); x += step
    L=[0]
    for i in range(1,len(pts)): L.append(L[-1]+math.dist(pts[i-1],pts[i]))
    return pts, L
PATTERN = "ouou"   # I in front, T behind, P stem in front, P bowl behind
def zone(x):
    """In front of / behind, decided by which letter the path is crossing:
    I in front, T behind, P stem in front, P bowl behind."""
    if x < 260: return 'o'
    if x < 500: return 'u'
    if x < 664: return 'o'
    return 'u'
def runs(pts, rad):
    """Split the path into runs: ('n'|'o'|'u', [indices])."""
    out=[]
    for i,(x,y) in enumerate(pts):
        mode = zone(x) if covered(x,y,rad) else 'n'
        if out and out[-1][0]==mode: out[-1][1].append(i)
        else: out.append((mode,[i]))
    return out
def report(name, f):
    pts,L = sample(f); rs = runs(pts, 8)
    print(name, [(m, round(pts[r[0]][0]), round(pts[r[-1]][0])) for m,r in rs if m!='n'])
if __name__=="__main__":
    report("drive", drive); report("smash", smash)
