"""M-002 camera setup and plain-color spatial references for Blender renders."""

from pathlib import Path

import bpy
from mathutils import Vector


def setup_review(scene,rows,params,paints,width):
    from build_wp005_slide import box, group, marker

    qa=params["qa"]
    refs=group(scene.collection,"WP005_QA_REFERENCE")
    cameras=group(scene.collection,"WP005_QA_CAMERAS_LIGHTS")
    gx0,gx1,gy0,gy1=qa["ground_extent"]
    px0,px1,py0,py1=qa["pool_xy_m"]
    lx0,lx1,ly0,ly1=qa["landing_xy_m"]
    rx0,rx1,ry0,ry1=qa["return_xy_m"]
    assert (px0,lx0,rx1)==(28,28,28)

    def plate(name,x0,x1,y0,y1,z,kind):
        return box(refs,name,((x0+x1)/2,(y0+y1)/2,z-0.045),(x1-x0,y1-y0,0.09),paints[kind])

    # Four ground patches meet the planning rectangles without coplanar faces.
    plate("QA_Dry_West",gx0,px0,gy0,gy1,0,"dry")
    plate("QA_Dry_East",px1,gx1,gy0,gy1,0,"dry")
    plate("QA_Dry_South",px0,px1,gy0,py0,0,"dry")
    plate("QA_Dry_North",px0,px1,py1,gy1,0,"dry")
    plate("QA_Pool_Plan_Main",lx1,px1,py0,py1,qa["water_z_m"],"pool")
    plate("QA_Pool_Plan_South",px0,lx1,py0,ly0,qa["water_z_m"],"pool")
    plate("QA_Pool_Plan_North",px0,lx1,ly1,py1,qa["water_z_m"],"pool")
    plate("QA_Independent_Landing_Plan",lx0,lx1,ly0,ly1,qa["water_z_m"],"landing")
    plate("QA_West_Shore_Exit_Reserve",rx0,rx1,ry0,ry1,0.012,"return")

    last=rows[-1]
    p=Vector(last["p"])
    d=Vector(last["t"])
    d.z=0
    d.normalize()
    point=p+d*qa["target_east_from_lip_m"]
    point.z=qa["water_z_m"]
    target=marker(refs,"landing_target",point,d,(0,0,1),width,qa["water_z_m"])
    # A simple cross gives the target a visible location on the planning plate.
    for tag,dimensions in (("EW",(0.83,0.12,0.018)),("NS",(0.12,0.83,0.022))):
        box(refs,"QA_Landing_Cross_"+tag,(point.x,point.y,0.012),dimensions,paints["mark"])
    entrance=(10.15,-5.65)
    body=[("Feet",(0.32,0.30,0.15),0.075),("Legs",(0.33,0.24,0.70),0.49),
          ("Torso",(0.60,0.26,0.55),1.075),("Head",(0.30,0.29,0.38),1.56)]
    for name,dimensions,z in body:
        box(refs,"QA_1p75m_Player_"+name,(*entrance,z),dimensions,paints["footing"])
    box(refs,"QA_One_Metre_Cube",(12.9,-15.6,0.5),(1,1,1),paints["footing"])

    specs={}
    camera_objects={}
    for name,values in params["cameras"].items():
        if "station_m" in values:
            find=lambda distance:min(rows,key=lambda row:abs(row["s"]-distance))
            here,look=find(values["station_m"]),find(values["station_m"]+values["lookahead_m"])
            pos=Vector(here["p"])+Vector(here["u"])*values["eye_m"]
            aim=Vector(look["p"])+Vector(look["u"])*values["look_above_floor_m"]
        else:
            pos,aim=map(Vector,(values["position"],values["target"]))
        camera_data=bpy.data.cameras.new(name)
        camera=bpy.data.objects.new(name,camera_data)
        cameras.objects.link(camera)
        camera.location=pos
        camera.rotation_euler=(aim-pos).to_track_quat('-Z','Y').to_euler()
        camera_data.clip_start=0.025
        camera_data.clip_end=200
        camera_data.lens=values.get("lens_mm",35)
        if "ortho_m" in values:
            camera_data.type="ORTHO"
            camera_data.ortho_scale=values["ortho_m"]
        camera_objects[name]=camera
        specs[name]={"position_m":list(pos),"target_m":list(aim),"projection":camera_data.type,
                     "ortho_width_m":values.get("ortho_m"),"focal_mm":values.get("lens_mm")}

    scene.camera=camera_objects["01-overview-southeast"]
    scene.render.engine='BLENDER_WORKBENCH'
    scene.render.resolution_x,scene.render.resolution_y=qa["resolution"]
    scene.render.resolution_percentage=100
    scene.render.image_settings.file_format="PNG"
    scene.render.image_settings.color_mode="RGB"
    scene.render.image_settings.compression=45
    scene.display.render_aa='32'
    scene.world=bpy.data.worlds.new("WP005_Neutral_Sky")
    scene.world.color=(0.46,0.54,0.64)
    scene.view_settings.view_transform="Standard"
    shading=scene.display.shading
    shading.light="STUDIO"
    shading.color_type="MATERIAL"
    shading.background_type="WORLD"
    shading.show_shadows=True
    shading.show_cavity=True
    shading.cavity_type="BOTH"
    shading.curvature_ridge_factor=1.04
    shading.curvature_valley_factor=0.75
    shading.show_object_outline=False
    return {"cameras":camera_objects,"qa_group":refs,"target":target,"camera_specs":specs}


def render_all(scene,review,folder):
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    initial=scene.camera
    try:
        for name in review["camera_specs"]:
            path=folder/(name+".png")
            if path.exists():
                raise FileExistsError(path)
            scene.camera=review["cameras"][name]
            scene.render.filepath=str(path)
            assert bpy.ops.render.render(write_still=True,scene=scene.name)=={"FINISHED"}
            assert path.stat().st_size>0
            print("RENDERED",path,flush=True)
    finally:
        scene.camera=initial
