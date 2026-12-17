"""20 s before/after video (1920x1080) with original music from music.py. Pictures: pictures/before1..3.png, after1..3.png.

Edit PAGES below (opening card text is in the HTML), then run:  python render.py
"""
import base64
import io
import json
import subprocess
from pathlib import Path

import imageio_ffmpeg
import music
from PIL import Image
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
PAGES = ["Executive overview", "Carrier performance", "Customer voice"]
SCENE, FPS = 5, 30  # seconds per scene, frames per second

HTML = """<!DOCTYPE html><meta charset="utf-8"><style>
*{box-sizing:border-box;margin:0;padding:0}
body{width:1920px;height:1080px;overflow:hidden;font-family:"Segoe UI",sans-serif;color:#2B2D6E;
 background:linear-gradient(110deg,#FFF3EA,#F3EFF8)}
.s{position:absolute;inset:0;display:none}
.hero{background:radial-gradient(circle at 100% 0,#8a5513 0,transparent 34%),radial-gradient(circle at 0 100%,#8f7a14 0,transparent 40%),
 radial-gradient(circle at 24% 60%,#34376f 0,transparent 34%),linear-gradient(160deg,#141322,#191F38);color:#fff}
.grid{position:absolute;inset:0;background-image:linear-gradient(#ffffff0a 2px,transparent 2px),linear-gradient(90deg,#ffffff0a 2px,transparent 2px);background-size:96px 96px}
.tile{position:absolute;top:175px;width:270px;height:270px;border-radius:56px;background:linear-gradient(145deg,#1d1d22,#2b2b2c);border:3px solid #3b3a45;
 box-shadow:0 30px 70px #0008;display:flex;flex-direction:column;align-items:center;justify-content:center}
.wire{position:absolute;left:783px;top:306px;width:354px;height:8px;border-radius:4px;background:linear-gradient(90deg,#D97706,#F2C811,#D97706,#F2C811)}
.dot{position:absolute;top:289px;width:42px;height:42px;border-radius:50%;background:#fff;box-shadow:0 0 40px 14px #F2C81166}
.head{position:absolute;left:0;right:0;top:535px;text-align:center;font-size:132px;font-weight:700}
.head span{background:linear-gradient(90deg,#E3B40C,#C2740A);-webkit-background-clip:text;color:transparent}
.sub{position:absolute;left:0;right:0;top:760px;text-align:center;font:44px Consolas,monospace;letter-spacing:7px;color:#A9A8BC}
h2{position:absolute;left:0;right:0;top:38px;text-align:center;font-size:56px}
.chip{position:absolute;top:52px;padding:10px 30px;border-radius:40px;font-size:30px;font-weight:700;color:#fff}
.b{left:60px;background:#5F6680}.a{right:60px;background:#2B2D6E}
.frame{position:absolute;border-radius:20px;overflow:hidden;background:#fff;box-shadow:0 18px 50px #2B2D6E33}
.frame img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;object-position:left top}
.old{position:absolute;inset:0;background:#F5F5F5}
.line{position:absolute;width:8px;margin-left:-4px;background:#6B7AE0}
.knob{position:absolute;width:84px;height:84px;margin:-42px;border-radius:50%;background:#6B7AE0;color:#fff;
 font-size:40px;display:flex;align-items:center;justify-content:center;box-shadow:0 8px 24px #0005}
</style><div id="root"></div><script>
const D=__DATA__, N=D.pages.length+1;
const clamp=x=>x<0?0:x>1?1:x, ease=x=>{x=clamp(x);return x<.5?4*x*x*x:1-Math.pow(-2*x+2,3)/2};
// opening card: starburst and bar-chart tiles joined by a wire with a travelling dot
const rays=[[0,44],[33,34],[62,45],[95,30],[125,46],[160,33],[190,45],[222,31],[252,47],[285,35],[318,44]]
 .map(([a,l])=>`<line x1="0" y1="0" x2="${(l*Math.cos(a*Math.PI/180)).toFixed(1)}" y2="${(l*Math.sin(a*Math.PI/180)).toFixed(1)}"/>`).join('');
let h=`<div class="s hero"><div class="grid"></div>
<div class="tile" id="tl" style="left:490px"><svg width="180" height="180" viewBox="-50 -50 100 100"><g id="burst" stroke="#D97706" stroke-width="9" stroke-linecap="round">${rays}</g></svg></div>
<div class="wire"></div><div class="dot" id="dot"></div>
<div class="tile" id="tr" style="left:1160px"><svg width="150" height="150" viewBox="0 0 100 100" fill="#F2C811">
 <rect id="p0" x="6" y="56" width="26" height="40" rx="6"/><rect id="p1" x="37" y="30" width="26" height="66" rx="6"/><rect id="p2" x="68" y="4" width="26" height="92" rx="6"/></svg>
 <div style="font:700 28px Consolas,monospace;letter-spacing:3px;color:#F2C811;margin-top:8px">POWER BI</div></div>
<div class="head" id="head">Claude + <span>Power BI</span></div><div class="sub" id="sub">BUILD DASHBOARDS WITH AI</div></div>`;
D.pages.forEach((p,i)=>{
 const r=p.ratio, w=Math.min(1800,900*r), ht=w/r, x=(1920-w)/2, y=140+(900-ht)/2;
 p.box={x,y,w,ht};
 h+=`<div class="s"><span class="chip b" id="cb${i}">BEFORE</span><h2>${p.name}</h2><span class="chip a" id="ca${i}">AFTER</span>
 <div class="frame" id="f${i}" style="left:${x}px;top:${y}px;width:${w}px;height:${ht}px">
  <img src="${p.after}"><div class="old" id="o${i}"><img src="${p.before}"></div></div>
 <div class="line" id="l${i}" style="top:${y}px;height:${ht}px"></div><div class="knob" id="k${i}" style="top:${y+ht/2}px">&#8646;</div></div>`;
});
document.getElementById('root').innerHTML=h;
const $=id=>document.getElementById(id), S=[...document.querySelectorAll('.s')];
window.render=t=>{
 const n=Math.min(N-1,Math.floor(t/D.scene)), u=t-n*D.scene;
 S.forEach((s,j)=>s.style.display=j===n?'block':'none');
 S[n].style.opacity=Math.min(n?clamp(u/.35):1,clamp((D.scene-u-1/30)/.35));
 if(n===0){
  const k=(u%1.6)/1.6;$('dot').style.left=(783+354*ease(k)-21)+'px';
  $('burst').setAttribute('transform',`rotate(${u*12}) scale(${1+.04*Math.sin(u*4)})`);
  [0,1,2].forEach(j=>{const g=1-.18*Math.max(0,Math.sin(u*4-j*.9));$('p'+j).style.transformOrigin='0 96px';$('p'+j).style.transform=`scaleY(${g})`});
  $('tl').style.transform=`translateY(${7*Math.sin(u*2)}px)`;$('tr').style.transform=`translateY(${-7*Math.sin(u*2)}px)`;
  $('sub').style.opacity=.75+.25*Math.sin(u*2.5);return}
 const i=n-1,b=D.pages[i].box, m=ease((u-1.3)/2.2), pos=1-m;   // slider: 1 = all Before, 0 = all After
 $('o'+i).style.clipPath=`inset(0 ${(1-pos)*100}% 0 0)`;
 const x=b.x+b.w*pos, vis=Math.min(clamp((u-.7)/.4),clamp((4.1-u)/.4));
 for(const id of ['l'+i,'k'+i]){$(id).style.left=x+'px';$(id).style.opacity=vis}
 $('cb'+i).style.opacity=1-.7*m;$('ca'+i).style.opacity=.3+.7*m;
};
render(0);
</script>"""


def data_uri(path):
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()


def main():
    pages = []
    for n, name in enumerate(PAGES, 1):
        before, after = (HERE / "pictures" / f"{side}{n}.png" for side in ("before", "after"))
        width, height = Image.open(after).size
        pages.append({"name": name, "before": data_uri(before), "after": data_uri(after), "ratio": width / height})
    html = HTML.replace("__DATA__", json.dumps({"pages": pages, "scene": SCENE}))

    out = HERE / "how-claude-changes-my-power-bi-report.mp4"
    total = SCENE * (len(pages) + 1) * FPS
    ff = subprocess.Popen(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS),
         "-i", "-", "-i", str(music.make()), "-c:a", "aac", "-b:a", "192k", "-shortest", "-vf", "scale=in_range=full:out_range=tv,format=yuv420p", "-color_range", "tv",
         "-c:v", "libx264", "-crf", "17", "-movflags", "+faststart", str(out)],
        stdin=subprocess.PIPE)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_content(html, wait_until="load")
        assert not errors, errors
        for f in range(total):
            page.evaluate("t => render(t)", f / FPS)
            ff.stdin.write(page.screenshot(type="jpeg", quality=95))
        browser.close()
    ff.stdin.close()
    if ff.wait():
        raise RuntimeError("ffmpeg failed")
    print(out, imageio_ffmpeg.count_frames_and_secs(str(out)))


if __name__ == "__main__":
    main()
