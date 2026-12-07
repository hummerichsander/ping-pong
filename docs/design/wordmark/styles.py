import math, bisect
from paths import sample, runs, drive, smash, covered, BALL, PATTERN
MAROON="#702729"
def modes_for(pts, rad):
    m=['n']*len(pts)
    for mode, idx in runs(pts, rad):
        for i in idx: m[i]=mode
    return m
def fade(pid):
    return (f'<linearGradient id="{pid}g" gradientUnits="userSpaceOnUse" x1="20" x2="190" y1="0" y2="0"><stop offset="0" stop-color="#fff" stop-opacity="0"></stop><stop offset="1" stop-color="#fff"></stop></linearGradient>'
            f'<mask id="{pid}k" maskUnits="userSpaceOnUse" x="-60" y="-200" width="1300" height="700"><rect x="-60" y="-200" width="1300" height="700" fill="url(#{pid}g)"></rect></mask>')
def at(pts, L, d):
    j=max(1,bisect.bisect_left(L,d)); f=(d-L[j-1])/(L[j]-L[j-1] or 1)
    return (pts[j-1][0]+f*(pts[j][0]-pts[j-1][0]), pts[j-1][1]+f*(pts[j][1]-pts[j-1][1])), j
def dotted(f, pid, r, sp, halo, ground):
    pts,L=sample(f); m=modes_for(pts, r+halo/2); out=[]
    d=sp/2
    while d < L[-1]-r:
        (x,y),j=at(pts,L,d)
        if m[j]!='u':
            st=f' stroke="{ground}" stroke-width="{halo}" paint-order="stroke"' if m[j]=='o' else ''
            out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}"{st}></circle>')
        d+=sp
    return '', f'<defs>{fade(pid)}</defs><g fill="{MAROON}" mask="url(#{pid}k)">{"".join(out)}</g>'
def polyline_runs(pts, m, skip='u'):
    res=[]; cur=None
    for i,(x,y) in enumerate(pts):
        if m[i]==skip: cur=None; continue
        if cur is None or cur[0]!=m[i]:
            cur=[m[i], i, []]; res.append(cur)
        cur[2].append((x,y))
    return res
def dpath(p): return "M"+" L".join(f"{x:.1f} {y:.1f}" for x,y in p[::3]+[p[-1]])
def dashed(f, pid, w, dash, gap, halo, ground):
    pts,L=sample(f); m=modes_for(pts, w/2+halo/2); out=[]
    for mode, i0, p in polyline_runs(pts, m):
        if len(p)<2: continue
        off=f'stroke-dasharray="{dash} {gap}" stroke-dashoffset="{-L[i0]:.1f}"'
        if mode=='o': out.append(f'<path d="{dpath(p)}" stroke="{ground}" stroke-width="{w+halo}" {off}></path>')
        out.append(f'<path d="{dpath(p)}" stroke="{MAROON}" stroke-width="{w}" {off}></path>')
    return '', f'<defs>{fade(pid)}</defs><g fill="none" stroke-linecap="butt" mask="url(#{pid}k)">{"".join(out)}</g>'
def streak(f, pid, w0, w1, halo, ground):
    pts,L=sample(f); m=modes_for(pts, w1/2+halo/2); tot=L[-1]; out_h=[]; out=[]
    step=6
    for i in range(0, len(pts)-step, step):
        mode=m[i]
        if mode=='u' or m[i+step]=='u': continue
        t=L[i]/tot; w=w0+(w1-w0)*t
        seg=f'x1="{pts[i][0]:.1f}" y1="{pts[i][1]:.1f}" x2="{pts[i+step][0]:.1f}" y2="{pts[i+step][1]:.1f}"'
        if mode=='o': out_h.append(f'<line {seg} stroke-width="{w+halo:.1f}"></line>')
        out.append(f'<line {seg} stroke-width="{w:.1f}"></line>')
    return '', (f'<defs>{fade(pid)}</defs><g mask="url(#{pid}k)" stroke-linecap="round"><g stroke="{ground}">{"".join(out_h)}</g>'
                f'<g stroke="{MAROON}">{"".join(out)}</g></g>')
def ghosts(f, pid, is_behind, sw=0):
    """Stroboscopic copies of the ball: halftone-filled, growing and fading in toward the O."""
    under=[]; over=[]
    n=5; dx=150
    defs=f'<pattern id="{pid}h" width="6.5" height="6.5" patternUnits="userSpaceOnUse"><circle cx="3.25" cy="3.25" r="2.3" fill="#702729"></circle></pattern>'
    for k in range(n,0,-1):
        x=BALL[0]-dx*k-20; y=f(x); r=26+(n-k)*6
        el=f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="url(#{pid}h)" opacity="{0.5+0.125*(n-k):.2f}"></circle>'
        (under if is_behind(x) else over).append(el)
    return f'<defs>{defs}</defs>'+"".join(under), f'<defs>{defs.replace(pid+"h", pid+"H")}</defs>'+"".join(over).replace(pid+"h", pid+"H")
def behind(x):  # copies near the T and inside the P's bowl sit behind the letters
    return 330 < x < 480 or 690 < x < 770
