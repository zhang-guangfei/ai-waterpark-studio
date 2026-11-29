"""Measure the pool, independent routes, frozen outlet and GLB using actual Blender data."""

import json
import math
import re
import struct
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector
from mathutils.bvhtree import BVHTree

from build_wp005_slide import vector
from wp005_validate import bounds, gltf, near, overlapping, surfaces, topology, world_vertices
from wp007_geometry import rect


def geometry_bbox(obj):
    return bounds(world_vertices(obj))


def cast_z(tree,x,y,z,distance=6):
    point,_,_,_=tree.ray_cast((x,y,z),(0,0,-1),distance)
    return None if point is None else point.z


def route_hits(tree,points,half_width,orthogonal_levels):
    hits=[]
    count=0
    for a,b in zip(points,points[1:]):
        start=Vector((*a,0))
        end=Vector((*b,0))
        axis=(end-start).normalized()
        n=Vector((-axis.y,axis.x,0))
        for level in orthogonal_levels:
            for offset in (-half_width,0,half_width):
                head=start+n*offset+Vector((0,0,level))
                hit,_,_,_=tree.ray_cast(head,axis,(end-start).length)
                count+=1
                if hit is not None:
                    hits.append(vector(hit))
    return count,hits


def inside_polygon(p,polygon):
    x,y=p
    inside=False
    prev=polygon[-1]
    for pair in polygon:
        ax,ay=prev
        bx,by=pair
        if (ay>y)!=(by>y) and x < (bx-ax)*(y-ay)/(by-ay)+ax:
            inside=not inside
        prev=pair
    return inside


def area(poly):
    return abs(sum(a[0]*b[1]-a[1]*b[0] for a,b in zip(poly,poly[1:]+poly[:1])))/2


def inspect(a):
    plan=a["plan"]
    p=plan.p
    b=a["basin"]
    groups=a["groups"]
    review=a["review"]
    issues=[]
    assets=[o for col in groups.values() for o in col.objects if o.type=="MESH"]
    built_tree,asset_names=surfaces(assets)
    ground_tree,_=surfaces([review["ground"]])
    coast_tree,_=surfaces([*assets,review["ground"]])

    floor_probes={
        "main":([(42,-12),(48,-18),(53,-22),(35,-6),(34,-21)],plan.main_floor),
        "landing":([(33,-14),(35,-16),(32,-11.5),(36,-10)],plan.landing_floor),
    }
    shot={}
    for name,(points,expected) in floor_probes.items():
        values=[cast_z(built_tree,x,y,.35) for x,y in points]
        shot[name]={"xy_m":points,"hit_z_m":values,"water_depth_m":p["water_z"]-expected}
        if any(v is None or abs(v-expected)>.004 for v in values):
            issues.append(f"{name} floor differs: {values}")
        if any(cast_z(ground_tree,x,y,1) is not None for x,y in points):
            issues.append(f"QA ground obstructs the {name} opening")
    x0,x1,y0,y1=plan.outer
    open_samples=0
    for i in range(21):
        for j in range(17):
            x=x0+.35+i*(x1-x0-.7)/20
            y=y0+.35+j*(y1-y0-.7)/16
            open_samples+=1
            if cast_z(ground_tree,x,y,1) is not None:
                issues.append(f"QA ground in the measured pool hole at {x,y}")

    rim_top=geometry_bbox(b["coping"])[1][2]
    div_top=geometry_bbox(b["divider_cap"])[1][2]
    envelope=geometry_bbox(b["wall"])
    if not near((envelope[0][0],envelope[1][0],envelope[0][1],envelope[1][1]),plan.outer):
        issues.append("Outer walls do not match the footprint")
    if abs(rim_top-p["deck_z"])>.004 or abs(div_top-p["divider_top_z"])>.004:
        issues.append("Coping or divider elevation differs")
    divider_east_ws=cast_z(built_tree,plan.landing[1],-14,1)
    if divider_east_ws is None or abs(divider_east_ws-div_top)>.005:
        issues.append("Divider outer cap missing")
    wet_shapes=review["wet_regions"]
    actual_wet_areas=[]
    for obj,outline in zip(review["water_objects"],wet_shapes):
        actual_wet_areas.append(sum(poly.area for poly in obj.data.polygons))
        if abs(actual_wet_areas[-1]-area(outline))>.002:
            issues.append("QA water mesh differs from its clipped outline")
        if max(abs(v.z-p["water_z"]) for v in world_vertices(obj))>.0001:
            issues.append("QA water level mismatch")

    perimeter=[]
    for outline,floor in ((plan.main_clear,plan.main_floor),(plan.landing_clear,plan.landing_floor)):
        leaks=[]
        scans=0
        for a0,b0 in zip(outline,outline[1:]+outline[:1]):
            a0,b0=Vector((*a0,0)),Vector((*b0,0))
            direction=(b0-a0).normalized()
            normal=Vector((direction.y,-direction.x,0))
            d=(b0-a0).length
            count=math.ceil(d/.25)
            for i in range(count):
                middle=a0+(b0-a0)*((i+.5)/count)
                for z in (-.035,-.68,floor+.04):
                    # Test the full virtual inner boundary including the two stair gates.
                    ray=Vector((middle.x,middle.y,z))-normal*.045
                    point,_,_,_=built_tree.ray_cast(ray,normal,.44)
                    scans+=1
                    if point is None:
                        leaks.append(vector(middle+Vector((0,0,z))))
        perimeter.append({"ray_count":scans,"open_hits":leaks})
        if leaks:
            issues.append(f"Submerged perimeter leakage rays: {len(leaks)}; first {leaks[:4]}")

    stairs={}
    for label,stair,walk,axis in (("Main",plan.main,a["stairs"]["Main"],"Y"),
                                  ("Landing",plan.west,a["stairs"]["Landing"],"X")):
        shell,rails=walk
        bbox=geometry_bbox(shell)
        lane=(rails[0]+rails[1])/2
        levels=[]
        for s0,s1,z in [*stair["levels"],(stair["toe"],stair["toe"]+.38,stair["floor"])]:
            distance=.5*(s1+s0)
            heights=[]
            for lateral in (lane-.36,lane,lane+.36):
                xy=(lateral,distance) if axis=="Y" else (distance,lateral)
                heights.append(cast_z(built_tree,*xy,z+.055,.12))
            levels.append({"interval_m":[s0,s1],"planned_z_m":z,"measured_z_m":heights})
            if any(value is None or abs(value-z)>.003 for value in heights):
                issues.append(f"{label} stair invalid level {s0} @ {z}: {heights}")
        rail_objects=groups["POOL_MAIN_STEPS" if label=="Main" else "POOL_LANDING_EXIT"]
        unsorted=[geometry_bbox(o) for o in rail_objects.objects
                  if re.search(r"_Rail_\d+(?:\.\d+)?$",o.name)]
        lat_i=0 if axis=="Y" else 1
        rail_bounds=sorted(unsorted,key=lambda b:b[0][lat_i])
        clear_width=min(right[0][lat_i]-left[1][lat_i] for left,right in zip(rail_bounds,rail_bounds[1:]))
        if clear_width<1.799:
            issues.append(f"{label} stair width {clear_width:.4f} m")
        rise=levels[0]["measured_z_m"][1]-levels[1]["measured_z_m"][1]
        if rise>.2001 or len(levels)-1!=stair["risers"]:
            issues.append(f"{label} step rise or count invalid")
        for prev,next in zip(levels,levels[1:]):
            if abs(prev["measured_z_m"][1]-next["measured_z_m"][1]-stair["rise"])>.003:
                issues.append(f"{label} non-uniform stair rise")
        deck_length=stair["apron"]
        walk_border=stair["edge"]-deck_length
        travel=[]
        for i in range(25):
            s=walk_border-stair["ramp"]-.10+i*(stair["ramp"]+deck_length+.09)/24
            xy=(lane,s) if axis=="Y" else (s,lane)
            hit=cast_z(coast_tree,*xy,.43)
            travel.append([s,hit])
            if hit is None or hit<-.002:
                issues.append(f"{label} dry approach has a geometric gap: {xy}")
        stairs[label]={"axis":axis,"bounds_m":bbox,"risers":len(levels)-1,"rise_m":rise,"tread_m":stair["tread"],
                       "clear_width_m":clear_width,"treads":levels,"ramp_samples":travel,
                       "dry_ramp_grade":p["deck_z"]/stair["ramp"]}

    ls=p["ladder"]
    rails=[geometry_bbox(obj) for obj in a["ladder"]["arches"]]
    rungs=[geometry_bbox(obj) for obj in a["ladder"]["rungs"]]
    ladder_width=rails[1][0][0]-rails[0][1][0]
    rung_levels=[(r[0][2]+r[1][2])*.5 for r in rungs]
    spacing=[z1-z0 for z0,z1 in zip(rung_levels,rung_levels[1:])]
    toe_gap=plan.inner[3]-max(r[1][1] for r in rungs)
    landing_z=cast_z(coast_tree,ls["center_x"],ls["deck_y"]+.25,.60)
    l_count,l_hits=route_hits(built_tree,[(ls["center_x"],-4.50),(ls["center_x"],-3.78)],.23,[-1.04,-.75,-.34])
    if not .50<=ladder_width<=.65 or min(spacing)<.25 or max(spacing)>.30 or toe_gap<=.3 or l_hits:
        issues.append(f"North ladder approach failed: {ladder_width,spacing,toe_gap,l_hits}")
    if landing_z is None or abs(landing_z-p["deck_z"])>.005:
        issues.append("North ladder deck height mismatch")
    l_report={"clear_width_m":ladder_width,"rung_center_elevations_m":rung_levels,"rung_spacing_m":spacing,
              "clear_behind_rungs_to_wall_m":toe_gap,"grip_top_z_m":max(r[1][2] for r in rails),
              "deck_z_m":landing_z,"wet_approach_rays":l_count,"wet_approach_hits":l_hits}

    m,w=plan.main,plan.west
    target=a["slide_anchors"]["landing_target"]["blender_local_m"]
    head=a["slide_anchors"]["slide_end"]
    endpoint=head["blender_local_m"]
    route1=[target[:2],(33.25,-13.5),(33.25,sum(w["span"])/2),
            (w["toe"]+.09,sum(w["span"])/2)]
    lane=(m["span"][0]*3+m["span"][1])/4
    route2=[(lane,m["toe"]+.06),(lane,m["toe"]+.55),(41.6,-21.75),(48,-19.7),(48,-4.47)]
    wet_checks=[]
    for label,points,poly in (("Landing_to_west_steps",route1,wet_shapes[1]),
                              ("Main_steps_to_ladder",route2,wet_shapes[0])):
        for p0,p1 in zip(points,points[1:]):
            for i in range(51):
                t=i/50
                pt=[u+(v-u)*t for u,v in zip(p0,p1)]
                if not inside_polygon(pt,poly):
                    issues.append(f"{label} crosses its water boundary")
                    break
        scans,hits=route_hits(built_tree,points,.35,[-.17,-.63,-1.06])
        if hits:
            issues.append(f"{label} contains hard obstacles: {hits}")
        wet_checks.append({"name":label,"xy_path_m":points,"rays":scans,"obstruction_hits":hits})

    slide_tree,_=surfaces([a["channel"]])
    pool_slide=[(i,asset_names[j]) for i,j in slide_tree.overlap(built_tree)]
    support_tree,support_names=surfaces(a["supports"])
    clashes={(support_names[i],asset_names[j]) for i,j in support_tree.overlap(built_tree)}
    if pool_slide or clashes:
        issues.append(f"Frozen geometry conflict: slide={len(pool_slide)} supports={sorted(clashes)[:8]}")
    opening_geom=BVHTree.FromPolygons(world_vertices(b["coping"]),[f.vertices[:] for f in b["coping"].data.polygons])
    rim_low=None
    count=0
    # Vertical clearance: start on actual coping, then shoot toward the fixed chute.
    ey=endpoint[1]
    for i in range(35):
        x=x0-.005+(p["wall_thickness"]+.045)*i/34
        for j in range(61):
            y=ey-.84+1.68*j/60
            edge=cast_z(opening_geom,x,y,p["deck_z"]+.05,.075)
            if edge is None:
                continue
            hit,_,_,_=slide_tree.ray_cast((x,y,edge+.002),(0,0,1),1.7)
            if hit is None:
                continue
            value=hit.z-edge
            datum={"clearance_m":value,"xy_m":[x,y],"coping_z_m":edge,"underside_z_m":hit.z}
            if rim_low is None or value<rim_low["clearance_m"]:
                rim_low=datum
            count+=1
    if rim_low is None or rim_low["clearance_m"]<p["qa"]["clearance_min"]:
        issues.append(f"Not enough actual vertical clearance under slide {rim_low}")
    future=[(endpoint[0]+.047,ey),(endpoint[0]+4.0,ey)]
    corridor_scans,corridor_hits=route_hits(built_tree,future,head["outer_width_m"]/2+.015,[-.5,-.2,.007,.28,.63])
    if corridor_hits:
        issues.append(f"Downstream landing corridor blocked: {corridor_hits}")
    if not all(inside_polygon((x,ey+y),wet_shapes[1]) for x,_ in future for y in (-.85,0,.85)):
        issues.append("Forward corridor aperture projects outside the independent basin")
    if not inside_polygon(target[:2],wet_shapes[1]):
        issues.append("Frozen landing target is outside the wet landing polygon")
    support_feet=[]
    r=p["return_reserve_xy"]
    for obj in a["supports"]:
        if obj.get("wp005_role")!="footing":
            continue
        bd=geometry_bbox(obj)
        support_feet.append({"name":obj.name,"box_m":bd})
        if overlapping(bd,[[r[0],r[2],-.02],[r[1],r[3],.30]]):
            issues.append(f"{obj.name} blocks west shore return")

    triangles={}
    for obj in assets:
        n,errors=topology(obj)
        triangles[obj.name]=n
        if errors:
            issues.append(f"{obj.name}: {errors}")

    return {"version":p["version"],"blender_version":bpy.app.version_string,"units":"m",
            "mesh_count":len(assets),"triangle_count":sum(triangles.values()),"triangles_by_object":triangles,
            "materials":sorted({m.name for o in assets for m in o.data.materials}),
            "asset_bbox_m":bounds([v for o in assets for v in world_vertices(o)]),
            "pool_shell_bbox_m":envelope,"water_z_m":p["water_z"],"coping_z_m":rim_top,
            "divider_cap_z_m":div_top,"depth_rays":shot,"qa_ground_hole_clear_rays":open_samples,
            "submerged_perimeter":perimeter,"stairs":stairs,"ladder":l_report,"routes":wet_checks,
            "water_areas_m2":actual_wet_areas,
            "outlet":{"source_points":a["route_points"],"source_arc_m":a["route_length_m"],
                      "slide_end_m":endpoint,"landing_target_m":target,"western_coping_clearance":rim_low,
                      "actual_coping_hits":count,"forward_hard_obstruction_hits":corridor_hits,
                      "forward_corridor_rays":corridor_scans,"actual_slide_pool_triangle_pairs":len(pool_slide),
                      "actual_support_pool_pairs":sorted(clashes),"footings":support_feet},
            "render_engine":a["assembly"].render.engine,"render_resolution_px":p["qa"]["resolution"],
            "cameras":p["cameras"],"issues":sorted(set(issues))}


def interface_json(a):
    specs={}
    offset=Vector(a["offset"])
    for name,obj in a["anchors"].items():
        xyz=obj.matrix_world.translation
        direction=obj.matrix_world.to_quaternion()@Vector((1,0,0))
        specs[name]={"blender_local_m":vector(xyz),"blender_forward":vector(direction),
                     "blender_up":[0,0,1],"godot_local_m":vector(gltf(xyz)),
                     "godot_world_m":vector(Vector(gltf(xyz))+offset),"godot_forward":vector(gltf(direction)),
                     "godot_up":[0,1,0],"width_m":round(obj["inside_width_m"],6),
                     "elevation_m":round(xyz.z,7),"region":obj["pool_region"],
                     "export_in_glb":bool(obj["export_in_glb"])}
    return {"schema":"wp007_pool_interfaces_v1","version":a["params"]["version"],"unit":"m",
            "marker_axes":"local +X travel/approach, +Z up in Blender",
            "coordinate_map":"Godot local (x,z,-y); add world offset once","godot_world_offset":a["offset"],
            "references":{k:a["slide_anchors"][k] for k in ("slide_end","landing_target")},
            "anchors":specs}


def regions_json(a):
    plan=a["plan"]
    p=plan.p
    off=a["offset"]
    def shape(points):
        coords=[vector(v) for v in points]
        return {"blender_local_xy":coords,"godot_world_xz":[vector((off[0]+x,off[2]-y)) for x,y in coords],
                "area_m2":round(area(points),6)}
    def stairs(data,axis):
        return {"inward_axis":axis,"width_span_m":data["span"],"rim_station_m":data["edge"],
                "stair_toe_m":data["toe"],"rise_m":data["rise"],"tread_m":data["tread"],"risers":data["risers"],
                "tread_levels":[{"station_min_m":x,"station_max_m":y,"z_m":z} for x,y,z in data["levels"]],
                "lower_floor_z_m":data["floor"],"dry_apron_depth_m":data["apron"],"outboard_transition_m":data["ramp"]}
    x0,x1,y0,y1=plan.outer
    _,xdiv,south,north=plan.landing
    return {"schema":"wp007_pool_regions_v1","version":p["version"],"unit":"m",
            "loop_convention":"Implicitly closed, CCW in Blender XY. Godot world X/Z mapping reflects the second coordinate.",
            "coordinates":{"blender":"X east, Y north, Z up, shared tower northwest ground origin",
                           "godot_world_offset":off,"convert":"(x,z,-y) plus offset"},
            "placement":{"dry_datum_m":0,"water_z_m":p["water_z"],"rim_z_m":p["deck_z"],
                         "floor_thickness_m":p["floor_thickness"],"wall_thickness_m":p["wall_thickness"]},
            "pool_envelope":shape(rect(*plan.outer)),
            "ground_cutout":{**shape(rect(*plan.outer)),"min_cut_z_m":round(plan.landing_floor-p["floor_thickness"],6),
                             "instruction":"Keep ground faces out of this opening; tie to local aprons without raising original tower feet."},
            "shore":{"west_return":shape(rect(*p["return_reserve_xy"])),
                     "south_apron":shape(rect(x0,x1,y0-plan.main["apron"],y0)),
                     "north_apron":shape(rect(x0,x1,y1,y1+p["deck"]["north_projection"])),
                     "east_apron":shape(rect(x1,x1+p["deck"]["east_projection"],y0+.014,y1-.014)),
                     "future_south_return_reserved":shape(rect(38,46,-30,-26))},
            "main":{"clear_walls_outline":shape(plan.main_clear),
                    "wet_surface":shape(a["review"]["wet_regions"][0]),
                    "floor_z_m":plan.main_floor,"depth_m":p["main_depth"],"stairs":stairs(plan.main,"+Y")},
            "landing":{"planning_outline":shape(rect(*plan.landing)),
                       "clear_walls_outline":shape(plan.landing_clear),
                       "wet_surface":shape(a["review"]["wet_regions"][1]),
                       "water_floor_z_m":plan.landing_floor,"depth_m":p["landing_depth"],
                       "stairs":stairs(plan.west,"+X"),"exit_direction_blender":[-1,0,0]},
            "divider":{"centerline_blender_xy":[[x0,south],[xdiv,south],[xdiv,north],[x0,north]],
                       "body_width_m":p["divider_width"],"cap_top_z_m":p["divider_top_z"]},
            "ladder":p["ladder"],
            "water_display":"QA render geometry only; WP-009 should use the two independent wet outlines and tread elevations."}


def glb_roundtrip(back,model,objects):
    import mathutils
    window=bpy.context.window
    scene=bpy.data.scenes.new("WP007_GLB_Reimport")
    scene.unit_settings.system="METRIC"
    scene.unit_settings.scale_length=1
    window.scene=scene
    try:
        assert bpy.ops.import_scene.gltf(filepath=str(model))=={"FINISHED"}
        window.view_layer.update()
        originals={o.name:o for o in objects}
        now=list(scene.objects)
        assert len(now)==len(originals)
        tris=0
        for obj in now:
            name=re.sub(r'\.\d+$','',obj.name)
            other=originals[name]
            assert obj.type==other.type and near(obj.matrix_world.translation,other.matrix_world.translation)
            if obj.type=="MESH":
                assert all(near(u,v) for u,v in zip(geometry_bbox(obj),geometry_bbox(other)))
                obj.data.calc_loop_triangles()
                other.data.calc_loop_triangles()
                assert len(obj.data.loop_triangles)==len(other.data.loop_triangles)
                assert sorted(m.name.split(".")[0] for m in obj.data.materials)==sorted(m.name for m in other.data.materials)
                tris+=len(obj.data.loop_triangles)
            else:
                for axis in ((1,0,0),(0,0,1)):
                    v=mathutils.Vector(axis)
                    assert near(obj.matrix_world.to_quaternion()@v,other.matrix_world.to_quaternion()@v)
                assert obj["pool_interface"]==other["pool_interface"] and obj["pool_region"]==other["pool_region"]
        with Path(model).open("rb") as f:
            tag,ver,size=struct.unpack("<4sII",f.read(12))
            n,kind=struct.unpack("<I4s",f.read(8))
            glb=json.loads(f.read(n))
        assert (tag,ver,size,kind)==(b"glTF",2,Path(model).stat().st_size,b"JSON")
        expected={x.name for x in objects}
        assert set(o["name"] for o in glb["nodes"])==expected
        assert not glb.get("cameras")
        marker_count=0
        for node in glb["nodes"]:
            if "mesh" in node:
                continue
            source=originals[node["name"]]
            assert near(node["translation"],gltf(source.matrix_world.translation))
            x,y,z,w=node.get("rotation",(0,0,0,1))
            rotation=Quaternion((w,x,y,z))
            assert near(rotation@Vector((1,0,0)),gltf(source.matrix_world.to_quaternion()@Vector((1,0,0))))
            assert near(rotation@Vector((0,1,0)),(0,1,0))
            marker_count+=1
        assert marker_count==6
        return {"test_scene":scene.name,"objects":len(now),"mesh_count":len(now)-marker_count,
                "triangles":tris,"root_markers":marker_count,"material_count":len(glb["materials"]),
                "bounds_m":bounds([v for o in now if o.type=="MESH" for v in world_vertices(o)]),
                "bytes":size,"raw_node_names_verified":True}
    finally:
        window.scene=back
