from styles import streak
from paths import drive
s=0.003465
LOGO_URL="/_blob/6e3ca773ae83d87022175f3cdee8eb0f"
VB=(13,0,960,380)
def svg(content):
    vx,vy,vw,vh=VB
    return (f'<svg aria-hidden="true" viewBox="{vx} {vy} {vw} {vh}" style="position: absolute; left: 0; top: {round((vy-42)*s,4)}em; width: {round(vw*s,4)}em; height: {round(vh*s,4)}em; overflow: visible">{content}</svg>')
def ball(fid, blur, sw, shade):
    sh=''; sd=''
    if shade:
        sh=(f'<pattern id="{fid}p" width="4" height="4" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r=".85" fill="#1b2433"></circle></pattern>'
            f'<mask id="{fid}m" maskUnits="userSpaceOnUse" x="0" y="0" width="70" height="70"><rect width="70" height="70" fill="#fff"></rect><circle cx="27" cy="26" r="34" fill="#000"></circle></mask>')
        sd=f'<circle cx="35" cy="35" r="35" fill="url(#{fid}p)" mask="url(#{fid}m)"></circle>'
    return (f'<span style="position: relative; display: inline-block; width: .7em; height: .7em; margin: 0 .03em 0 .01em"><svg aria-hidden="true" viewBox="0 0 70 70" style="position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible">'
            f'<defs><filter id="{fid}f" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="{blur}"></feGaussianBlur></filter>{sh}</defs>'
            f'<circle cx="49" cy="40" r="34" fill="#b4c8c2" filter="url(#{fid}f)"></circle><circle cx="35" cy="35" r="35" fill="#ff7a1a"></circle>{sd}'
            f'<circle cx="35" cy="35" r="{35-sw/2}" fill="none" stroke="#1b2433" stroke-width="{sw}"></circle></svg></span>')
def wm(pid, size, w0, w1, halo, ground, mark, ballargs, pad, tag='div', aria=True):
    u,o = streak(drive, pid, w0, w1, halo, ground)
    mx,my,rx,ry = mark
    o += f'<ellipse cx="{mx}" cy="{my}" rx="{rx}" ry="{ry}" fill="#702729"></ellipse>'
    a=' role="img" aria-label="ITP Open"' if aria else ''
    return (f'<{tag} class="wm"{a} style="font-size: {size}px; padding: {pad}">'
            f'<span style="position: relative; display: inline-block; width: 2.8em; height: .872em"><img src="{LOGO_URL}" alt="" style="position: absolute; left: 0; top: 0; width: 2.8em; height: 1.116em">{svg(o)}</span>'
            f'<span style="display: inline-block; width: .12em"></span>{ball(pid+"b", *ballargs)}<span class="pen soft">pen</span></{tag}>')
hero=f'''<section style="background: #fffdf8; border: 2px solid #1b2433; border-radius: 14px; padding: 24px 32px 28px; display: flex; flex-direction: column; gap: 8px">
<p style="margin: 0; font-family: 'JetBrains Mono', monospace; font-size: 13px; color: #3d4757">Bounce · tapering streak: in front of the I, bounce on the baseline, behind the T, in front of the P, through its hole, behind the bowl, into the O</p>
<div style="display: flex; justify-content: center">
{wm("hx",160,1,16,6,"#fffdf8",(217,297,22,6),(2.6,2.4,True),".1em .3em .15em .2em")}
</div>
</section>'''
h1=wm("hp",24,2,26,10,"#f4efe6",(217,298,40,12),(4,7,False),".1em .1em .15em .1em",tag='span',aria=False)
h2=wm("hd",24,2,26,10,"#f4efe6",(217,298,40,12),(3.5,6.5,False),".1em .1em .15em .1em",tag='span',aria=False)
t=open("template.html").read()
t=t.replace("{{B1}}\n\n{{B2}}",hero).replace("{{H21}}",h1).replace("{{H24}}",h2)
t=t.replace("Phone header · B2 at 21 px · ball shading dropped","Phone header · 24 px · thicker streak, flat ball")
t=t.replace("Desktop header · B2 at 24 px","Desktop header · 24 px")
t=t.replace("height: 1160px;","height: 720px;").replace('"height":1160}','"height":720}')
t=t.replace("Official ITP logo · “pen” sloped 33° like the logo · maroon #702729","Official ITP logo · “pen” sloped 33° · maroon #702729 · ball #ff7a1a")
assert "{{" not in t
open("/private/tmp/claude-501/s/599570681108/scratchpad/itp-open/project/Main.dc.html","w").write(t)
print(len(t))
