"""QA ground cutout, temporary water and render cameras for M-003."""

import math
from pathlib import Path

import bpy
from mathutils import Vector
from mathutils.geometry import tessellate_polygon

from build_wp005_slide import group, item, marker
from wp007_geometry import model, grid_box, rect


def wet_regions(plan):
    x0,x1,y0,y1=plan.inner
    p=plan.p
    _,d,lo,hi=plan.landing
    half=p["divider_width"]/2
    mx0,mx1=plan.main["span"]
    wy0,wy1=plan.west["span"]
    # Exclude the +0.15 m landing and the first tread at the exact water datum.
    cut_y=max(b for a,b,z in plan.main["levels"] if z>=p["water_z"])
    cut_x=max(b for a,b,z in plan.west["levels"] if z>=p["water_z"])
    main=[(x0,y0),(mx0,y0),(mx0,cut_y),(mx1,cut_y),(mx1,y0),(x1,y0),(x1,y1),(x0,y1),
          (x0,hi+half),(d+half,hi+half),(d+half,lo-half),(x0,lo-half)]
    lx0,lx1=x0,d-half
    ly0,ly1=lo+half,hi-half
    landing=[(lx0,ly0),(lx1,ly0),(lx1,ly1),(lx0,ly1),(lx0,wy1),
             (cut_x,wy1),(cut_x,wy0),(lx0,wy0)]
    return main,landing


def water_mesh(group,name,polygon,datum,mat,opacity):
    coords=[Vector((x,y,datum)) for x,y in polygon]
    triangles=tessellate_polygon([coords])
    obj=model(group,name,coords,triangles,[mat])
    nodes=mat.node_tree.nodes
    links=mat.node_tree.links
    output=next(n for n in nodes if n.type=="OUTPUT_MATERIAL")
    shader=next(n for n in nodes if n.type=="BSDF_PRINCIPLED")
    shader.inputs["Roughness"].default_value=.33
    shader.inputs["IOR"].default_value=1.333
    shader.inputs["Specular IOR Level"].default_value=.22
    transparent=nodes.new("ShaderNodeBsdfTransparent")
    blend=nodes.new("ShaderNodeMixShader")
    blend.inputs[0].default_value=opacity
    links.new(transparent.outputs[0],blend.inputs[1])
    links.new(shader.outputs[0],blend.inputs[2])
    links.new(blend.outputs[0],output.inputs["Surface"])
    mat.surface_render_method="DITHERED"
    obj["wp007_qa_only"]=True
    return obj


def setup(scene,plan,mats,input_anchors):
    p=plan.p
    port=group(scene.collection,"WP007_QA_REFERENCE")
    water=group(scene.collection,"WP007_QA_WATER")
    cameras=group(scene.collection,"WP007_QA_CAMERAS_LIGHTS")
    gx0,gx1,gy0,gy1=p["qa"]["ground"]
    x0,x1,y0,y1=plan.outer
    parts=[(gx0,x0,gy0,gy1),(x1,gx1,gy0,gy1),(x0,x1,gy0,y0),(x0,x1,y1,gy1)]
    verts=[]
    faces=[]
    for patch in parts:
        start=len(verts)
        verts.extend((x,y,0) for x,y in rect(*patch))
        faces.append(tuple(range(start,start+4)))
    ground=model(port,"QA_Site_Mesh_With_Hole",verts,faces,[mats["ground"]])
    target_vec=input_anchors["landing_target"]["blender_local_m"]
    marker(port,"QA_M002_Landing_Target",target_vec,(1,0,0),(0,0,1),0)
    x,y,z=target_vec
    # The marker stays visible in dry and wet views and is excluded from export.
    target=model(port,"QA_Landing_Target_Glyph",
                 [(x-.38,y-.025,z+.005),(x+.38,y-.025,z+.005),(x+.38,y+.025,z+.005),(x-.38,y+.025,z+.005),
                  (x-.025,y-.38,z+.009),(x+.025,y-.38,z+.009),(x+.025,y+.38,z+.009),(x-.025,y+.38,z+.009)],
                 [(0,1,2,3),(4,5,6,7)],[mats["cap"]])
    # 1.75 m reference retained as a plain volume proxy.
    player_location=(35.8,-27.75)
    for name,box in (
        ("Feet",(-.16,.16,-.14,.14,0,.14)),("Legs",(-.16,.16,-.12,.12,.13,.82)),
        ("Torso",(-.31,.31,-.13,.13,.81,1.36)),("Head",(-.16,.16,-.14,.14,1.35,1.75)),
    ):
        px,py=player_location
        a,b,c,d,e,f=box
        grid_box(port,"QA_Player_"+name,[(px+a,px+b,py+c,py+d,e,f)],mats,lambda _c,_d:"proxy")
    grid_box(port,"QA_Calibration_1m",[(36.3,37.3,-28.4,-27.4,0,1)],mats,lambda _c,_d:"proxy")
    polygons=wet_regions(plan)
    water_objects=[water_mesh(water,"QA_Main_Water_Z0",polygons[0],p["water_z"],mats["blue_water"],p["qa"]["water_opacity"]),
                   water_mesh(water,"QA_Landing_Water_Z0",polygons[1],p["water_z"],mats["teal_water"],p["qa"]["water_opacity"])]

    lenses={}
    for name,cam in p["cameras"].items():
        data=bpy.data.cameras.new(name)
        obj=item(cameras,name,data,cam["at"])
        obj.rotation_euler=(Vector(cam["aim"])-Vector(cam["at"])).to_track_quat("-Z","Y").to_euler()
        data.clip_end=300
        data.clip_start=.045
        if "ortho" in cam:
            data.type="ORTHO"
            data.ortho_scale=cam["ortho"]
        else:
            data.lens=cam.get("lens",34)
        lenses[name]=obj
    scene.camera=lenses["01-overview-southeast"]
    scene.render.engine=p["qa"]["render_engine"]
    scene.render.resolution_x,scene.render.resolution_y=p["qa"]["resolution"]
    scene.render.resolution_percentage=100
    scene.render.image_settings.file_format="PNG"
    scene.render.image_settings.color_mode="RGB"
    scene.render.image_settings.compression=38
    scene.render.film_transparent=False
    scene.view_settings.view_transform="AgX" if scene.render.engine=="BLENDER_EEVEE" else "Standard"
    if scene.render.engine=="BLENDER_EEVEE":
        scene.eevee.taa_render_samples=p["qa"]["render_samples"]
        scene.view_settings.look="AgX - Medium High Contrast"
    background=bpy.data.worlds.new("WP007_World")
    background.color=(.54,.62,.74)
    background.use_nodes=True
    node=next(n for n in background.node_tree.nodes if n.type=="BACKGROUND")
    node.inputs["Color"].default_value=(.52,.63,.82,1)
    node.inputs["Strength"].default_value=.43
    scene.world=background
    shading=scene.display.shading
    shading.color_type="MATERIAL"
    shading.light="STUDIO"
    shading.show_cavity=True
    shading.cavity_type="BOTH"
    shading.background_type="WORLD"
    for name,direction,energy,color,angle in (
        ("Sun",(-.4,.6,-.93),2.4,(1,.91,.78),.14),
        ("Fill",(.56,-.48,-.8),1.05,(.77,.87,1),.3),
        ("Sky",(.1,.18,-1),.65,(.82,.89,1),.48),
    ):
        data=bpy.data.lights.new("QA_"+name,'SUN')
        data.energy=energy
        data.color=color
        data.angle=angle
        light=item(cameras,"QA_"+name,data)
        light.rotation_euler=Vector(direction).to_track_quat("-Z","Y").to_euler()
    return {"ground":ground,"water":water,"water_objects":water_objects,"camera_objects":lenses,
            "wet_regions":polygons,"target":target}


def render(assembly,review,params,dest,only=()):
    out=Path(dest)
    out.mkdir(parents=True,exist_ok=True)
    original=assembly.camera
    water=review["water"]
    try:
        for name,config in params["cameras"].items():
            if only and name not in only:
                continue
            image=out/(name+".png")
            if image.exists():
                raise FileExistsError(image)
            assembly.camera=review["camera_objects"][name]
            water.hide_render=not config["wet"]
            assembly.render.filepath=str(image)
            assert bpy.ops.render.render(write_still=True,scene=assembly.name)=={"FINISHED"}
            assert image.stat().st_size>0
            print("RENDERED",image.name,flush=True)
    finally:
        water.hide_render=False
        assembly.camera=original
