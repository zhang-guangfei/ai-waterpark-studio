"""Geometry checks on actual M-002 Blender meshes and isolated GLB round trip."""

import json
import math
import re
import struct
from collections import Counter
from pathlib import Path

import bmesh
import bpy
from mathutils import Quaternion, Vector
from mathutils.bvhtree import BVHTree


def world_vertices(obj):
    return [obj.matrix_world @ vert.co for vert in obj.data.vertices]


def bounds(points):
    return [[func(p[i] for p in points) for i in range(3)] for func in (min,max)]


def near(values,expected,distance=1e-4):
    return (Vector(values)-Vector(expected)).length<=distance


def gltf(vector):
    return tuple(vector[i]*sign for i,sign in ((0,1),(2,1),(1,-1)))


def overlapping(a,b,epsilon=0):
    return all(a[0][i]<=b[1][i]+epsilon and b[0][i]<=a[1][i]+epsilon for i in range(3))


def surfaces(objects):
    verts=[]
    faces=[]
    owners=[]
    for obj in objects:
        n=len(verts)
        faces.extend(tuple(n+i for i in face.vertices) for face in obj.data.polygons)
        owners.extend([obj.name]*len(obj.data.polygons))
        verts.extend(world_vertices(obj))
    return BVHTree.FromPolygons(verts,faces),owners


def topology(obj):
    data=obj.data
    data.calc_loop_triangles()
    problems=[]
    if not near(obj.scale,(1,1,1),1e-6):
        problems.append("unapplied scale")
    bm=bmesh.new()
    bm.from_mesh(data)
    if bm.calc_volume(signed=True)<=0:
        problems.append("non-positive volume")
    if any(not edge.is_manifold or not edge.is_contiguous or edge.calc_length()<1e-7 for edge in bm.edges):
        problems.append("open, flipped, or zero-length edge")
    if any(face.calc_area()<1e-9 for face in bm.faces):
        problems.append("degenerate face")
    faces=[tuple(sorted(face.vertices)) for face in data.polygons]
    if len(set(faces))!=len(faces):
        problems.append("duplicate face")
    vertices=[tuple(round(float(x),6) for x in vert.co) for vert in data.vertices]
    if len(set(vertices))!=len(vertices):
        problems.append("duplicate vertices")
    if not data.uv_layers:
        problems.append("missing UVs")
    bm.free()
    return len(data.loop_triangles),problems


def inspect(asset):
    from build_wp005_slide import vector

    channel=asset["channel"]
    rows=asset["rows"]
    profile=asset["profile"]
    n=len(profile)
    p=asset["params"]
    a=asset["anchor"]
    support=list(asset["collections"][1].objects)
    tower=asset["tower_mesh"]
    width=a["contract_inner_width_m"]
    wall=a["reserved_wall_thickness_each_side_m"]
    issues=[]
    verts=world_vertices(channel)
    faces=[tuple(face.vertices) for face in channel.data.polygons]
    ch_tree=BVHTree.FromPolygons(verts,faces)
    to_tree,to_names=surfaces(tower)
    su_tree,su_names=surfaces(support)
    anchor_obj=asset["tower_anchor"]
    assert near(anchor_obj.matrix_world.translation,a["blender_local_m"])
    assert near(anchor_obj.matrix_world.to_quaternion() @ Vector((1,0,0)),a["blender_forward"])
    assert near(anchor_obj.matrix_world.to_quaternion() @ Vector((0,0,1)),a["blender_up"])
    deck=next(o for o in tower if re.sub(r'\.\d+$','',o.name)=="Tower_Top_Deck")
    deck_bounds=bounds(world_vertices(deck))
    assert abs(deck_bounds[1][2]-a["floor_or_channel_datum_m"])<=0.005
    assert abs(deck_bounds[1][0]-a["blender_local_m"][0])<=0.005

    zero=profile.index((0,0))
    inner_rim=p["section"]["inner_wall_top_m"]
    left_lip=min(range(n),key=lambda j:math.dist(profile[j],(-width/2,inner_rim)))
    right_lip=min(range(n),key=lambda j:math.dist(profile[j],(width/2,inner_rim)))
    bottom=profile.index((0,-p["section"]["bottom_thickness_m"]))
    floor_errors=[]
    widths=[]
    thicknesses=[]
    plan_widths=[]
    wall_heights=[]
    for i,row in enumerate(rows):
        p0=Vector(row["p"])
        l,u=map(Vector,(row["l"],row["u"]))
        v=verts[i*n:(i+1)*n]
        floor_errors.append((v[zero]-p0).length)
        widths.append(abs((v[right_lip]-v[left_lip]).dot(l)))
        thicknesses.append((v[zero]-v[bottom]).dot(u))
        cross=[(point-p0).dot(l) for point in v]
        plan_widths.append(max(cross)-min(cross))
        wall_heights.append(max((point-p0).dot(u) for point in v))
    if max(floor_errors)>0.005 or max(abs(w-width) for w in widths)>0.005:
        issues.append("Swept channel rings do not match their floor datum or inside width")
    if max(abs(w-(width+wall*2)) for w in plan_widths)>0.005:
        issues.append("Swept channel outer width does not match the anchor contract")
    first,last=Vector(rows[0]["p"]),Vector(rows[-1]["p"])
    first_floor=verts[zero]
    first_actual=(verts[n+zero]-first_floor).normalized()
    start_error=(first_floor-Vector(a["blender_local_m"])).length
    start_angle=math.degrees(first_actual.angle(Vector(a["blender_forward"])))
    assert start_error<=0.005 and start_angle<=1
    assert abs(verts[-n+zero].z-p["curve"]["exit_bottom_z_m"])<=0.005
    assert p["curve"]["selected_turns"] == asset["alignment"].turns

    passed_post_limits=[]
    for obj in tower:
        if not obj.name.startswith("Guard_Post_"):
            continue
        lo,hi=bounds(world_vertices(obj))
        if lo[0]>11.8 and hi[0]>11.98 and 9.98<lo[2]<10.02:
            passed_post_limits.append((lo[1],hi[1]))
    below=max(b for _,b in passed_post_limits if b<first.y)
    above=min(c for c,_ in passed_post_limits if c>first.y)
    gate=above-below
    side_reserve=(first.y-plan_widths[0]/2-below,above-first.y-plan_widths[0]/2)
    assert abs(gate-a["clear_opening_width_m"])<0.005 and min(side_reserve)>=0.015
    for offset in [-.71,-.35,0,.35,.71]:
        at=(first.x-0.24,first.y+offset,first.z+0.11)
        point,_,_,_=to_tree.ray_cast(at,(1,0,0),0.65)
        if point is not None:
            issues.append(f"Frozen tower gate obstructed near y={at[1]:.3f}")

    tower_contacts=Counter()
    for ch,to in ch_tree.overlap(to_tree):
        f=faces[ch]
        user=to_names[to]
        on_head=any(i<n for i in f)
        if on_head and user==deck.name and all(verts[i].x>=first.x-1e-5 for i in f):
            tower_contacts[user]+=1
        else:
            issues.append(f"Channel crosses frozen tower mesh {user}")

    contact_rows=Counter()
    intrusion=Counter()
    for ch,su in ch_tree.overlap(su_tree):
        name=su_names[su]
        if name.split(".")[0].endswith("_Saddle") and ch in asset["exterior"]:
            contact_rows[name]+=1
        else:
            intrusion[name]+=1
    if intrusion:
        issues.append(f"Unexpected support/channel intersections: {dict(intrusion)}")
    if set(contact_rows)!=set(obj.name for obj in asset["saddles"]):
        issues.append(f"Missing saddle contact: {set(obj.name for obj in asset['saddles'])-set(contact_rows)}")
    support_tower=[(su_names[i],to_names[j]) for i,j in su_tree.overlap(to_tree)]
    if support_tower:
        issues.append(f"Unexpected support/tower intersections: {sorted(set(support_tower))}")

    # Compare non-neighboring shell strips using real triangles. Neighboring
    # strips share boundary vertices by construction and have a fold check below.
    strips=[]
    for a0 in range(0,len(rows)-1,21):
        b0=min(len(rows)-1,a0+21)
        pv=verts[a0*n:(b0+1)*n]
        pf=[tuple(j-a0*n for j in faces[k]) for k in range(a0*n,b0*n)]
        strips.append((bounds(pv),BVHTree.FromPolygons(pv,pf)))
    nonlocal_collisions=[]
    for i,(box_a,tree_a) in enumerate(strips):
        for j,(box_b,tree_b) in enumerate(strips[i+2:],i+2):
            if overlapping(box_a,box_b) and tree_a.overlap(tree_b):
                nonlocal_collisions.append((i,j))
    if nonlocal_collisions:
        issues.append(f"Self-intersection in non-neighboring shell strips: {nonlocal_collisions}")

    # Test exact mixed geometry above five longitudinal strips inside the flat
    # floor, using world-vertical distance rather than pitch as headroom.
    minimum=None
    overhead=surfaces([channel,*support,*tower])
    tree,owner=overhead
    count=0
    qa=p["qa"]
    for row in rows:
        c,l=map(Vector,(row["p"],row["l"]))
        for offset in qa["clearance_offsets_m"]:
            at=c+l*offset
            point,_,index,distance=tree.ray_cast(at+Vector((0,0,.007)),(0,0,1),qa["clearance_probe_height_m"])
            if point is None:
                continue
            count+=1
            data={"clearance_m":distance+.007,"path_s_m":row["s"],"lateral_m":offset,
                  "floor_position_m":vector(at),"hit_position_m":vector(point),"overhead_mesh":owner[index]}
            if minimum is None or data["clearance_m"]<minimum["clearance_m"]:
                minimum=data
    if minimum is None or minimum["clearance_m"]<qa["min_headroom_m"]:
        issues.append(f"Insufficient headroom at {minimum}")

    reserve=qa["return_xy_m"]
    pool=qa["pool_xy_m"]
    def area(rect):
        x0,x1,y0,y1=rect
        return [[x0,y0,-.02],[x1,y1,5]]
    footings=[]
    contact_graph={obj.name:set() for obj in support}
    support_geom=[]
    for obj in support:
        v=world_vertices(obj)
        b=bounds(v)
        role=obj["wp005_role"]
        local_tree=BVHTree.FromPolygons(v,[tuple(f.vertices) for f in obj.data.polygons])
        support_geom.append((obj.name,b,local_tree))
        if role=="footing":
            footings.append({"name":obj.name,"bounds_m":[vector(x) for x in b]})
            if abs(b[0][2])>.005 or overlapping(b,area(reserve)) or overlapping(b,area(pool)):
                issues.append(f"Footing misaligned or in pool or return clearance: {obj.name}")
    for i,(name,box_a,tree_a) in enumerate(support_geom):
        for other,box_b,tree_b in support_geom[i+1:]:
            if overlapping(box_a,box_b) and tree_a.overlap(tree_b):
                contact_graph[name].add(other)
                contact_graph[other].add(name)
    reached={footing["name"] for footing in footings}
    todo=list(reached)
    while todo:
        for other in contact_graph[todo.pop()]-reached:
            reached.add(other)
            todo.append(other)
    parts_without_ground_route=sorted(set(contact_graph)-reached)
    if parts_without_ground_route:
        issues.append(f"Detached support parts: {parts_without_ground_route}")

    landing=qa["landing_xy_m"]
    target=asset["review"]["target"].matrix_world.translation
    lx0,lx1,ly0,ly1=landing
    aperture=width/2+wall
    t=Vector(rows[-1]["t"])
    for run in (0.0,qa["target_east_from_lip_m"],4.0):
        for side in (-aperture,aperture):
            projected=last+run*t+side*Vector(rows[-1]["l"])
            if not (lx0<projected.x<lx1 and ly0<projected.y<ly1):
                issues.append(f"Outlet corridor misses the landing area: {vector(projected)}")
    assert abs(target.z-qa["water_z_m"])<=1e-5

    alignment=asset["alignment"]
    chord=sum((verts[i*n+zero]-verts[(i-1)*n+zero]).length for i in range(1,len(rows)))
    interval=[b["s"]-a["s"] for a,b in zip(rows,rows[1:])]
    grade=[row["grade"] for row in rows]
    fold_margin=min(1-abs(row["plan_curvature"])*(width/2+wall) for row in rows)
    assert fold_margin>0 and min(interval)>0 and max(interval)<=0.15 and min(grade)>=-1e-12
    assert all(b["p"][2]-a["p"][2]<1e-8 for a,b in zip(rows,rows[1:]))
    for row in rows:
        t,l,u=map(Vector,(row["t"],row["l"],row["u"]))
        assert all(abs(v.length-1)<1e-6 for v in (t,l,u))
        assert abs(t.dot(l))+abs(l.dot(u))+abs(u.dot(t))<1e-6 and near(t.cross(l),u)
    from wp005_curve import Alignment
    refined=Alignment({**alignment.spec,"integration_step_m":alignment.spec["integration_step_m"]/2},
                      a,alignment.turns)
    convergence={"length_delta_m":abs(refined.total-alignment.total),
                 "end_delta_m":math.dist(refined.at_s(refined.total)["p"],last),
                 "mesh_floor_polyline_length_m":chord}
    assert convergence["length_delta_m"]<.001 and convergence["end_delta_m"]<.001

    modules=[channel,*support]
    detail={}
    for module in modules:
        tris,errors=topology(module)
        if errors:
            issues.append(f"{module.name}: {errors}")
        detail[module.name]=tris
    z_data=[vector(x) for x in bounds([v for obj in modules for v in world_vertices(obj)])]
    geom={
        "blender_version":bpy.app.version_string,"unit":"m","candidates":asset["comparisons"],
        "bounds_m":z_data,"entry_pose_error_m":start_error,"entry_tangent_error_deg":start_angle,
        "entry_raycast_clear_width_m":gate,"entry_lateral_reserve_each_side_m":list(side_reserve),
        "tower_floor_actual_z_m":deck_bounds[1][2],"formal_tower_meshes":len(tower),
        "interface_floor_vertices_m":{"first":vector(first_floor),"last":vector(verts[-n+zero])},
        "measured_inner_width_range_m":[min(widths),max(widths)],
        "measured_outer_width_range_m":[min(plan_widths),max(plan_widths)],
        "measured_bottom_thickness_range_m":[min(thicknesses),max(thicknesses)],
        "measured_wall_height_range_m":[min(wall_heights),max(wall_heights)],
        "max_swept_floor_center_error_m":max(floor_errors),"profile_vertices":n,"rings":len(rows),
        "quad_sweep_fold_margin":fold_margin,"max_sample_step_m":max(interval),"convergence":convergence,
        "lowest_sampled_headroom":minimum,"overhead_hits":count,"clearance_rays":len(rows)*len(qa["clearance_offsets_m"]),
        "clearance_offsets_m":qa["clearance_offsets_m"],
        "intended_tower_contacts_triangle_pairs":dict(tower_contacts),
        "saddle_contact_face_pairs":dict(contact_rows),"unexpected_support_tower_pairs":support_tower,
        "non_neighbor_shell_collisions":nonlocal_collisions,
        "ground_contact_support_part_count":len(reached),"footings":footings,"support_layout":asset["layout"],
        "mesh_count":len(modules),"triangle_count":sum(detail.values()),"triangles_by_object":detail,
        "used_materials":sorted({m.name for obj in modules for m in obj.data.materials}),
        "cameras":asset["review"]["camera_specs"],"render_engine":asset["assembly"].render.engine,
        "render_resolution":qa["resolution"],"issue_candidates":sorted(set(issues)),
    }
    return geom


def verify_glb(scene, glb_path, originals):
    window=bpy.context.window
    testing=bpy.data.scenes.new("WP005_GLB_Reimport")
    testing.unit_settings.system="METRIC"
    testing.unit_settings.scale_length=1
    window.scene=testing
    try:
        assert bpy.ops.import_scene.gltf(filepath=str(glb_path)) == {"FINISHED"}
        window.view_layer.update()
        inputs={o.name:o for o in originals}
        imported=list(testing.objects)
        assert len(imported)==len(inputs)
        tris=0
        for obj in imported:
            source=inputs[re.sub(r'\.\d+$','',obj.name)]
            assert source.type==obj.type and near(source.matrix_world.translation,obj.matrix_world.translation)
            if obj.type=="MESH":
                assert all(near(x,y) for x,y in zip(bounds(world_vertices(obj)),bounds(world_vertices(source))))
                obj.data.calc_loop_triangles()
                source.data.calc_loop_triangles()
                assert len(obj.data.loop_triangles)==len(source.data.loop_triangles)
                tris+=len(obj.data.loop_triangles)
            else:
                for direction in ((1,0,0),(0,0,1)):
                    v=Vector(direction)
                    assert near(source.matrix_world.to_quaternion()@v,obj.matrix_world.to_quaternion()@v)
                for key in ("inside_width_m","bottom_datum_m"):
                    assert abs(source[key]-obj[key])<.0001
        path=Path(glb_path)
        with path.open("rb") as stream:
            magic,version,total=struct.unpack("<4sII",stream.read(12))
            size,kind=struct.unpack("<I4s",stream.read(8))
            assert (magic,version,total,kind)==(b"glTF",2,path.stat().st_size,b"JSON")
            file=json.loads(stream.read(size))
        keys={}
        root_nodes=file["scenes"][file["scene"]]["nodes"]
        for n in ("slide_start","slide_end"):
            root=next(file["nodes"][i] for i in root_nodes if file["nodes"][i]["name"]==n)
            obj=inputs[n]
            x,y,z,w=root.get("rotation",(0,0,0,1))
            q=Quaternion((w,x,y,z))
            export_pose={name:root.get(name) for name in ("translation","rotation")}
            assert near(root["translation"],gltf(obj.matrix_world.translation))
            assert near(q@Vector((1,0,0)),gltf(obj.matrix_world.to_quaternion()@Vector((1,0,0))))
            assert near(q@Vector((0,1,0)),gltf(obj.matrix_world.to_quaternion()@Vector((0,0,1))))
            keys[n]=export_pose
        assert len(file.get("cameras",[]))==0 and "landing_target" not in {n["name"] for n in file["nodes"]}
        b=bounds([point for o in imported if o.type=="MESH" for point in world_vertices(o)])
        return {"scene":testing.name,"objects":len(imported),"mesh_count":len(imported)-2,
                "triangles":tris,"bounds_m":b,"raw_gltf_markers":keys,
                "material_count":len(file["materials"]),"bytes":path.stat().st_size}
    finally:
        window.scene=scene
