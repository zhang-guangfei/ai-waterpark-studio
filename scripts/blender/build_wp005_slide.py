"""Generate the M-002 asset in Blender, using the accepted M-001 files as inputs."""

import argparse
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from wp005_curve import Alignment


ROOT = Path(__file__).resolve().parents[2]
ASSET_NAME = "WP005_M002_Slide"
ASSEMBLY_NAME = "WP005_M002_Assembly_QA"
ASSET_COLLECTIONS = ("SLIDE_CHANNEL", "SLIDE_SUPPORTS", "SLIDE_ANCHORS")
TOWER_COLLECTIONS = ("TOWER_STRUCTURE", "STAIRS", "RAILINGS", "ANCHORS")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def json_file(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2)+"\n",
                    encoding="utf-8", newline="\n")


def vector(values, digits=7):
    return [round(float(value),digits)+0.0 for value in values]


def group(parent, name):
    collection = bpy.data.collections.new(name)
    parent.children.link(collection)
    return collection


def item(collection, name, data, position=(0,0,0), paint=None):
    obj = bpy.data.objects.new(name,data)
    collection.objects.link(obj)
    obj.location = position
    if paint is not None:
        data.materials.append(paint)
    return obj


def paint_set(values):
    paints = {}
    for name, color in values.items():
        mat = bpy.data.materials.new("WP005_"+name)
        mat.diffuse_color = (*color,1)
        if mat.node_tree is None:
            mat.use_nodes = True
        shader=next(n for n in mat.node_tree.nodes if n.type=="BSDF_PRINCIPLED")
        shader.inputs["Base Color"].default_value=(*color,1)
        shader.inputs["Roughness"].default_value=0.48 if name in {"yellow","orange","pink","ivory"} else 0.76
        paints[name]=mat
    return paints


def new_scene(name):
    if name in bpy.data.scenes:
        raise ValueError(f"{name} is open. Build in a new Blender session or use an explicit scene suffix.")
    scene = bpy.data.scenes.new(name)
    scene.unit_settings.system = 'METRIC'
    scene.unit_settings.length_unit = 'METERS'
    scene.unit_settings.scale_length = 1.0
    return scene


def activate(scene, center=(16,-10,4), distance=39):
    window=bpy.context.window
    window.scene=scene
    window.view_layer.update()
    for area in window.screen.areas:
        if area.type=="VIEW_3D":
            space=area.spaces.active
            space.shading.type="SOLID"
            space.shading.color_type="MATERIAL"
            space.overlay.show_floor=False
            space.overlay.show_axis_x=False
            space.overlay.show_axis_y=False
            space.overlay.show_extras=False
            space.overlay.show_cursor=False
            view=space.region_3d
            view.view_location=center
            view.view_distance=distance
            view.view_perspective="ORTHO"
            view.view_rotation=Vector((19,-24,16)).to_track_quat('Z','Y')
            area.tag_redraw()


def cross_section(spec, width, wall):
    half = width/2
    r = spec["inner_radius_m"]
    b = spec["bottom_thickness_m"]
    height = spec["inner_wall_top_m"]
    rim = spec["lip_radius_m"]
    assert abs(2*rim-wall)<1e-7 and half>r
    k=spec["quarter_steps"]
    m=spec["lip_steps"]
    x=half-r

    def arc(cx,cz,rx,rz,a,delta,steps):
        return [(cx+rx*math.cos(a+delta*i/steps),cz+rz*math.sin(a+delta*i/steps))
                for i in range(steps+1)]

    inside_left=arc(-x,r,r,r,math.pi,math.pi/2,k)
    inside_right=arc(x,r,r,r,-math.pi/2,math.pi/2,k)
    lip_right=arc(half+rim,height,rim,rim,math.pi,-math.pi,m)
    outer_right=arc(x,r,r+wall,r+b,0,-math.pi/2,k)
    outer_left=arc(-x,r,r+wall,r+b,-math.pi/2,-math.pi/2,k)
    lip_left=arc(-half-rim,height,rim,rim,math.pi,-math.pi,m)
    profile=[(-half,height),*inside_left,(0,0),*inside_right,*lip_right,*outer_right,
             (0,-b),*outer_left,*lip_left[:-1]]
    right_inner=len(inside_left)+len(inside_right)+2
    right_outer=right_inner+m
    left_outer=len(profile)-m
    outer_indices=set(range(right_outer,left_outer))
    # Pair corresponding inner/outer sections. A general polygon tessellator
    # can create collinear cap triangles at the bottom midline.
    inner=list(range(right_inner+1))
    outer=list(range(left_outer,right_outer-1,-1))
    assert len(inner)==len(outer)
    caps=[(a,b,d,c) for a,b,c,d in zip(inner,inner[1:],outer,outer[1:])]
    for lip in (list(range(right_inner,right_outer+1)),list(range(left_outer,len(profile)))+[0]):
        caps.extend((lip[0],a,b) for a,b in zip(lip[1:-1],lip[2:]))
    return profile,outer_indices,caps


def box(collection,name,center,dimensions,paint,orientation=None,role=""):
    bm=bmesh.new()
    bm.loops.layers.uv.new("BoxUV")
    transform=Matrix.Diagonal((*dimensions,1))
    if orientation is not None:
        transform=orientation.to_4x4() @ transform
    bmesh.ops.create_cube(bm,size=1,matrix=transform,calc_uvs=True)
    mesh=bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj=item(collection,name,mesh,center,paint)
    if role:
        obj["wp005_role"]=role
    return obj


def chunk_colors(alignment, spec):
    stop=alignment.total-spec["finish_gold_m"]
    sections=[(0,spec["start_gold_m"],0)]
    left=sections[0][1]
    lengths=spec["repeat_m"]
    count=0
    while left<stop-1e-6:
        right=min(stop,left+lengths[count%len(lengths)])
        if 0<stop-right<1.0:
            right=stop
        sections.append((left,right,(count+1)%3))
        count+=1
        left=right
    sections.append((stop,alignment.total,0))
    boundaries=[chunk[1] for chunk in sections[:-1]]
    half_seam=spec["seam_width_m"]/2
    return sections,boundaries,half_seam


def shell_mesh(group, alignment, profile, outside, caps, spec, paints):
    sections,seams,seam_half=chunk_colors(alignment,spec)
    extra=[value for seam in seams for value in (seam-seam_half,seam,seam+seam_half)]
    rows = alignment.stations(extra)
    profile_n=len(profile)
    perimeter=[0.0]
    for x,y in zip(profile,profile[1:]+profile[:1]):
        perimeter.append(perimeter[-1]+math.dist(x,y))
    surface_v=[0.02+0.66*x/perimeter[-1] for x in perimeter]

    def surface_u(arc):
        return 0.02+0.96*arc/alignment.total

    verts=[]
    for row in rows:
        p,l,u=map(Vector,(row["p"],row["l"],row["u"]))
        verts.extend(p+l*x+u*z for x,z in profile)
    faces=[]
    colors=[]
    uv=[]
    exterior=set()
    for i,(begin,end) in enumerate(zip(rows,rows[1:])):
        s=0.5*(begin["s"]+end["s"])
        color=next(material for a,b,material in sections if a<=s<=b)
        stripe=any(abs(s-marker)<seam_half for marker in seams)
        for j in range(profile_n):
            k=(j+1)%profile_n
            faces.append((i*profile_n+j,(i+1)*profile_n+j,(i+1)*profile_n+k,i*profile_n+k))
            colors.append(3 if j in outside and stripe else color)
            u0,u1=surface_u(begin["s"]),surface_u(end["s"])
            uv.append([(u0,surface_v[j]),(u1,surface_v[j]),
                       (u1,surface_v[j+1]),(u0,surface_v[j+1])])
            if j in outside:
                exterior.add(len(faces)-1)
    for cap in caps:
        for offset, indices in ((0,cap),((len(rows)-1)*profile_n,cap[::-1])):
            faces.append(tuple(k+offset for k in indices))
            colors.append(0)
            start_u=0.04 if offset==0 else 0.53
            uv.append([(start_u+0.40*(profile[j][0]+0.86)/1.72,
                        0.74+0.24*(profile[j][1]+0.13)/0.86) for j in indices])
    mesh=bpy.data.meshes.new("WP005_Continuous_Channel")
    mesh.from_pydata(verts,[],faces)
    mesh.update()
    bm=bmesh.new()
    bm.from_mesh(mesh)
    signed=bm.calc_volume(signed=True)
    bm.free()
    if signed<0:
        mesh.clear_geometry()
        mesh.from_pydata(verts,[],[face[::-1] for face in faces])
        uv=[face[::-1] for face in uv]
        mesh.update()
    obj=item(group,"WP005_Continuous_Channel",mesh)
    for key in ("yellow","orange","pink","ivory"):
        mesh.materials.append(paints[key])
    layout=mesh.uv_layers.new(name="SweepUV")
    for i,face in enumerate(mesh.polygons):
        face.material_index=colors[i]
        face.use_smooth = i<(len(rows)-1)*profile_n
        for loop, coord in zip(face.loop_indices,uv[i]):
            layout.uv[loop].vector=coord
    obj["wp005_role"]="channel"
    obj["arc_length_m"]=alignment.total
    obj["section_vertices"]=profile_n
    return obj, rows, exterior


def straight_member(group,name,a,b,width,paint,role):
    a,b=Vector(a),Vector(b)
    diff=b-a
    rotation=diff.to_track_quat('Z','Y').to_matrix()
    return box(group,name,(a+b)/2,(width,width,diff.length),paint,rotation,role)


def supports(group, alignment, p, paints):
    spec=p["supports"]
    outer_depth=p["section"]["bottom_thickness_m"]
    steel,concrete,footing=(paints[name] for name in ("steel","concrete","footing"))
    footing_z=spec["footing_height_m"]
    base_width=spec["footing_width_m"]
    layout=[]
    inner=[]
    saddle_objects=[]

    def station(ident,horizontals,offset):
        numbered=[]
        for h in horizontals:
            row=alignment.at_h(h)
            c,t,l,u=map(Vector,(row["p"],row["t"],row["l"],row["u"]))
            orient=Matrix((t,l,u)).transposed()
            numbered.append((row,c,t,l,u,orient))
        _,c,_,l,_,_=numbered[0]
        base=c+l*offset
        col_x,col_y=base.x,base.y
        top=max(entry[1].z for entry in numbered)-outer_depth-0.215
        assert top>footing_z+0.03
        box(group,ident+"_Footing",(col_x,col_y,footing_z/2),
            (base_width,base_width,footing_z),footing,role="footing")
        base_z=footing_z-0.015
        box(group,ident+"_Column",(col_x,col_y,(base_z+top)/2),
            (spec["column_width_m"],spec["column_width_m"],top-base_z),concrete,role="column")
        core=[]
        for i,(row,c,t,l,u,orient) in enumerate(numbered,1):
            name=f"{ident}_{i:02}"
            upper=-outer_depth+spec["saddle_embed_m"]
            lower=-outer_depth-0.115
            saddle=box(group,name+"_Saddle",c+u*(upper+lower)/2,
                       (spec["saddle_length_m"],spec["saddle_width_m"],upper-lower),steel,
                       orient,"saddle")
            saddle_objects.append(saddle)
            a,b=sorted((offset-math.copysign(0.13,offset),-math.copysign(0.56,offset)))
            z_center=-outer_depth-0.207
            center=c+l*(a+b)/2+u*z_center
            box(group,name+"_Crossbeam",center,(0.32,b-a,0.20),steel,orient,"crossbeam")
            if c.z>1.55:
                brace_a=(col_x,col_y,c.z-outer_depth-0.78)
                brace_b=c+0.08*l-(outer_depth+0.29)*u
                straight_member(group,name+"_Brace",brace_a,brace_b,0.155,steel,"brace")
            core.append(round(row["s"],5))
        layout.append({"id":ident,"column_xy_m":vector((col_x,col_y)),
                       "bearing_arc_stations_m":core,"ground_z_m":0,"column_cap_z_m":round(top,5)})
        return (col_x,col_y,top)

    helix_circ=math.tau*alignment.radius
    for i in range(spec["spiral_spokes"]):
        phase=(i/spec["spiral_spokes"]+spec["first_spoke_fraction"])%1
        h=alignment.helix_start+phase*helix_circ
        levels=range(int(alignment.turns))
        inner.append(station(f"WP006_Ring_{i+1:02}",[h+j*helix_circ for j in levels],-spec["bearing_setback_m"]))
    for i,h in enumerate(spec["approach_stations_m"],1):
        station(f"WP006_Entry_{i:02}",[h],spec["approach_column_offset_m"])
    for i,h in enumerate(spec["exit_stations_after_helix_m"],1):
        station(f"WP006_Exit_{i:02}",[alignment.helix_end+h],spec["exit_column_offset_m"])
    for i,(a,b) in enumerate(zip(inner,inner[1:]+inner[:1])):
        height=min(a[2],b[2],2.25)-0.23
        straight_member(group,f"WP006_Core_Tie_{i+1:02}",(*a[:2],height),(*b[:2],height),0.18,steel,"tie")
    return layout,saddle_objects


def marker(collection,name,position,direction,up,width,water_z=None):
    front,vertical=Vector(direction),Vector(up)
    right=vertical.cross(front).normalized()
    pose=Matrix((front,right,vertical)).transposed()
    obj=item(collection,name,None,position)
    obj.empty_display_type="ARROWS"
    obj.empty_display_size=0.55
    obj.rotation_mode="QUATERNION"
    obj.rotation_quaternion=pose.to_quaternion()
    obj["inside_width_m"]=width
    obj["bottom_datum_m"]=position[2]
    if water_z is not None:
        obj["qa_water_z_m"]=water_z
    return obj


def append_tower(parent,tower_blend):
    copied=group(parent,"M001_ACCEPTED_REFERENCE")
    with bpy.data.libraries.load(str(tower_blend),link=False) as (source,destination):
        if not all(name in source.collections for name in TOWER_COLLECTIONS):
            raise ValueError("The tower source lacks its approved asset collections")
        destination.collections=list(TOWER_COLLECTIONS)
    for sub in destination.collections:
        copied.children.link(sub)
    mesh=[o for o in copied.all_objects if o.type=="MESH"]
    a=next(o for o in destination.collections[-1].objects if o.name.split(".")[0]=="slide_entry")
    assert len(mesh)==250
    return copied,mesh,a


def build(p=None, root=ROOT, suffix=""):
    from wp005_review import setup_review
    p=p or read(Path(__file__).with_name("wp005-parameters.json"))
    shelf=root/"assets"
    anchor=read(shelf/"exports"/"wp-002-anchors.json")["anchors"]["slide_entry"]
    if anchor["blender_forward"]!=[1.0,0.0,0.0] or anchor["blender_up"]!=[0.0,0.0,1.0]:
        raise ValueError("M-001 anchor orientation changed")
    width=anchor["contract_inner_width_m"]
    wall=anchor["reserved_wall_thickness_each_side_m"]
    candidates=[Alignment(p["curve"],anchor,n) for n in p["curve"]["turn_candidates"]]
    align=next(candidate for candidate in candidates if candidate.turns==p["curve"]["selected_turns"])
    comparisons=[candidate.summary(p["qa"]["landing_xy_m"],width/2+wall) for candidate in candidates]
    assert comparisons[p["curve"]["turn_candidates"].index(align.turns)]["outlet_fits_west_landing_edge"]
    if any(name+suffix in bpy.data.scenes for name in (ASSET_NAME,ASSEMBLY_NAME)):
        raise ValueError("M-002 scene already exists; supply a distinct suffix for the next build.")
    scene=new_scene(ASSET_NAME+suffix)
    scene["wp005_build_version"]=p["version"]
    collections=[group(scene.collection,name+suffix) for name in ASSET_COLLECTIONS]
    paints=paint_set(p["colors"])
    profile,outside,caps=cross_section(p["section"],width,wall)
    channel,rows,exterior=shell_mesh(collections[0],align,profile,outside,caps,p["bands"],paints)
    centerline=bpy.data.curves.new("WP005_Editable_Centerline","CURVE")
    centerline.dimensions="3D"
    spline=centerline.splines.new('POLY')
    spline.points.add(len(rows)-1)
    spline.points.foreach_set('co',[v for row in rows for v in (*row["p"],1)])
    track=item(collections[0],"WP005_Editable_Centerline",centerline)
    track.hide_render=True
    track.hide_set(True,view_layer=scene.view_layers[0])
    layout,saddles=supports(collections[1],align,p,paints)
    a,b=(rows[i] for i in (0,-1))
    marker(collections[2],"slide_start",a["p"],a["t"],a["u"],width)
    marker(collections[2],"slide_end",b["p"],b["t"],b["u"],width)
    composite=new_scene(ASSEMBLY_NAME+suffix)
    composite["wp005_build_version"]=p["version"]
    for collection in collections:
        composite.collection.children.link(collection)
    tower,tower_mesh,tower_anchor=append_tower(composite.collection,shelf/"blender"/"wp-002-tower-blockout-v02.blend")
    review=setup_review(composite,rows,p,paints,width)
    activate(composite)
    track.hide_set(True,view_layer=composite.view_layers[0])
    return {"asset":scene,"assembly":composite,"collections":collections,"profile":profile,"channel":channel,
            "rows":rows,"exterior":exterior,"alignment":align,"comparisons":comparisons,"anchor":anchor,
            "tower_mesh":tower_mesh,"tower_anchor":tower_anchor,"layout":layout,"saddles":saddles,
            "review":review,"params":p,"root":root}


def path_payload(a):
    from wp005_validate import gltf

    alignment=a["alignment"]
    records=[]
    for i,row in enumerate(a["rows"]):
        frame={"position":row["p"],"tangent":row["t"],"left":row["l"],"up":row["u"]}
        entry={"index":i,"arc_length_m":round(row["s"],8),"horizontal_station_m":round(row["h"],8),
               "descent_grade":round(row["grade"],8),"descent_angle_deg":round(math.degrees(math.atan(row["grade"])),7),
               "curvature_3d_m_inv":round(row["curvature"],8),"signed_plan_curvature_m_inv":round(row["plan_curvature"],8),
               "blender":{name:vector(q) for name,q in frame.items()},
               "godot_local":{name:vector(gltf(q)) for name,q in frame.items()}}
        records.append(entry)
    assert all(a["arc_length_m"]<b["arc_length_m"] for a,b in zip(records,records[1:]))
    return {"schema":"wp005_slide_path_v1","version":a["params"]["version"],"unit":"m",
            "datum":"center of inside floor, shared M-001 northwest ground origin",
            "axes":{"blender_to_godot_local":"[x,z,-y]","godot_world_offset":a["params"]["axis"]["fixed_godot_offset"],
                    "frame":"tangent × left = up; left has zero vertical component in each coordinate system"},
            "bank_angle_deg":0,"total_arc_length_m":round(alignment.total,8),
            "total_horizontal_length_m":round(alignment.ends[-1],8),
            "segments":[{"name":name,"horizontal_start_m":round(h,7),"horizontal_end_m":round(end,7),
                         "arc_start_m":round(alignment.s_at_h(h),7),"arc_end_m":round(alignment.s_at_h(end),7)}
                        for name,h,end in zip(alignment.names,alignment.ends,alignment.ends[1:])],
            "points":records}


def interface_payload(a):
    from wp005_validate import gltf, near

    tower=a["anchor"]
    p=a["params"]
    qa=p["qa"]
    offset=Vector(p["axis"]["fixed_godot_offset"])
    names={o.name:o for o in a["collections"][2].objects}
    names["landing_target"]=a["review"]["target"]
    result={}
    for index,name in enumerate(("slide_start","slide_end","landing_target")):
        obj=names[name]
        xyz=obj.matrix_world.translation
        q=obj.matrix_world.to_quaternion()
        front=q@Vector((1,0,0))
        up=q@Vector((0,0,1))
        if index<2:
            row=a["rows"][0 if index==0 else -1]
            assert near(xyz,row["p"]) and near(front,row["t"]) and near(up,row["u"])
        result[name]={
            "blender_local_m":vector(xyz),"blender_forward":vector(front),"blender_up":vector(up),
            "godot_local_m":vector(gltf(xyz)),"godot_local_forward":vector(gltf(front)),"godot_local_up":vector(gltf(up)),
            "planned_godot_world_m":vector(Vector(gltf(xyz))+offset),"floor_or_target_datum_m":round(xyz.z,7),
            "inside_width_m":tower["contract_inner_width_m"],"export_in_glb":index<2,
        }
    result["slide_start"]["mate"]="M-001/slide_entry"
    result["slide_start"]["outside_width_m"]=tower["contract_inner_width_m"]+2*tower["reserved_wall_thickness_each_side_m"]
    result["slide_start"]["tower_opening_width_m"]=tower["clear_opening_width_m"]
    result["slide_end"]["outlet_water_datum_m"]=qa["water_z_m"]
    result["slide_end"]["outer_width_m"]=result["slide_start"]["outside_width_m"]
    result["landing_target"]["status"]="QA target only; no trajectory or water simulation"
    return {"schema":"wp005_slide_anchors_v1","version":p["version"],"unit":"m",
            "frame":"+X along local path and +Z section-up in marker local Blender axes",
            "world_axis_map":"Blender (x,y,z) -> glTF/Godot local (x,z,-y)",
            "godot_world_offset":list(offset),"anchors":result,
            "landing_QA":{"pool_footprint_local_xy_m":qa["pool_xy_m"],
                          "independent_footprint_local_xy_m":qa["landing_xy_m"],
                          "independent_godot_world_xz_m":[38,48,19,29],
                          "reserve_west_shore_local_xy_m":qa["return_xy_m"],
                          "assumed_water_z_m":qa["water_z_m"]},
            "section":{"lip_height_m":p["section"]["inner_wall_top_m"]+p["section"]["lip_radius_m"],
                       "side_thickness_m":tower["reserved_wall_thickness_each_side_m"],
                       "floor_thickness_m":p["section"]["bottom_thickness_m"]}}


def write_blend(path):
    assert not path.exists()
    assert bpy.ops.wm.save_as_mainfile(filepath=str(path),copy=True,compress=True,relative_remap=False)=={"FINISHED"}
    assert path.stat().st_size>0


def deliver(a, directory, make_renders):
    from wp005_review import render_all
    from wp005_validate import inspect, verify_glb

    p=a["params"]
    version=p["version"]
    export_dir=directory/"assets"/"exports"
    blender_dir=directory/"assets"/"blender"
    qa_dir=directory/"qa"
    for folder in (export_dir,blender_dir,qa_dir):
        folder.mkdir(parents=True,exist_ok=True)
    probe = inspect(a)
    if probe["issue_candidates"]:
        raise RuntimeError(f'Geometry review failed: {probe["issue_candidates"]}')
    json_file(export_dir/"wp-005-anchors.json",interface_payload(a))
    json_file(export_dir/"wp-005-path.json",path_payload(a))
    name=f"wp-005-slide-blockout-{version}"
    glb_path=export_dir/(name+".glb")
    assembly=a["assembly"]
    slide=a["asset"]
    objects=[o for group in a["collections"] for o in group.objects if o.type in {"MESH","EMPTY"}]
    activate(slide,center=(20,-9,5),distance=27)
    for obj in objects:
        obj.select_set(True)
    assert bpy.ops.export_scene.gltf(filepath=str(glb_path),use_selection=True,
                                    export_format="GLB",export_yup=True,export_extras=True,
                                    export_cameras=False,export_lights=False)=={"FINISHED"}
    for obj in objects:
        obj.select_set(False)
    probe["reimport"]=verify_glb(assembly,glb_path,objects)
    keep={slide,assembly}
    for scene in list(bpy.data.scenes):
        if scene not in keep:
            bpy.data.scenes.remove(scene)
    retained={obj for scene in keep for obj in scene.objects}
    unused=[obj for obj in bpy.data.objects if obj not in retained]
    if unused:
        bpy.data.batch_remove(unused)
    bpy.data.orphans_purge(do_local_ids=True,do_linked_ids=False,do_recursive=True)
    assert probe["reimport"]["triangles"]==probe["triangle_count"]
    json_file(qa_dir/f"wp-005-geometry-{version}.json",probe)
    activate(assembly)
    write_blend(blender_dir/f"wp-005-slide-assembly-qa-{version}.blend")
    if make_renders:
        render_all(assembly,a["review"],qa_dir/"screenshots"/"wp-005")
    activate(slide,center=(20,-9,5),distance=27)
    bpy.data.scenes.remove(assembly)
    file_objects=set(slide.objects)
    unlinked=[obj for obj in bpy.data.objects if obj not in file_objects]
    if unlinked:
        bpy.data.batch_remove(unlinked)
    bpy.data.orphans_purge(do_local_ids=True,do_linked_ids=False,do_recursive=True)
    write_blend(blender_dir/(name+".blend"))
    print("DELIVERY",version,probe["mesh_count"],probe["triangle_count"],probe["lowest_sampled_headroom"],flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True,help="A new or empty output directory")
    parser.add_argument("--parameters",type=Path,default=Path(__file__).with_name("wp005-parameters.json"))
    parser.add_argument("--no-render",action="store_true")
    arg=parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    out=arg.output.resolve()
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(out)
    old=list(bpy.data.scenes)
    if any(len(scene.objects) for scene in old):
        raise ValueError("Use a blank background Blender session for a reproducible delivery")
    a=build(read(arg.parameters))
    for scene in old:
        bpy.data.scenes.remove(scene)
    deliver(a,out,not arg.no_render)


if __name__=="__main__":
    main()
