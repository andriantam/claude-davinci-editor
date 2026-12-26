"""The 3D map, run inside Blender by map.py: blender -b --factory-startup -P scene.py -- --data DIR --out DIR --frames 0,120 | --range 0 780 [--scale .5] [--step 2]"""
import bpy, sys, json, math, time, argparse, numpy as np
from mathutils import Vector, Matrix
from mathutils.geometry import tessellate_polygon
from pathlib import Path
a=argparse.ArgumentParser(); a.add_argument("--data",required=True); a.add_argument("--frames"); a.add_argument("--range",nargs=2,type=int); a.add_argument("--scale",type=float,default=1); a.add_argument("--step",type=int,default=1); a.add_argument("--out",required=True); a.add_argument("--samples",type=int,default=24); a=a.parse_args(sys.argv[sys.argv.index("--")+1:])
H=Path(a.data); M=json.load(open(H/"map.json")); J=json.load(open(H/"path.json")); W_,H_=J["size"]; OUT=max(J["zoom"]); rng=np.random.default_rng(4)
import warnings; warnings.filterwarnings('ignore',category=DeprecationWarning); bpy.ops.wm.read_factory_settings(use_empty=True); sc=bpy.context.scene; HAZE=(.80,.88,.95)
def lin(h): c=[int(h[i:i+2],16)/255 for i in(1,3,5)]; return [x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in c]+[1]
def mat(name,col,rough=.85,emit=0,haze=True,windows=False):
    m=bpy.data.materials.new(name); m.use_nodes=True; n,l=m.node_tree.nodes,m.node_tree.links; b=n["Principled BSDF"]; b.inputs["Base Color"].default_value=lin(col); b.inputs["Roughness"].default_value=rough
    if emit: b.inputs["Emission Color"].default_value=lin(col); b.inputs["Emission Strength"].default_value=emit
    if windows:                                        # floor bands and window bays, by real height and position
        geo=n.new("ShaderNodeNewGeometry"); sp=n.new("ShaderNodeSeparateXYZ"); l.new(geo.outputs["Position"],sp.inputs[0]); nz=n.new("ShaderNodeSeparateXYZ"); l.new(geo.outputs["Normal"],nz.inputs[0])
        def mth(op,x,y=None):
            k=n.new("ShaderNodeMath"); k.operation=op
            for i,v in enumerate((x,y)):
                if v is None: continue
                if isinstance(v,(int,float)): k.inputs[i].default_value=v
                else: l.new(v,k.inputs[i])
            return k.outputs[0]
        fl=mth("GREATER_THAN",mth("FRACT",mth("MULTIPLY",sp.outputs[2],windows[0])),.42); ax=mth("ABSOLUTE",nz.outputs[0]); ay=mth("ABSOLUTE",nz.outputs[1]); u=mth("ADD",mth("MULTIPLY",sp.outputs[0],ay),mth("MULTIPLY",sp.outputs[1],ax))
        bay=mth("GREATER_THAN",mth("FRACT",mth("MULTIPLY",u,windows[1])),.3); side=mth("LESS_THAN",mth("ABSOLUTE",nz.outputs[2]),.5); k=mth("MULTIPLY",mth("MULTIPLY",fl,bay),side)
        mx=n.new("ShaderNodeMix"); mx.data_type="RGBA"; mx.inputs[6].default_value=lin(col); mx.inputs[7].default_value=lin(windows[2]); l.new(k,mx.inputs[0]); l.new(mx.outputs[2],b.inputs["Base Color"])
    if haze:                                           # distance fades to sky, so the map has no edge
        cam=n.new("ShaderNodeCameraData"); r=n.new("ShaderNodeMapRange"); r.inputs[1].default_value=.0; r.inputs[2].default_value=1; r.name="hz"; r.interpolation_type="SMOOTHSTEP"; l.new(cam.outputs["View Distance"],r.inputs[0]); r.inputs[4].default_value=.97
        e=n.new("ShaderNodeEmission"); e.inputs[0].default_value=(*HAZE,1); x=n.new("ShaderNodeMixShader"); l.new(r.outputs[0],x.inputs[0]); l.new(b.outputs[0],x.inputs[1]); l.new(e.outputs[0],x.inputs[2]); l.new(x.outputs[0],n["Material Output"].inputs[0])
    return m
def obj(name,v,f,m,smooth=False):
    me=bpy.data.meshes.new(name); me.from_pydata(v if isinstance(v,list) else v.tolist(),[],f if isinstance(f,list) else f.tolist()); me.materials.append(m); me.update()
    if smooth: me.shade_smooth()
    o=bpy.data.objects.new(name,me); sc.collection.objects.link(o); return o
def strip(p,w,z,cap=True):
    """Road ribbon with mitred joints and round ends. w and z in units of 100 m."""
    p=np.array(p,float); keep=np.r_[True,np.hypot(*np.diff(p,axis=0).T)>1e-5]; z=np.broadcast_to(z,(len(p),))[keep]; p=p[keep]
    if len(p)<2: return None
    d=np.diff(p,axis=0); d/=np.hypot(*d.T)[:,None]; n=np.c_[-d[:,1],d[:,0]]; m=np.vstack([n[:1],n[:-1]+n[1:],n[-1:]]); m/=np.maximum(np.hypot(*m.T),.3)[:,None]; k=np.r_[1,1/np.clip((m[1:-1]*n[1:]).sum(1),.5,1),1][:,None] if len(p)>2 else 1
    L=p+m*k*w/2; R=p-m*k*w/2; v=np.vstack([np.c_[L,z],np.c_[R,z]]); q=len(p); f=[[i,i+q,i+q+1,i+1] for i in range(q-1)]
    if cap:
        for c,dirv,zz in((p[0],-d[0],z[0]),(p[-1],d[-1],z[-1])):
            t0=math.atan2(dirv[1],dirv[0]); t=np.linspace(-math.pi/2,math.pi/2,7)+t0; b=len(v); v=np.vstack([v,np.c_[c[0]+np.cos(t)*w/2,c[1]+np.sin(t)*w/2,np.full(7,zz)]]); f.append(list(range(b,b+7)))
    return v,f
def join(parts):
    V,F,o=[],[],0
    for p in parts:
        if p is None: continue
        V.append(np.asarray(p[0])); F+=[[i+o for i in q] for q in p[1]]; o+=len(p[0])
    return np.vstack(V),F
def poly(c,z):
    c=[(x,y) for i,(x,y) in enumerate(c) if i==0 or (x,y)!=tuple(c[i-1])]; c=c[:-1] if c[0]==c[-1] else c
    if len(c)<3: return None
    ar=sum(c[i][0]*c[(i+1)%len(c)][1]-c[(i+1)%len(c)][0]*c[i][1] for i in range(len(c))); c=c if ar>0 else c[::-1]
    t=tessellate_polygon([[Vector((x,y,0)) for x,y in c]]); return np.array([(x,y,z) for x,y in c]),[list(q) if (c[q[1]][0]-c[q[0]][0])*(c[q[2]][1]-c[q[0]][1])-(c[q[1]][1]-c[q[0]][1])*(c[q[2]][0]-c[q[0]][0])>0 else list(q)[::-1] for q in t]
def prism(c,h,z=0):
    top=poly(c,z+h)
    if top is None: return None
    n=len(top[0]); v=np.vstack([top[0],top[0]*[1,1,0]+[0,0,z]]); return v,top[1]+[[i,i+n,(i+1)%n+n,(i+1)%n] for i in range(n)]
def box(cx,cy,w,d,h,z=0,rot=0):
    c,s=math.cos(rot),math.sin(rot); return prism([(cx+x*c-y*s,cy+x*s+y*c) for x,y in((-w/2,-d/2),(w/2,-d/2),(w/2,d/2),(-w/2,d/2))],h,z)
t0=time.time()
# --- ground
ZS=dict(town=.004,work=.004,grass=.008,wood=.012,water=.016,apron=.020)
obj("land",[(-6000,-6000,0),(6000,-6000,0),(6000,6000,0),(-6000,6000,0)],[(0,1,2,3)],mat("land","#D3DDB9"))
for k,c in dict(town="#E3DDCB",work="#D9D5CC",grass="#B7D48C",wood="#86B56C",water="#5FB4E0",apron="#BFC5CD").items():
    p=[poly(r,ZS[k]) for r in M["area"][k]]; p=[x for x in p if x]
    if p: obj(k,*join(p),mat(k,c,.25 if k=="water" else .9))
# --- roads: casing under fill, bigger roads above smaller
R=dict(river=("#5FB4E0",None,.017),tiny=("#F7F5F0",None,.024),small=("#FFFFFF",None,.028),mid=("#FFFFFF","#CFCBC2",.034),main=("#FFFFFF","#BDB9B0",.042),fast=("#FFD98A","#D9A94A",.052))
def zs(r,base):
    n=len(r["p"])
    if not r["z"]: return base
    return base+.075*r["z"]                            # bridges sit at their real order over other roads
for k,(c,cc,z) in R.items():
    rs=[r for r in M["roads"] if r["c"]==k and len(r["p"])>1]
    if not rs: continue
    if cc: obj(k+"_case",*join([strip(r["p"],(r["w"]+7)/100,zs(r,z)-.004) for r in rs]),mat(k+"_case",cc))
    obj(k,*join([strip(r["p"],r["w"]/100,zs(r,z)) for r in rs]),mat(k,c))
pil=[]
for up,z in((True,.16),(False,.03)):
    rs=[r for r in M["rail"] if r["up"]==up]
    if rs: obj("rail",*join([strip(r["p"],.09,z) for r in rs]),mat("rail","#8E9AAF"))
for r in M["rail"]:
    if not r["up"]: continue
    p=np.array(r["p"]); s=np.r_[0,np.cumsum(np.hypot(*np.diff(p,axis=0).T))]
    for q in np.arange(.2,s[-1],.5): pil.append(box(np.interp(q,s,p[:,0]),np.interp(q,s,p[:,1]),.03,.03,.155))
if pil: obj("piers",*join(pil),mat("piers","#C9CEDA"))
SITE,TERM=np.array(J["site"]),np.array(J["goal"]); rw=[r for r in M["runway"] if r["k"]=="runway"]; tx=[r for r in M["runway"] if r["k"]!="runway"]; FLY=None
if tx: obj("taxi",*join([strip(r["p"],.23,.024) for r in tx]),mat("taxi","#B9BFC8"))
if rw:
    obj("runway",*join([strip(r["p"],.45,.030,False) for r in rw]),mat("runway","#5B6470")); D_=[]
    for r in rw:
        e0,e1=np.array(r["p"][0]),np.array(r["p"][-1]); LR=np.hypot(*(e1-e0))
        if LR<4: continue
        u=(e1-e0)/LR; D_+=[strip([e0+u*s,e0+u*(s+.35)],.04,.034,False) for s in np.arange(1,LR-1,.7)]; near_=np.hypot(*((e0+e1)/2-TERM))
        if J["airport"] and near_<45 and (FLY is None or near_<FLY[3]): FLY=(e0,e1,LR,near_)
    if D_: obj("dashes",*join(D_),mat("dash","#FFFFFF"))
# --- buildings. The site itself is kept clear for the project
lo,hi,te=[],[],[]
for b in M["b"]:
    c=np.mean(b["p"],0)
    if J["floors"] and np.hypot(*(c-SITE))<.55: continue
    (te if b["t"] else hi if b["h"]>.3 else lo).append(prism([tuple(x) for x in b["p"]],b["h"]*1.25))
if lo: obj("low",*join(lo),mat("low","#FBF8F2"))
if hi: obj("high",*join(hi),mat("high","#FFFFFF",windows=(24,18,"#C6D3DE")))
if te: obj("terminal",*join(te),mat("terminal",J["building"],.4))
# --- trees, only where the map says woodland or park, never on the route or a road
def inside(pts,c):
    c=np.array(c); x,y=pts.T; r=np.zeros(len(pts),bool); j=np.roll(np.arange(len(c)),1)
    for (x1,y1),(x2,y2) in zip(c,c[j]): 
        if y1!=y2: r^=((y1>y)!=(y2>y))&(x<(x2-x1)*(y-y1)/(y2-y1)+x1)
    return r
al=np.array(J["route"]); LO=al.min(0)-45; HI=al.max(0)+45; NX,NY=(np.ceil((HI-LO)*10)).astype(int)+1; near=np.zeros((NY,NX),bool)      # 10 m cells touched by a road or building
def mark(p,rad=0):
    p=np.array(p,float); s=np.r_[0,np.cumsum(np.hypot(*np.diff(p,axis=0).T))]; q=np.arange(0,s[-1]+.05,.05); i=((np.interp(q,s,p[:,0])-LO[0])*10).astype(int); j=((np.interp(q,s,p[:,1])-LO[1])*10).astype(int)
    for dx in range(-rad,rad+1):
        for dy in range(-rad,rad+1): near[np.clip(j+dy,0,NY-1),np.clip(i+dx,0,NX-1)]=True
for r in [r for r in M["roads"] if len(r["p"])>1]: mark(r["p"],1 if r["w"]>9 else 0)
for r in M["rail"]: mark(r["p"],1)
for b in M["b"]: mark(b["p"]+b["p"][:1])
pts=[]
for k,den in(("wood",55),("grass",7)):
    for c in M["area"][k]:
        c=np.array(c); lo_,hi_=np.maximum(c.min(0),LO),np.minimum(c.max(0),HI); n=0 if (hi_<=lo_).any() else int(np.prod(hi_-lo_)*den)
        if n<1: continue
        q=rng.uniform(lo_,hi_,(min(n,60000),2)); q=q[inside(q,c)]; q=q[~near[((q[:,1]-LO[1])*10).astype(int),((q[:,0]-LO[0])*10).astype(int)]]; pts.append(q)
q=np.vstack(pts) if pts else np.zeros((0,2)); q=q[np.hypot(*(q-SITE).T)>.7]
if len(q)>34000: q=q[np.argsort(np.min([np.hypot(*(q-p).T) for p in al[::max(1,len(al)//40)]],0)*rng.uniform(.6,1.6,len(q)))[:34000]]      # the trees nearest the route are the ones seen
if len(q)>4:
    import bmesh; bm=bmesh.new(); bmesh.ops.create_icosphere(bm,subdivisions=1,radius=1); iv=np.array([v.co for v in bm.verts]); fi=np.array([[v.index for v in f.verts] for f in bm.faces]); bm.free()
    sz=rng.uniform(.045,.085,len(q)); V=(iv[None]*np.c_[sz,sz,sz*1.25][:,None]+np.c_[q,sz*1.1][:,None]).reshape(-1,3); F=(fi[None]+np.arange(len(q))[:,None,None]*len(iv)).reshape(-1,3); half=len(q)//2*len(fi)
    obj("trees",V,F[:half],mat("tree1","#6FA95A"),True); obj("trees2",V,F[half:],mat("tree2","#86BC6B"),True)
# --- the project: an illustrative tower on the real site, taller than life so it reads from the air. No floors given, no tower
BRAND=J["building"] if J["building"]!="#19B5E8" else "#0E7FC2"; hero=bpy.data.objects.new("hero",None); sc.collection.objects.link(hero); fl=J["floors"]; HT=.42+max(.25,fl*.06) if fl else .3
if fl:
    tw=HT-.42
    for nm,ps,m in(("podium",[box(0,0,.72,.55,.42)],mat("podium","#F4EFE6",windows=(18,9,"#9DB6C6"))),("tower",[box(-.04,0,.50,.26,tw,.42)],mat("tower","#FFFFFF",.4,windows=(17,16,"#3F88B5"))),("crown",[box(-.04,0,.54,.30,.05,HT),box(-.04,0,.30,.16,.10,HT+.05)],mat("crown",BRAND,.4)),("deck",[box(0,0,.76,.59,.03,.42)],mat("deck","#8CC56B"))):
        o=obj(nm,*join(ps),m); o.parent=hero
hero.location=(*SITE,.02); hero.rotation_euler=(0,0,math.radians(J["turn_deg"]))
def ring(r,w,z,n=72): t=np.linspace(0,2*math.pi,n,endpoint=False); v=np.vstack([np.c_[np.cos(t)*(r-w),np.sin(t)*(r-w),np.full(n,z)],np.c_[np.cos(t)*r,np.sin(t)*r,np.full(n,z)]]); return v,[[i,i+n,(i+1)%n+n,(i+1)%n] for i in range(n)]
ROUTE=J["accent"]; mr=mat("route",ROUTE,.5,.55); mrc=mat("routecase","#FFFFFF",.5,.35)
pulse=obj("pulse",*ring(1,.09,.09),mr); pulse2=obj("pulse2",*ring(1,.09,.09),mr)
# --- car
car=bpy.data.objects.new("car",None); sc.collection.objects.link(car); body=mat("body","#E3211C",.25); glass=mat("glass","#1C2733",.1); tyre=mat("tyre","#15181C")
def shell(sections,m):                                 # rounded car body from cross sections (x, half width, bottom, top)
    v,f=[],[]; 
    for x,w,b,t in sections: v+=[(x,-w,b),(x,-w,t*.72+b*.28),(x,-w*.82,t),(x,w*.82,t),(x,w,t*.72+b*.28),(x,w,b)]
    n=len(sections)
    for i in range(n-1): f+=[[i*6+j,i*6+(j+1)%6,(i+1)*6+(j+1)%6,(i+1)*6+j] for j in range(6)]
    f+=[list(range(6)),[ (n-1)*6+j for j in range(5,-1,-1)]]; return obj("p",v,f,m)
for o in(shell([(-.23,.085,.03,.105),(-.215,.098,.025,.125),(-.05,.10,.022,.125),(.12,.10,.022,.118),(.215,.092,.025,.095),(.232,.075,.03,.08)],body),shell([(-.185,.078,.11,.125),(-.13,.08,.11,.182),(.02,.08,.11,.185),(.10,.078,.11,.122)],glass),shell([(-.125,.074,.17,.186),(.015,.074,.17,.190)],body)): o.parent=car
for x in(-.14,.14):
    for y in(-.095,.095):
        t=np.linspace(0,2*math.pi,16,endpoint=False); v=np.vstack([np.c_[np.cos(t)*.038+x,np.full(16,y-.013),np.sin(t)*.038+.038],np.c_[np.cos(t)*.038+x,np.full(16,y+.013),np.sin(t)*.038+.038]]); o=obj("w",v,[[i,(i+1)%16,(i+1)%16+16,i+16] for i in range(16)]+[list(range(15,-1,-1)),list(range(16,32))],tyre); o.parent=car
# --- aeroplane, taking off on the real runway heading
plane=bpy.data.objects.new("plane",None); sc.collection.objects.link(plane); pw=mat("pw","#FFFFFF",.3); pb=mat("pb",BRAND,.3)
def tube(prof,m,cy=0,cz=0):
    t=np.linspace(0,2*math.pi,14,endpoint=False); v=np.vstack([np.c_[np.full(14,x),np.cos(t)*r+cy,np.sin(t)*r+cz] for x,r in prof]); n=len(prof); return obj("t",v,[[i*14+j,i*14+(j+1)%14,(i+1)*14+(j+1)%14,(i+1)*14+j] for i in range(n-1) for j in range(14)],m,True)
def slab(c,th,m,vert=False): n=len(c); v=[(x,y,z+th/2) for x,y,z in c]+[(x,y,z-th/2) for x,y,z in c] if not vert else [(x,y+th/2,z) for x,y,z in c]+[(x,y-th/2,z) for x,y,z in c]; return obj("s",v,[list(range(n)),list(range(2*n-1,n-1,-1))]+[[i,i+n,(i+1)%n+n,(i+1)%n] for i in range(n)],m)
parts=[tube([(-.62,.005),(-.5,.035),(-.3,.07),(0,.075),(.4,.075),(.52,.055),(.58,.02),(.59,.001)],pw)]
for s in(1,-1): parts+=[slab([(.12,.05*s,-.02),(-.12,.62*s,.03),(-.2,.62*s,.03),(-.12,.05*s,-.02)],.018,pw),slab([(-.46,.03*s,.02),(-.56,.24*s,.03),(-.61,.24*s,.03),(-.58,.03*s,.02)],.014,pb),tube([(.13,.0),(.13,.034),(.0,.034),(-.03,.02)],pb,.22*s,-.05)]
parts.append(slab([(-.4,0,.05),(-.56,0,.27),(-.64,0,.27),(-.6,0,.05)],.016,pb,True))
for o in parts: o.parent=plane
# --- light, sky, camera
w=bpy.data.worlds.new("w"); sc.world=w; w.use_nodes=True; w.node_tree.nodes["Background"].inputs[0].default_value=(*HAZE,1); w.node_tree.nodes["Background"].inputs[1].default_value=.47
sun=bpy.data.lights.new("sun","SUN"); sun.energy=2.6; sun.angle=.03; sun.color=(1,.95,.86); so=bpy.data.objects.new("sun",sun); so.rotation_euler=(math.radians(50),0,math.radians(62)); sc.collection.objects.link(so)
cd=bpy.data.cameras.new("c"); cam=bpy.data.objects.new("c",cd); sc.collection.objects.link(cam); sc.camera=cam; cd.sensor_fit="VERTICAL"; cd.angle_y=math.radians(J["fov"]); cd.clip_start=.5; cd.clip_end=max(900,OUT*9)
sc.render.engine="BLENDER_EEVEE" if "BLENDER_EEVEE" in [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items] else "BLENDER_EEVEE_NEXT"
sc.render.resolution_x,sc.render.resolution_y=W_,H_; sc.render.resolution_percentage=int(a.scale*100); sc.eevee.taa_render_samples=a.samples; sc.render.image_settings.file_format="PNG"; sc.render.image_settings.compression=15
sc.view_settings.view_transform="Standard"; sc.view_settings.look="None"; sc.render.film_transparent=False
for k,v in(("use_shadows",True),("shadow_ray_count",2),("shadow_step_count",8),("use_raytracing",False),("use_gtao",True)):
    if hasattr(sc.eevee,k): setattr(sc.eevee,k,v)
hz=[m.node_tree.nodes["hz"] for m in bpy.data.materials if m.use_nodes and "hz" in m.node_tree.nodes]
RT,RS,RZ=np.array(J["route"]),np.array(J["S"]),np.array(J["rz"]); ro=None; proj={}
from bpy_extras.object_utils import world_to_camera_view as w2c
def ease(x): x=min(max(x,0),1); return 1-(1-x)**3
def setup(i):
    global ro
    t=i/J["fps"]; eye,fw=Vector(J["eye"][i]),Vector(J["fw"][i]); cam.location=eye; cam.rotation_euler=fw.to_track_quat("-Z","Y").to_euler(); D=J["zoom"][i]; E_=J["end"]; cd.clip_start=max(.3,D*.22)      # keeps flat layers from flickering through each other when far away
   
    for h in hz: h.inputs[1].default_value=max(D*1.25,14); h.inputs[2].default_value=max(D*3.4,46)
    wide=min(max(0,(t-E_-.1)/1.4),1); g=ease((t-.15)/.95); over=1.70158; x=min(max((t-.15)/.95,0),1)-1; hk=1+wide**2*(max(1,OUT/38)-1); hero.scale=(hk,hk,hk*max(.001,1+(over+1)*x**3+over*x**2))
    for k,p in enumerate((pulse,pulse2)): u=((t*.55+k*.5)%1); p.location=(*SITE,0); far=max(1,OUT/43); k2=1+wide*(far-1); p.scale=(k2*(.5+u*.9),)*2+(1,); p.hide_render=u>.93 or J['go']+.7<t<E_+.5
    size=1.0*min(max(D/15,1.0),2.6)*(1 if t<E_ else max(0,1-(t-E_)/.4)); size=min(size,1.35) if t>E_-1.1 else size; car.scale=(max(size,.001),)*3; car.location=(*J["car"][i],.085); car.rotation_euler=(0,0,J["head"][i])
    d=J["dist"][i]; cz=float(np.interp(d,RS,RZ)); car.location.z=.085+cz; n=int(np.searchsorted(RS,d)); RS_=np.r_[RZ[:n],cz]+max(0,D-25)*.006; wd=float(np.clip(.0068*D+.06,.15,4))
    for o in(ro or []): m=o.data; bpy.data.objects.remove(o); bpy.data.meshes.remove(m)
    ro=[]
    if n>2:
        st=max(1,int(1)); p=np.vstack([RT[:n:st],J["car"][i]]); ro=[obj("r1",*strip(p,wd*1.45,RS_+.066),mrc),obj("r2",*strip(p,wd,RS_+.078),mr)]
    if FLY:
        s=max((t-E_+.7)/3.0,0); run=2+LRW*.62*min(s,1.2)**1.7; z=.10+max(0,run-LRW*.42)**1.35*.16; cl=.0 if run<LRW*.42 else min(.24,(run-LRW*.42)*.05); plane.location=(*(a0+ud*run),z); plane.rotation_euler=(0,-cl,math.atan2(ud[1],ud[0])); plane.scale=(float(np.clip(D/17,1.5,12)),)*3
    sc.view_layers[0].update()
    def at(p): c=w2c(sc,cam,Vector(p)); return [round(c.x,5),round(1-c.y,5),round(c.z,3)]
    proj[i]=dict(site=at((*SITE,(HT+.17)*hero.scale[2])),goal=at((*TERM,.35)),**{k:at((*v,.1)) for k,v in J["marks"].items()})
if FLY: a0,a1=(FLY[0],FLY[1]) if FLY[0][1]>FLY[1][1] else (FLY[1],FLY[0]); LRW=FLY[2]; ud=(a1-a0)/LRW
else:
    for o in parts: o.hide_render=True
out=Path(a.out); out.mkdir(parents=True,exist_ok=True); print(f"scene ready {time.time()-t0:.0f}s, {len(q)} trees, engine {sc.render.engine}",flush=True)
fr=[int(x) for x in a.frames.split(",")] if a.frames else list(range(a.range[0],a.range[1],a.step)); t1=time.time(); done=0
for i in fr:
    setup(i); f=out/f"{i:05d}.png"
    if f.exists() and f.stat().st_size>5000: continue
    tmp=out/f"part-{i:05d}.png"; sc.render.filepath=str(tmp); bpy.ops.render.render(write_still=True); tmp.replace(f); done+=1
    if done==20 or done%100==0: print(f"{done} frames, {(time.time()-t1)/done:.2f}s each",flush=True)
json.dump(proj,open(out/f"proj-{fr[0]:05d}.json","w")); print("DONE",flush=True)
