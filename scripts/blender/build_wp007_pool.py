"""M-003 editable pool and QA assembly. Run from Blender or through Blender MCP."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from build_wp005_slide import group, new_scene, read, json_file, append_tower, activate
from wp005_validate import near
from wp007_geometry import PoolPlan, palette, build_basin, build_shore, stair_hardware, build_ladder, anchors
from wp007_review import setup, render


ROOT=Path(__file__).resolve().parents[2]
POOL_GROUPS=("POOL_BASIN","POOL_DIVIDER","POOL_COPING","POOL_MAIN_STEPS","POOL_LADDER","POOL_LANDING_EXIT","POOL_ANCHORS")
SLIDE_GROUPS=("SLIDE_CHANNEL","SLIDE_SUPPORTS","SLIDE_ANCHORS")
FROZEN=(
    "assets/blender/wp-002-tower-blockout-v02.blend",
    "assets/blender/wp-005-slide-blockout-v03.blend",
    "assets/exports/wp-002-tower-blockout-v02.glb",
    "assets/exports/wp-005-slide-blockout-v03.glb",
    "assets/exports/wp-002-anchors.json",
    "assets/exports/wp-005-anchors.json",
    "assets/exports/wp-005-path.json",
    "scripts/blender/wp002-parameters.json",
    "scripts/blender/wp005-parameters.json",
)


def freeze_hashes():
    return {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in FROZEN}


def append_slide(parent):
    loaded=group(parent,"M002_ACCEPTED_REFERENCE")
    with bpy.data.libraries.load(str(ROOT/FROZEN[1]),link=False) as (source,dest):
        assert all(name in source.collections for name in SLIDE_GROUPS)
        dest.collections=list(SLIDE_GROUPS)
    channel,support,empty=dest.collections
    for collection in dest.collections:
        loaded.children.link(collection)
    for obj in channel.objects:
        if obj.type=="CURVE":
            # Clean the appended QA copy only. The frozen source stays byte-identical.
            channel.objects.unlink(obj)
    shell=next(obj for obj in channel.objects if obj.type=="MESH")
    posts=[obj for obj in support.objects if obj.type=="MESH"]
    markers={obj.name.split(".")[0]:obj for obj in empty.objects}
    assert len(posts)==76 and len(markers)==2
    return shell,posts,markers


def build(params=None,suffix=""):
    p=params or read(Path(__file__).with_name("wp007-parameters.json"))
    plan=PoolPlan(p)
    tower_anchors=read(ROOT/FROZEN[4])["anchors"]
    slide_data=read(ROOT/FROZEN[5])
    slide_anchors=slide_data["anchors"]
    route=read(ROOT/FROZEN[6])
    assert p["footprint_xy"]==slide_data["landing_QA"]["pool_footprint_local_xy_m"]
    assert p["landing_plan_xy"]==slide_data["landing_QA"]["independent_footprint_local_xy_m"]
    assert p["return_reserve_xy"]==slide_data["landing_QA"]["reserve_west_shore_local_xy_m"]
    assert p["water_z"]==slide_data["landing_QA"]["assumed_water_z_m"]
    assert near(route["points"][0]["blender"]["position"],tower_anchors["slide_entry"]["blender_local_m"])
    assert near(route["points"][-1]["blender"]["position"],slide_anchors["slide_end"]["blender_local_m"])
    assert near(route["points"][-1]["blender"]["tangent"],slide_anchors["slide_end"]["blender_forward"])
    assert all(a["arc_length_m"]<b["arc_length_m"] for a,b in zip(route["points"],route["points"][1:]))
    a=new_scene("WP007_M003_Pool"+suffix)
    c={name:group(a.collection,name+suffix) for name in POOL_GROUPS}
    mats=palette(p)
    basin=build_basin(c,plan,mats)
    shoreline=build_shore(c["POOL_COPING"],plan,mats)
    stairs=stair_hardware(c,plan,mats)
    ladder=build_ladder(c["POOL_LADDER"],p,mats)
    refs=anchors(c["POOL_ANCHORS"],plan)
    qa=new_scene("WP007_M003_Assembly_QA"+suffix)
    for col in c.values():
        qa.collection.children.link(col)
    _,tower,tower_anchor=append_tower(qa.collection,ROOT/FROZEN[0])
    shell,supports,slide_markers=append_slide(qa.collection)
    review=setup(qa,plan,mats,slide_anchors)
    activate(qa,center=(29,-14,2.4),distance=61)
    assert near(tower_anchor.matrix_world.translation,tower_anchors["slide_entry"]["blender_local_m"])
    for name,obj in slide_markers.items():
        assert near(obj.matrix_world.translation,slide_anchors[name]["blender_local_m"])
        assert near(obj.matrix_world.to_quaternion()@Vector((1,0,0)),slide_anchors[name]["blender_forward"])
    return {"asset":a,"assembly":qa,"groups":c,"params":p,"plan":plan,"basin":basin,"shore":shoreline,
            "stairs":stairs,"ladder":ladder,"anchors":refs,"tower":tower,"channel":shell,"supports":supports,
            "slide_anchors":slide_anchors,"review":review,"route_length_m":route["total_arc_length_m"],
            "route_points":len(route["points"]),"offset":slide_data["godot_world_offset"]}


def write_blend(path):
    if path.exists():
        raise FileExistsError(path)
    assert bpy.ops.wm.save_as_mainfile(filepath=str(path),copy=True,compress=True,relative_remap=False)=={"FINISHED"}
    assert path.stat().st_size>0


def keep_only(scenes):
    assert bpy.context.scene in scenes
    for s in list(bpy.data.scenes):
        if s not in scenes:
            bpy.data.scenes.remove(s)
    used={o for s in scenes for o in s.objects}
    other=[o for o in bpy.data.objects if o not in used]
    if other:
        bpy.data.batch_remove(other)
    bpy.data.orphans_purge(do_local_ids=True,do_linked_ids=False,do_recursive=True)


def deliver(a,folder,make_renders):
    from wp007_validate import inspect, interface_json, regions_json, glb_roundtrip

    base=freeze_hashes()
    params=a["params"]
    version=params["version"]
    blends=folder/"assets/blender"
    exports=folder/"assets/exports"
    qa=folder/"qa"
    for path in (blends,exports,qa):
        path.mkdir(parents=True,exist_ok=True)
    result=inspect(a)
    if result["issues"]:
        raise RuntimeError(result["issues"])
    json_file(exports/"wp-007-anchors.json",interface_json(a))
    json_file(exports/"wp-007-pool-regions.json",regions_json(a))
    independent=a["asset"]
    assembly=a["assembly"]
    activate(independent,center=(41,-14,0),distance=35)
    selected=[o for c in a["groups"].values() for o in c.objects
              if o.type=="MESH" or o.get("export_in_glb",False)]
    for o in selected:
        o.select_set(True)
    model=exports/f"wp-007-pool-blockout-{version}.glb"
    assert bpy.ops.export_scene.gltf(filepath=str(model),export_format="GLB",use_selection=True,export_yup=True,
                                    export_extras=True,export_cameras=False,export_lights=False)=={"FINISHED"}
    for o in selected:
        o.select_set(False)
    result["glb_reimport"]=glb_roundtrip(assembly,model,selected)
    result["frozen_source_sha256"]=base
    assert result["glb_reimport"]["triangles"]==result["triangle_count"]
    activate(assembly,center=(29,-14,2.4),distance=61)
    keep_only({assembly,independent})
    write_blend(blends/f"wp-007-pool-assembly-qa-{version}.blend")
    if make_renders:
        render(assembly,a["review"],params,qa/"screenshots/wp-007")
    activate(independent,center=(41,-14,0),distance=39)
    keep_only({independent})
    write_blend(blends/f"wp-007-pool-blockout-{version}.blend")
    assert freeze_hashes()==base
    json_file(qa/f"wp-007-geometry-{version}.json",result)
    print("DELIVERY",version,result["mesh_count"],result["triangle_count"],result["outlet"],flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--parameters",type=Path,default=Path(__file__).with_name("wp007-parameters.json"))
    parser.add_argument("--no-render",action="store_true")
    args=parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    folder=args.output.resolve()
    if folder.exists() and any(folder.iterdir()):
        raise FileExistsError(folder)
    if any(s.objects for s in bpy.data.scenes):
        raise RuntimeError("Use a blank headless Blender session for disk publication")
    a=build(read(args.parameters))
    deliver(a,folder,not args.no_render)


if __name__=="__main__":
    main()
