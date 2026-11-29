"""Dimensioned WP-007/008 solids and coordinate contract."""

import math

import bmesh
import bpy
from mathutils import Vector

from build_wp005_slide import group, item, marker


def rect(x0,x1,y0,y1):
    return [(x0,y0),(x1,y0),(x1,y1),(x0,y1)]


class PoolPlan:
    def __init__(self,p):
        self.p=p
        self.outer=p["footprint_xy"]
        self.landing=p["landing_plan_xy"]
        x0,x1,y0,y1=self.outer
        _,split,low,high=self.landing
        t=p["wall_thickness"]
        half=p["divider_width"]/2
        self.main_floor=p["water_z"]-p["main_depth"]
        self.landing_floor=p["water_z"]-p["landing_depth"]
        self.inner=[x0+t,x1-t,y0+t,y1-t]
        self.main_clear=[(x0+t,y0+t),(x1-t,y0+t),(x1-t,y1-t),(x0+t,y1-t),
                         (x0+t,high+half),(split+half,high+half),
                         (split+half,low-half),(x0+t,low-half)]
        self.landing_clear=rect(x0+t,split-half,low+half,high-half)
        self.main=self.steps("main_steps",y0,self.main_floor)
        self.west=self.steps("landing_steps",x0,self.landing_floor)

    def steps(self,name,edge,floor):
        spec=self.p[name]
        deck=self.p["deck_z"]
        count=spec["risers"]
        start=edge+spec["top_landing"]
        tread=spec["tread"]
        rise=(deck-floor)/count
        levels=[(edge,start,deck)]
        for i in range(1,count):
            left=start+(i-1)*tread
            levels.append((left,left+tread,round(deck-i*rise,6)))
        toe=start+(count-1)*tread
        return {"edge":edge,"toe":toe,"span":spec["span"],"levels":levels,"rise":rise,
                "tread":tread,"risers":count,"floor":floor,"apron":spec["apron"],
                "ramp":spec["ramp"],"rail_inset":spec["rail_inset"],
                "center_rail":spec["center_rail"]}


def palette(p):
    result={}
    for name,color in p["colors"].items():
        m=bpy.data.materials.new("WP007_"+name)
        m.diffuse_color=(*color,1)
        if m.node_tree is None:
            m.use_nodes=True
        shader=next(n for n in m.node_tree.nodes if n.type=="BSDF_PRINCIPLED")
        shader.inputs["Base Color"].default_value=(*color,1)
        shader.inputs["Roughness"].default_value=.75 if name!="steel" else .33
        shader.inputs["Metallic"].default_value=.62 if name=="steel" else 0
        result[name]=m
    return result


def map_uv(mesh):
    # Per-face islands avoid stacking UVs across adjacent architectural modules.
    total=len(mesh.polygons)
    columns=math.ceil(math.sqrt(total))
    layer=mesh.uv_layers.new(name="PoolAtlas")
    for face in mesh.polygons:
        drop=max(range(3),key=lambda i:abs(face.normal[i]))
        axes=[i for i in range(3) if i!=drop]
        coords=[tuple(mesh.vertices[v].co[i] for i in axes) for v in face.vertices]
        lo=[min(p[i] for p in coords) for i in range(2)]
        hi=[max(p[i] for p in coords) for i in range(2)]
        for loop,coord in zip(face.loop_indices,coords):
            u,v=[.07+.86*(c-a)/max(b-a,1e-7) for c,a,b in zip(coord,lo,hi)]
            layer.uv[loop].vector=((face.index%columns+u)/columns,(face.index//columns+v)/columns)


def model(collection,name,vertices,faces,materials,labels=None,smooth=False):
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(vertices,[],faces)
    mesh.update()
    for material in materials:
        mesh.materials.append(material)
    for face in mesh.polygons:
        face.use_smooth=smooth and len(face.vertices)==4
        if labels is not None:
            face.material_index=labels[face.index]
    map_uv(mesh)
    return item(collection,name,mesh)


def grid_box(collection,name,boxes,colors,material_for,grid_xy=None):
    """Mesh the exterior only of an orthogonal union of [x0,x1,y0,y1,z0,z1] boxes."""
    rails=[]
    for axis in range(3):
        cuts={round(b[2*axis+i],7) for b in boxes for i in (0,1)}
        lo,hi=min(cuts),max(cuts)
        if grid_xy and axis<2:
            step=grid_xy[axis]
            cuts.update(round(lo+i*step,7) for i in range(1,math.ceil((hi-lo)/step))
                        if lo+i*step<hi-1e-6 and all(abs(lo+i*step-z)>.06 for z in cuts))
        rails.append(sorted(cuts))
    occupied=set()
    for i,(x0,x1) in enumerate(zip(rails[0],rails[0][1:])):
        for j,(y0,y1) in enumerate(zip(rails[1],rails[1][1:])):
            for k,(z0,z1) in enumerate(zip(rails[2],rails[2][1:])):
                point=((x0+x1)/2,(y0+y1)/2,(z0+z1)/2)
                if any(all(b[2*d]<point[d]<b[2*d+1] for d in range(3)) for b in boxes):
                    occupied.add((i,j,k))
    corners=((0,0,0),(1,0,0),(1,1,0),(0,1,0),(0,0,1),(1,0,1),(1,1,1),(0,1,1))
    sides=(((0,0,-1),(0,3,2,1)),((0,0,1),(4,5,6,7)),((0,-1,0),(0,1,5,4)),
           ((0,1,0),(3,7,6,2)),((-1,0,0),(0,4,7,3)),((1,0,0),(1,2,6,5)))
    lookup={}
    vertices=[]
    faces=[]
    labels=[]
    names=[]
    for cell in sorted(occupied):
        for direction,poly in sides:
            neighbor=tuple(a+b for a,b in zip(cell,direction))
            if neighbor in occupied:
                continue
            face=[]
            for corner in poly:
                key=tuple(a+b for a,b in zip(cell,corners[corner]))
                if key not in lookup:
                    lookup[key]=len(vertices)
                    vertices.append(tuple(rails[d][key[d]] for d in range(3)))
                face.append(lookup[key])
            label=material_for(cell,direction)
            if label not in names:
                names.append(label)
            faces.append(face)
            labels.append(names.index(label))
    return model(collection,name,vertices,faces,[colors[key] for key in names],labels)


def polygon_prism(collection,name,ring,span,axis,material):
    """Extrude a simple convex section in X or Y; used for dry transition ramps."""
    v=[(u,c,z) if axis=="X" else (c,u,z) for c in span for u,z in ring]
    n=len(ring)
    faces=[tuple(reversed(range(n))),tuple(range(n,2*n))]
    faces.extend((i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n))
    bm=bmesh.new()
    for coord in v:
        bm.verts.new(coord)
    bm.verts.ensure_lookup_table()
    for indexes in faces:
        bm.faces.new([bm.verts[i] for i in indexes])
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    mesh=bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(material)
    map_uv(mesh)
    return item(collection,name,mesh)


def tube(collection,name,path,radius,mat,sides=12):
    path=list(map(Vector,path))
    directions=[(path[min(k+1,len(path)-1)]-path[max(0,k-1)]).normalized()
                for k in range(len(path))]
    ref=Vector((1,0,0))
    if max(abs(d.dot(ref)) for d in directions)>.9:
        ref=Vector((0,1,0))
    vertices=[]
    for center,tangent in zip(path,directions):
        u=tangent.cross(ref).normalized()
        v=tangent.cross(u)
        for i in range(sides):
            theta=math.tau*i/sides
            vertices.append(center+(u*math.cos(theta)+v*math.sin(theta))*radius)
    faces=[]
    for k in range(len(path)-1):
        for j in range(sides):
            a=(j+1)%sides
            faces.append((k*sides+j,k*sides+a,(k+1)*sides+a,(k+1)*sides+j))
    first,last=len(vertices),len(vertices)+1
    vertices.extend((path[0],path[-1]))
    off=(len(path)-1)*sides
    for j in range(sides):
        a=(j+1)%sides
        faces.extend(((first,a,j),(last,off+j,off+a)))
    return model(collection,name,vertices,faces,[mat],smooth=True)


def build_basin(collections,plan,mat):
    p=plan.p
    x0,x1,y0,y1=plan.outer
    _,split,low,high=plan.landing
    t=p["wall_thickness"]
    h=p["divider_width"]/2
    floor=p["floor_thickness"]
    deck=p["deck_z"]
    mx0,mx1=plan.main["span"]
    wy0,wy1=plan.west["span"]
    fx0,fx1,fy0,fy1=plan.inner
    inset=.033
    basin,divider,coping=[collections[k] for k in ("POOL_BASIN","POOL_DIVIDER","POOL_COPING")]
    main_rects=[(fx0-inset,fx1+inset,fy0-inset,low+.034),
                (fx0-inset,fx1+inset,high-.034,fy1+inset),
                (split-.034,fx1+inset,low+.034,high-.034)]
    main_boxes=[(*b,plan.main_floor-floor,plan.main_floor) for b in main_rects]

    def tiled(cell,direction):
        i,j,_=cell
        return ("floor_dark" if (i+2*j)%11==0 else "floor_light" if (3*i+j)%7==0 else "floor")

    main=grid_box(basin,"WP007_Main_Basin_Floor",main_boxes,mat,tiled,(1.25,1.25))
    catch=grid_box(basin,"WP007_Landing_Basin_Floor",[(fx0-inset,split+.029,low-.029,high+.029,
                     plan.landing_floor-floor,plan.landing_floor)],mat,
                   lambda cell,d:"floor" if (cell[0]+3*cell[1])%8==0 else "landing_floor",(1.15,1.15))

    wall_rects=[(x0,x1,y1-t,y1),(x1-t,x1,y0,y1),
                (x0,mx0,y0,y0+t),(mx1,x1,y0,y0+t),
                (x0,x0+t,y0,wy0),(x0,x0+t,wy1,y1)]
    wall=grid_box(basin,"WP007_Outer_Walls",
                  [(*b,plan.landing_floor-floor+.035,deck-.07) for b in wall_rects],mat,
                  lambda _c,d:"wall")
    # Fully sealed U-shaped divider; the end lands inside the west wall.
    div_rects=[(x0+t-.038,split+h,low-h,low+h),(x0+t-.038,split+h,high-h,high+h),
               (split-h,split+h,low-h,high+h)]
    div=grid_box(divider,"WP007_Divider_Continuous",
                 [(*b,plan.landing_floor-.055,p["divider_top_z"]-.07) for b in div_rects],mat,
                 lambda _c,d:"separator")
    thickness_top=deck-.074
    outer_cap_rects=[(x0+.014,x1-.014,y1-t-.018,y1-.014),(x1-t-.018,x1-.014,y0+.014,y1-.014),
                     (x0+.014,mx0,y0+.014,y0+t+.018),(mx1,x1-.014,y0+.014,y0+t+.018),
                     (x0+.014,x0+t+.018,y0+.014,wy0),(x0+.014,x0+t+.018,wy1,y1-.014)]
    cap=grid_box(coping,"WP007_Perimeter_Coping",[(*b,thickness_top,deck) for b in outer_cap_rects],
                 mat,lambda _c,_d:"cap")
    crown=[(x0+t-.003,split+h+.017,low-h-.017,low+h+.017),
           (x0+t-.003,split+h+.017,high-h-.017,high+h+.017),
           (split-h-.017,split+h+.017,low-h-.017,high+h+.017)]
    div_cap=grid_box(divider,"WP007_Divider_Cap",[(*b,p["divider_top_z"]-.074,p["divider_top_z"]) for b in crown],
                     mat,lambda _c,_d:"cap")
    return {"main_floor":main,"landing_floor":catch,"wall":wall,"coping":cap,"divider":div,"divider_cap":div_cap}


def build_shore(group,plan,mat):
    p=plan.p
    x0,x1,y0,y1=plan.outer
    deck=p["deck_z"]
    ws=plan.west
    ns,es=p["deck"]["north_projection"],p["deck"]["east_projection"]
    boxes=[(x0,x1,y0-plan.main["apron"],y0,-.13,deck),
           (x0,x1,y1,y1+ns,-.13,deck),
           (x1,x1+es,y0+.014,y1-.014,-.13,deck)]
    # Keep distinct shoreline modules; the western approach has its own deck.
    out=[grid_box(group,"WP007_Shore_"+tag,[b],mat,lambda _c,_d:"deck")
         for tag,b in zip(("South","North","East"),boxes)]
    out.append(grid_box(group,"WP008_West_Exit_Deck",
                         [(x0-ws["apron"],x0,*ws["span"],-.13,deck)],mat,lambda _c,_d:"deck"))

    def ramp(name,a,b,span,axis,up):
        # A short structural join laps the apron by 10 mm underneath the finish.
        high,low=(b,a) if up else (a,b)
        points=[(low,0),(high,deck),(high,-.15),(low,-.15)]
        return polygon_prism(group,name,points,span,axis,mat["deck"])

    south=y0-plan.main["apron"]
    west=x0-ws["apron"]
    out.extend([
        ramp("WP007_South_Entry_Transition",south-plan.main["ramp"],south+.01,plan.main["span"],"Y",True),
        ramp("WP008_West_Exit_Transition",west-ws["ramp"],west+.01,ws["span"],"X",True),
        ramp("WP007_North_Ladder_Transition",y1+ns-.01,y1+ns+p["deck"]["north_ramp"],(46.7,49.3),"Y",False),
        ramp("WP007_East_Transition",x1+es-.01,x1+es+p["deck"]["east_ramp"],(-15.7,-12.7),"X",False),
    ])
    return out


def stair_hardware(groups,plan,mat):
    metal=mat["steel"]
    z_top=plan.p["deck_z"]
    result={}
    for key,stair,axis in (("Main",plan.main,"Y"),("Landing",plan.west,"X")):
        collection=groups["POOL_MAIN_STEPS" if key=="Main" else "POOL_LANDING_EXIT"]
        u0,u1=stair["span"]
        levels=stair["levels"]
        z_base=stair["floor"]-.048
        boxes=[(u0,u1,a,b,z_base,z) if axis=="Y" else (a,b,u0,u1,z_base,z) for a,b,z in levels]
        shell=grid_box(collection,f"WP008_{key}_Stair",boxes,mat,
                       lambda _c,d: ("step" if d[2]>0 else "riser"))
        rails=[u0+stair["rail_inset"],u1-stair["rail_inset"]]
        if stair["center_rail"]:
            rails.insert(1,(u0+u1)/2)
        a,b=levels[0][:2]
        stop=(levels[-1][0]+levels[-1][1])/2

        def point(s,lateral,z):
            return (lateral,s,z) if axis=="Y" else (s,lateral,z)

        for i,lateral in enumerate(rails,1):
            at=[(a-.35,z_top+.88),(b,z_top+.88),(stop,stair["floor"]+.97)]
            tube(collection,f"WP008_{key}_Rail_{i}",[point(s,lateral,z) for s,z in at],.034,metal)
            for j,k in enumerate((0,1,len(levels)//2,len(levels)-1)):
                if k==0:
                    s,floor=a-.23,z_top
                else:
                    left,right,floor=levels[k]
                    s=(left+right)/2
                # Match the top of the upright to the central tube axis.
                if s<=b:
                    z=at[1][1]
                else:
                    f=(s-b)/(stop-b)
                    z=at[1][1]+f*(at[2][1]-at[1][1])
                tube(collection,f"WP008_{key}_Rail_{i}_Post_{j+1}",
                     [point(s,lateral,floor-.014),point(s,lateral,z)],.029,metal)
        result[key]=(shell,rails)
    return result


def build_ladder(group,p,mat):
    spec=p["ladder"]
    center=spec["center_x"]
    span=spec["rail_centers"]
    rail=spec["rail_radius"]
    inner,outer=spec["inner_y"],spec["deck_y"]
    grip=spec["grip_z"]
    left,right=center-span/2,center+span/2
    r=min(.28,(outer-inner)/3)
    lower=spec["rung_z"][0]-.10
    arches=[]
    for index,x in enumerate((left,right),1):
        route=[(x,inner,lower),(x,inner,grip-r)]
        for i in range(1,8):
            theta=math.pi-math.pi/2*i/7
            route.append((x,inner+r+r*math.cos(theta),grip-r+r*math.sin(theta)))
        route.append((x,outer-r,grip))
        for i in range(1,8):
            theta=math.pi/2-math.pi/2*i/7
            route.append((x,outer-r+r*math.cos(theta),grip-r+r*math.sin(theta)))
        route.append((x,outer,p["deck_z"]-.018))
        arches.append(tube(group,f"WP008_Ladder_Handrail_{index}",route,rail,mat["steel"]))
        tube(group,f"WP008_Ladder_Wall_Standoff_{index}",
             [(x,inner-.004,lower+.042),(x,-3.212,lower+.042)],.032,mat["steel"])
        tube(group,f"WP008_Ladder_Top_Mount_{index}",
             [(x,outer,p["deck_z"]-.022),(x,outer,p["deck_z"]+.037)],.077,mat["steel"])
    rungs=[]
    for i,z in enumerate(spec["rung_z"],1):
        rungs.append(tube(group,f"WP008_Ladder_Rung_{i:02}",[(left-.002,inner,z),(right+.002,inner,z)],
                          spec["rung_radius"],mat["steel"]))
    return {"arches":arches,"rungs":rungs}


def anchors(group,plan):
    p=plan.p
    m,w=plan.main,plan.west
    mid_main=sum(m["span"])/2
    mid_west=sum(w["span"])/2
    ladder=p["ladder"]
    half_main=(m["span"][1]-m["span"][0])/2
    main_left_clear=half_main-m["rail_inset"]-.068
    west_clear=w["span"][1]-w["span"][0]-2*w["rail_inset"]-.068
    entries=[
        ("pool_main_entry_dry",(mid_main-.8,m["edge"]-.60,p["deck_z"]),(0,1,0),main_left_clear,"main",True),
        ("pool_main_entry_wet",(mid_main-.8,sum(m["levels"][2][:2])/2,m["levels"][2][2]),(0,1,0),main_left_clear,"main",True),
        ("pool_ladder_top",(ladder["center_x"],ladder["deck_y"]+.25,p["deck_z"]),(0,-1,0),
         ladder["rail_centers"]-2*ladder["rail_radius"],"main",True),
        ("pool_ladder_bottom",(ladder["center_x"],ladder["inner_y"],ladder["rung_z"][0]),(0,1,0),
         ladder["rail_centers"]-2*ladder["rail_radius"],"main",True),
        ("landing_exit_wet",(w["toe"]+.4,mid_west,plan.landing_floor),(-1,0,0),west_clear,"landing",True),
        ("landing_exit_dry",(w["edge"]-w["apron"]+.25,mid_west,p["deck_z"]),(-1,0,0),west_clear,"landing",True),
        ("pool_main_water_ref",(47.0,-14.0,p["water_z"]),(1,0,0),0,"main",False),
        ("landing_water_ref",(33.0,-13.5,p["water_z"]),(1,0,0),0,"landing",False),
    ]
    result={}
    for name,xyz,facing,width,region,export in entries:
        obj=marker(group,name,xyz,facing,(0,0,1),width)
        obj["pool_interface"]=name
        obj["pool_region"]=region
        obj["export_in_glb"]=export
        result[name]=obj
    return result
