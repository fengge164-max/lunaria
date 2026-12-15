"""Render the original Lunaria art plates. Requires NumPy and Pillow."""
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ASSETS = Path(__file__).resolve().parents[1] / 'assets'
ASSETS.mkdir(exist_ok=True)


def smooth_noise(rng, width, height, cell):
    grid = rng.integers(0, 256, (height // cell + 2, width // cell + 2), dtype=np.uint8)
    return np.asarray(Image.fromarray(grid).resize((width, height), Image.Resampling.BICUBIC), dtype=np.float32) / 255 - .5


def save_plate(rgb, rng, name, grain=1.7):
    height, width = rgb.shape[:2]
    texture = rng.normal(0, grain, (height, width, 1)).astype(np.float32)
    plate = Image.fromarray(np.uint8(np.clip(rgb + texture, 0, 255)))
    plate.save(ASSETS / (name + '.webp'), quality=90, method=6)
    small = plate.copy()
    small.thumbnail((960, 800), Image.Resampling.LANCZOS)
    small.save(ASSETS / (name + '-small.webp'), quality=84, method=6)


def gravity():
    # A projected particulate disk, its lensed rear arc and a thin photon ring.
    w, h = 1900, 1160
    rng = np.random.default_rng(803)
    yy, xx = np.mgrid[:h,:w].astype(np.float32)
    x0, y0 = (xx - w*.49)/206, (yy - h*.53)/206
    angle = -.235
    x = x0*np.cos(angle) + y0*np.sin(angle)
    y = -x0*np.sin(angle) + y0*np.cos(angle)
    radial = np.hypot(x,y)
    dust = smooth_noise(rng,w,h,140)*.48 + smooth_noise(rng,w,h,48)*.27 + smooth_noise(rng,w,h,12)*.13
    turbulence = (.4*smooth_noise(rng,w,h,64) + .16*smooth_noise(rng,w,h,20) + .06*smooth_noise(rng,w,h,6))
    col = np.zeros((h,w,3),np.float32) + [10,10,16]
    nebula = np.exp(-((y-.1*x)/1.55)**2 - ((x-.8)/3.1)**2)
    col += nebula[...,None]*(1+dust[...,None])*[28,19,34]
    mist = np.exp(-((y+.65+.16*np.sin(1.4*x))/.7)**2 - ((x+1)/2.8)**2)
    col += mist[...,None]*(.66+dust[...,None])*[26,12,19]
    for _ in range(1750):
        sx, sy = rng.integers(w), rng.integers(h)
        brightness = rng.exponential(15)+9
        col[sy,sx] += brightness
        if brightness>52 and 1<sx<w-2 and 1<sy<h-2:
            col[sy-1:sy+2,sx] += brightness*.16
            col[sy,sx-1:sx+2] += brightness*.16
    # Emission from the back of the disk folds up into an uneven glowing arc.
    rr = np.sqrt((x/1.04)**2 + ((y+.018)/1.02)**2)
    theta = np.arctan2(y,x)
    upper = np.clip(-y*3+.18,0,1)
    br = np.maximum(rr-.86,0)
    waves = 1 + .13*np.sin(br*138 + 1.6*np.sin(theta*5)+turbulence*6) + .1*np.sin(br*267+theta*13)
    warmth = np.clip(.48-.48*x+.32*upper,.05,1)
    tint = np.stack((.68+.32*warmth,.63-.12*warmth,.99-.58*warmth),-1)
    arc = np.exp(-((rr-1.035)/.235)**2)*(1.08+turbulence)*upper
    arc += .29*np.exp(-((rr-1.16)/.53)**2)*upper
    col += (155*arc*waves)[...,None]*tint
    hole = 1/(1+np.exp(np.clip((radial-.892)*82,-50,50)))
    col = col*(1-hole[...,None]) + np.array([4.7,3.5,9.5])*hole[...,None]
    ring = np.exp(-((rr-.908)/.017)**2) + .38*np.exp(-((rr-.918)/.074)**2)
    col += (139*ring*(.52+.48*upper))[...,None]*tint
    # Foreshortening and ordered spiral filaments build the bright foreground ribbon.
    ribbon_y = y - .125 - .048*np.tanh(x) - .043*np.cos(x*1.5)
    r = np.sqrt(x*x + (ribbon_y/.158)**2 + .015)
    phase = np.arctan2(ribbon_y/.158,x)
    flares = np.exp(-abs(ribbon_y)/(.065 + .032*abs(x))) * np.exp(-(abs(x)/3.0)**2)
    lines = .72 + .11*np.sin(r*108 - 4*phase + turbulence*9) + .09*np.sin(r*171+1.7*np.sin(phase*5)+turbulence*17) + .08*np.sin(r*48+phase*3)
    stream = np.exp(-((r-1.5)/1.22)**2) + .32*np.exp(-((r-2.6)/1.45)**2)
    foreground = 1/(1+np.exp(np.clip(-ribbon_y*28,-50,50)))
    show = (1-hole) + hole*foreground*np.exp(-abs(ribbon_y)*2.4)
    disc = (108*stream*lines*(1+turbulence)*show + 83*flares)
    heat = np.clip(.58 - .18*x,.09,.99)
    tint2 = np.stack((.72+.28*heat,.62+.04*heat,1.03-.52*heat),-1)
    col += disc[...,None]*tint2
    core = 68*np.exp(-(ribbon_y/(.035+.009*abs(x)))**2) * np.exp(-(x/2.7)**2)
    col += core[...,None]*[1,.85,.75]
    save_plate(col,rng,'gravity',1.65)


def field():
    w,h = 1500,950
    rng = np.random.default_rng(19)
    y,x = np.mgrid[:h,:w].astype(np.float32)
    xn,yn=x/w,y/h
    fog = smooth_noise(rng,w,h,90)*.55 + smooth_noise(rng,w,h,28)*.2
    sky = np.clip(yn*.85 + .3*np.exp(-((xn-.67)/.28)**2),0,1)
    col = np.array([62,78,104]) + sky[...,None]*[120,120,109] + fog[...,None]*12
    sun = np.hypot((xn-.72)*w,(yn-.36)*h)
    col += (np.exp(-(sun/86)**2)*28 + (sun<18)*38)[...,None]*[1,.93,.78]
    for i in range(8):
        # Successive ridges have a shared soft atmosphere but distinct silhouettes.
        line = .39+i*.069 + (.056+i*.002)*np.sin(xn*(5.1+i*.25)+i*1.74) + .035*np.sin(xn*(10+i)+i*2.2)
        line += .021*np.sin(xn*24+i*3.7) + .008*np.sin(xn*48+i*.4)
        dis = yn-line
        cover = np.clip(dis*h/3,0,1)
        lit = np.exp(-np.maximum(dis,0)*13)*(1+fog*.3)
        dist = i/7
        base = np.array([112,134,150])*(1-dist) + np.array([17,34,46])*dist
        ridge = base + lit[...,None]*[16,18,20] + fog[...,None]*6
        col = col*(1-cover[...,None]) + ridge*cover[...,None]
    save_plate(col,rng,'quiet-field',1.4)


def moonroom():
    w,h = 1440,1000
    rng = np.random.default_rng(45)
    y,x=np.mgrid[:h,:w].astype(np.float32)
    x,y=x/w,y/h
    texture = smooth_noise(rng,w,h,65)*.36 + smooth_noise(rng,w,h,8)*.5
    col = np.zeros((h,w,3),np.float32)
    wall = np.array([146,98,76]) + (.55+x-.55*y)[...,None]*[36,32,31]
    col[:] = wall
    # A sunlit doorway opening onto a series of deeply recessed arched portals.
    floor = y > .79-.09*x
    col[floor] = (np.array([213,170,135]) - (1-y[...,None])*[66,52,42])[floor]
    for i in range(4):
        center = .57 + .049*i
        radius = .255 - .039*i
        top = .115+.105*i
        ry=radius*w/h
        rel = (x-center)/radius
        inside=(abs(rel)<1)&(y>top+ry*(1-np.sqrt(np.maximum(0,1-rel*rel))))&(y<.79-.09*x-.015*i)
        side = np.clip((x-center+radius)/(radius*2),0,1)
        color = np.array([99,54,45])*(1-.17*i) + side[...,None]*[55,41,32]
        col[inside]=color[inside]
    sunlit = np.clip((y-.88+.48*x)*52,0,1)*np.clip((.99-.30*x-y)*52,0,1)
    col += (sunlit*floor)[...,None]*[49,39,27]
    col += texture[...,None]*17
    save_plate(col,rng,'moonroom',2)

if __name__ == '__main__':
    gravity(); field(); moonroom()
