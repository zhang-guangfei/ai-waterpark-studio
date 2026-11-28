"""Build and check the M-001 Blender asset in metres. Run with Blender's Python."""

import argparse
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import tessellate_polygon


PARAMETERS = Path(__file__).with_name("wp002-parameters.json")
ASSET_GROUPS = ("TOWER_STRUCTURE", "STAIRS", "RAILINGS", "ANCHORS")
QA_GROUPS = ("QA_REFERENCE", "QA_CAMERAS_LIGHTS")
SCENE_NAME = "WP002_M001_Tower"


def read_parameters(path=PARAMETERS):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def coordinates(vector):
    return [round(float(c), 5) for c in vector]


def box_geometry(bm, center, dimensions):
    transform = Matrix.Translation(center) @ Matrix.Diagonal((*dimensions, 1))
    bmesh.ops.create_cube(bm, size=1, matrix=transform)


def combine_boxes(name, blocks):
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    for center, dimensions in blocks:
        box_geometry(bm, center, dimensions)
    bm.to_mesh(mesh)
    bm.free()
    return mesh


def rect(x0, x1, y0, y1, z0, z1):
    return ((0.5*(x0+x1), 0.5*(y0+y1), 0.5*(z0+z1)), (x1-x0, y1-y0, z1-z0))


def tapered_prism(name, profile, low, high, axis):
    """Extrude a planar section across a constant-width stair or railing."""
    if axis == "X":
        verts = [(u, v, z) for v in (low, high) for u, z in profile]
    else:
        verts = [(v, u, z) for v in (low, high) for u, z in profile]
    faces = []
    count = len(profile)
    pairs = [(i, (i+1) % count) for i in range(count)]
    faces.extend((i, j, j+count, i+count) for i, j in pairs)
    planar = [Vector((u, z, 0)) for u, z in profile]
    for side, offset in ((planar, 0), (planar, count)):
        for triangle in tessellate_polygon([side]):
            faces.append(tuple(index+offset for index in triangle))
    center = Vector(verts[0])
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([Vector(v)-center for v in verts], [], faces)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.to_mesh(mesh)
    bm.free()
    return mesh, center


def collection(scene, name):
    group = bpy.data.collections.new(name)
    scene.collection.children.link(group)
    return group


class Tower:
    def __init__(self, p):
        if SCENE_NAME in bpy.data.scenes:
            raise ValueError(f"{SCENE_NAME} is already open. Use a separate test file to rebuild.")
        self.p = p
        self.scene = bpy.data.scenes.new(SCENE_NAME)
        units = self.scene.unit_settings
        units.system, units.length_unit, units.scale_length = 'METRIC', 'METERS', 1.0
        self.groups = {name: collection(self.scene, name) for name in ASSET_GROUPS+QA_GROUPS}
        self.paints = {}
        for label, rgb in p["palette"].items():
            color = (*rgb, 1)
            material = bpy.data.materials.new("WP002_"+label)
            material.diffuse_color = color
            material.use_nodes = True
            shader = next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
            shader.inputs["Base Color"].default_value = color
            shader.inputs["Roughness"].default_value = 0.75
            self.paints[label] = material
        self.posts = {}
        self.anchors = {}
        self.flights = []

    def object(self, group, name, data, position=(0,0,0), paint=None):
        obj = bpy.data.objects.new(name, data)
        self.groups[group].objects.link(obj)
        obj.location = position
        if paint:
            obj.data.materials.append(self.paints[paint])
        return obj

    def block(self, group, name, bounds, paint):
        center, dimensions = rect(*bounds)
        return self.object(group, name, combine_boxes(name, [((0,0,0), dimensions)]), center, paint)

    def prism(self, group, name, profile, low, high, axis, paint):
        mesh, center = tapered_prism(name, profile, low, high, axis)
        return self.object(group, name, mesh, center, paint)

    def platform(self, group, name, x0, x1, y0, y1, z):
        slab = self.p["deck_slab"]
        self.block(group, name, (x0,x1,y0+0.012,y1-0.012,z-slab,z), "deck")
        for side, a, b in (("South", y0, y0+0.085), ("North", y1-0.085, y1)):
            self.block(group, f"{name}_{side}_Fascia", (x0+0.02,x1-0.02,a,b,z-slab+0.035,z-0.035), "trim")

    def guard(self, label, start, end, support_floor):
        """Generate independent rail caps, glass-color panels and shared junction posts."""
        rail = self.p["rail"]
        axis = "X" if start[1] == end[1] else "Y"
        index = 0 if axis == "X" else 1
        a,b = start[index],end[index]
        fixed = start[1-index]
        length = abs(b-a)
        count = max(1, math.ceil(length/rail["max_bay"]))
        height, cap = rail["height"],rail["cap_width"]
        group = "RAILINGS"

        def sample(t):
            return (a+(b-a)*t, start[2]+(end[2]-start[2])*t)

        def strip(name, left, right, bottom, top, thickness, paint):
            u0,z0 = sample(left)
            u1,z1 = sample(right)
            section = [(u0,z0+bottom),(u1,z1+bottom),(u1,z1+top),(u0,z0+top)]
            self.prism(group, name, section, fixed-thickness/2, fixed+thickness/2, axis, paint)

        strip(label+"_Cap", 0, 1, height-cap, height, cap, "metal")
        for i in range(count+1):
            u,z = sample(i/count)
            x,y = (u,fixed) if axis == "X" else (fixed,u)
            base = support_floor(u,z)
            # Endpoint segments at the same XYZ floor share a single upright.
            key = (round(x,5),round(y,5),round(base,5))
            self.posts[key] = max(self.posts.get(key,0), z+height)
        for i in range(count):
            margin = (rail["post"]/2-rail["panel_post_lap"])/length
            left,right = i/count+margin,(i+1)/count-margin
            if left < right:
                strip(f"{label}_Panel_{i+1:02}", left,right,rail["panel_base"],
                      rail["panel_base"]+rail["panel_height"],0.036,"panel")

    def add_posts(self):
        half = self.p["rail"]["post"]/2
        for i, ((x,y,z),top) in enumerate(self.posts.items(),1):
            self.block("RAILINGS", f"Guard_Post_{i:03}", (x-half,x+half,y-half,y+half,z,top), "metal")

    def anchor(self, name, pos, heading, span, contract_width):
        obj = self.object("ANCHORS", name, None, pos)
        obj.empty_display_type = 'ARROWS'
        obj.empty_display_size = 0.45
        obj.rotation_euler.z = math.atan2(heading[1], heading[0])
        obj["opening_width_m"] = span
        obj["contract_width_m"] = contract_width
        obj["floor_datum_m"] = pos[2]
        self.anchors[name] = obj

    def geometry(self):
        p = self.p
        west = p["west_seam_x"]
        count = p["risers_per_flight"]
        pitch = p["tread_depth"]
        level = p["deck_z"]/p["flight_count"]
        rise = level/count
        run = (count-1)*pitch
        east = west+run
        turn = p["turn_depth"]
        outer_x, outer_y = p["footprint"]
        lanes = p["lanes_y"]
        s0,s1 = lanes[0]
        n0,n1 = lanes[1]
        edge = p["rail"]["edge_inset"]
        post = p["rail"]["post"]
        group = "TOWER_STRUCTURE"

        for i in range(p["flight_count"]):
            low,high = i*level,(i+1)*level
            y0,y1 = lanes[i%2]
            start,end = (east,west) if i%2==0 else (west,east)
            direction = 1 if end > start else -1
            nose = [(start,low+rise)]
            for k in range(1,count-1):
                x = start+direction*k*pitch
                nose.extend([(x,low+k*rise),(x,low+(k+1)*rise)])
            nose.append((end,high-rise))
            profile = [(start,max(0,low-p["stair_slab"])), *nose, (end,high-p["stair_slab"])]
            step = self.prism("STAIRS", f"Flight_{i+1:02}", profile, y0,y1,"X","concrete")
            self.flights.append((step,start,end,y0,y1,low,high))
            for side, y in (("S",y0+edge),("N",y1-edge)):
                def floor(u,z,first=start,last=end,lo=low,hi=high):
                    if abs(u-first)<1e-6:
                        return lo
                    if abs(u-last)<1e-6:
                        return hi
                    index = math.floor((abs(u-first)+1e-8)/pitch)
                    return lo+(index+1)*rise
                self.guard(f"Flight_{i+1:02}_{side}", (start,y,low+rise),(end,y,high),floor)

        bearing = p["stair_foot_bearing"]
        foot_x = east-bearing["setback"]
        self.block(group, "Stair_Entry_Foot_Bearing",
                   (foot_x-bearing["length"],foot_x,s0+bearing["edge_inset"],
                    s1-bearing["edge_inset"],0,bearing["height"]), "beam")
        floor_at_level = lambda _u,z: z
        for i, z in enumerate((level,2*level,3*level),1):
            name = f"Turn_{i:02}"
            x0,x1,seam = (0,west,west) if i%2 else (east,east+turn,east)
            outside = x0+edge if i%2 else x1-edge
            self.platform("STAIRS", name, x0,x1,s0,n1,z)
            for side,y in (("S",s0+edge),("N",n1-edge)):
                self.guard(f"{name}_{side}",(seam,y,z),(outside,y,z),floor_at_level)
            self.guard(name+"_Outer",(outside,s0+edge,z),(outside,n1-edge,z),floor_at_level)
            self.guard(name+"_Divider",(seam,s1-edge,z),(seam,n0+edge,z),floor_at_level)

        self.platform(group,"Tower_Top_Deck",east,outer_x,-outer_y,0,p["deck_z"])
        top = p["deck_z"]
        left,right = east+edge,outer_x-edge
        south,north = -outer_y+edge,-edge
        slide = p["slide"]
        opening = (slide["opening_width"]+post)/2
        slide1,slide2 = slide["y"]-opening,slide["y"]+opening
        deck_guards = [
            ("South",(left,south),(right,south)),("North",(left,north),(right,north)),
            ("West_S",(left,south),(left,n0+edge)),("West_N",(left,n1-edge),(left,north)),
            ("East_S",(right,south),(right,slide1)),("East_N",(right,slide2),(right,north)),
            ("Joint_S",(east,n0+edge),(left,n0+edge)),
            ("Joint_N",(east,n1-edge),(left,n1-edge)),
        ]
        for name,start,end in deck_guards:
            self.guard("Deck_"+name,(*start,top),(*end,top),floor_at_level)
        self.add_posts()

        for i, (x,y) in enumerate(p["west_column_xy"],1):
            half = p["west_column_size"]/2
            self.block(group,f"West_Column_{i:02}",(x-half,x+half,y-half,y+half,0,3*level-p["deck_slab"]),"concrete")
        self.block(group,"West_Turn_Beam_01",(0.14,0.54,s0+0.08,n1-0.08,level-0.55,level-p["deck_slab"]),"beam")
        self.block(group,"West_Turn_Beam_03",(0.14,0.54,s0+0.08,n1-0.08,3*level-0.55,3*level-p["deck_slab"]),"beam")
        for i,(x,y) in enumerate(p["mid_support_xy"],1):
            half = p["column_size"]/2
            self.block(group,f"Mid_Column_{i:02}",(x-half,x+half,y-half,y+half,0,2*level-p["deck_slab"]),"concrete")
        self.block(group,"Mid_Turn_Beam",(east+turn-0.40,east+turn,s0+0.07,n1+0.50,2*level-0.57,2*level-p["deck_slab"]),"beam")

        roof = p["roof"]
        for kind, points, ceiling in (
            ("Roof",p["roof_column_xy"],roof["soffit"]-roof["beam_depth"]),
            ("Deck",p["deck_column_xy"],top-p["deck_slab"]),
        ):
            half = p["column_size"]/2
            for i,(x,y) in enumerate(points,1):
                self.block(group,f"{kind}_Column_{i:02}",(x-half,x+half,y-half,y+half,0,ceiling),"concrete")
        for i,y in enumerate((-13.27,-8.75,-0.69),1):
            self.block(group,f"Deck_Transfer_Beam_{i:02}",(east+0.06,outer_x-0.10,y-0.16,y+0.16,top-0.68,top-p["deck_slab"]),"beam")
        x0,x1,y0,y1 = roof["bounds_xy"]
        soffit = roof["soffit"]
        for i,(x,y) in enumerate(p["roof_column_xy"][:2],1):
            self.block(group,f"Roof_Beam_{i:02}",(x-0.18,x+0.18,y-0.22,p["roof_column_xy"][i+1][1]+0.22,
                       soffit-roof["beam_depth"],soffit),"beam")
        for i,(lo,hi,base,height,material) in enumerate([
            (0,0,soffit,roof["fascia_height"],"concrete"),
            (0.16,0.16,soffit+roof["fascia_height"],roof["step_height"],"roof"),
            (0.48,0.48,soffit+roof["fascia_height"]+roof["step_height"],roof["crown_height"],"roof"),
        ],1):
            self.block(group,f"Roof_Tier_{i:02}",(x0+lo,x1-lo,y0+hi,y1-hi,base,base+height),material)

        self.anchor("stair_entry",(east,(s0+s1)/2,0),(-1,0,0),s1-s0-2*edge-post,1.8)
        self.anchor("tower_landing",(east,(n0+n1)/2,top),(1,0,0),n1-n0-2*edge-post,1.8)
        self.anchor("slide_entry",(outer_x,slide["y"],top),(1,0,0),slide["opening_width"],slide["inner_width"])

    def references(self, source):
        qa = self.p["qa"]
        reference = "QA_REFERENCE"
        self.block(reference,"QA_Ground",(*qa["ground_bounds"],-0.08,0),"ground")
        if source:
            player = source.objects["WP-010_Player_Proxy"].data.copy()
            cube = source.objects["Scale_Reference_1m"].data.copy()
            player.materials.clear()
            cube.materials.clear()
        else:
            player = combine_boxes("QA_Player_Mesh",qa["player_blocks"])
            cube = combine_boxes("QA_Cube_Mesh",[((0,0,0),(1,1,1))])
        proxy = self.object(reference,"QA_WP010_Player",player,qa["player_location"],"player")
        proxy.rotation_euler.z = math.pi
        self.object(reference,"QA_1m_Cube",cube,qa["cube_location"],"reference")
        x,y,z = self.anchors["slide_entry"].location
        # Two painted alignment ticks mark the aperture without crossing it.
        for i,offset in enumerate((-0.75,0.75),1):
            self.block(reference,f"QA_Interface_Tick_{i:02}",(x-0.52,x-0.03,y+offset-0.018,y+offset+0.018,z,z+0.009),"trim")

    def presentation(self):
        for name, spec in self.p["cameras"].items():
            data = bpy.data.cameras.new(name)
            camera = self.object("QA_CAMERAS_LIGHTS",name,data,spec["position"])
            camera.rotation_euler = (Vector(spec["target"])-camera.location).to_track_quat('-Z','Y').to_euler()
            if "ortho" in spec:
                data.type = 'ORTHO'
                data.ortho_scale = spec["ortho"]
            else:
                data.lens = spec["lens"]
        s = self.scene
        s.camera = self.groups["QA_CAMERAS_LIGHTS"].objects["05-overview-45"]
        world = bpy.data.worlds.new("WP002_Studio_Background")
        world.color = self.p["qa"]["background"]
        s.world = world
        s.render.engine = 'BLENDER_WORKBENCH'
        s.render.resolution_x,s.render.resolution_y = self.p["qa"]["resolution"]
        s.render.resolution_percentage = 100
        s.render.image_settings.file_format = 'PNG'
        s.render.image_settings.color_mode = 'RGB'
        s.render.image_settings.compression = 35
        s.display.render_aa = '32'
        studio_style(s.display.shading)
        s.view_settings.view_transform = 'Standard'

    def build(self, source=None):
        self.geometry()
        self.references(source)
        self.presentation()
        return self


def studio_style(shading):
    shading.light = 'STUDIO'
    shading.color_type = 'MATERIAL'
    shading.background_type = 'WORLD'
    shading.show_shadows = True
    shading.show_cavity = True
    shading.cavity_type = 'BOTH'
    shading.curvature_ridge_factor = 1.20
    shading.curvature_valley_factor = 0.85
    shading.show_object_outline = True
    shading.object_outline_color = (0.16,0.20,0.25)


def activate(scene):
    window = bpy.context.window
    window.scene = scene
    window.view_layer.update()
    for area in window.screen.areas:
        if area.type == 'VIEW_3D':
            space = area.spaces.active
            studio_style(space.shading)
            space.overlay.show_floor = False
            space.overlay.show_axis_x = False
            space.overlay.show_axis_y = False
            space.overlay.show_extras = False
            view = space.region_3d
            view.view_location = (6,-7,5)
            view.view_rotation = Vector((19,-19,13)).to_track_quat('Z','Y')
            view.view_perspective = 'ORTHO'
            view.view_distance = 25
            area.tag_redraw()


def build(p=None, source=None):
    tower = Tower(p or read_parameters()).build(source)
    activate(tower.scene)
    return tower


def asset_objects(tower):
    return [obj for name in ASSET_GROUPS for obj in tower.groups[name].objects]


def bbox(objs):
    vertices = [obj.matrix_world @ v.co for obj in objs if obj.type == 'MESH' for v in obj.data.vertices]
    return [[min(p[i] for p in vertices) for i in range(3)], [max(p[i] for p in vertices) for i in range(3)]]


def equals(actual, expected, tolerance=0.0001):
    return len(actual) == len(expected) and all(abs(x-y) <= tolerance for x,y in zip(actual,expected))


def bvh(meshes):
    verts, faces = [], []
    for obj in meshes:
        faces.extend(tuple(len(verts)+i for i in face.vertices) for face in obj.data.polygons)
        verts.extend(obj.matrix_world @ v.co for v in obj.data.vertices)
    return BVHTree.FromPolygons(verts,faces)


def check_mesh(obj, depsgraph):
    effective = obj.evaluated_get(depsgraph)
    mesh = effective.to_mesh()
    mesh.calc_loop_triangles()
    seen = set()
    for face in mesh.polygons:
        points = tuple(sorted(tuple(round(v,5) for v in mesh.vertices[i].co) for i in face.vertices))
        if points in seen or face.area < 1e-8:
            raise ValueError(f"Duplicate or degenerate polygon on {obj.name}")
        seen.add(points)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    closed_outward = bm.calc_volume(signed=True) > 0 and all(
        edge.is_manifold and edge.is_contiguous for edge in bm.edges
    )
    bm.free()
    triangles = len(mesh.loop_triangles)
    effective.to_mesh_clear()
    if not closed_outward or obj.matrix_world.to_3x3().determinant() <= 0:
        raise ValueError(f"Unclosed mesh, winding, or negative transform on {obj.name}")
    return triangles


def check_tower(tower):
    p = tower.p
    qa = p["qa"]
    s = tower.scene
    bpy.context.view_layer.update()
    objs = asset_objects(tower)
    meshes = [obj for obj in objs if obj.type == 'MESH']
    bounds_low,bounds_high = bbox(meshes)
    assert equals(bounds_low,(0,-p["footprint"][1],0)) and equals(bounds_high[:2],(p["footprint"][0],0)), (bounds_low,bounds_high)
    assert (s.unit_settings.system,s.unit_settings.length_unit,s.unit_settings.scale_length) == ("METRIC","METERS",1)
    assert abs(bbox([s.objects["Tower_Top_Deck"]])[1][2]-p["deck_z"]) < 1e-5
    ref = tower.groups["QA_REFERENCE"]
    assert equals(ref.objects["QA_1m_Cube"].dimensions,(1,1,1))
    proxy_bounds = bbox([ref.objects["QA_WP010_Player"]])
    assert abs(proxy_bounds[0][2]) < 1e-5 and abs(proxy_bounds[1][2]-qa["player_height"]) < 1e-5
    assert abs(s.objects["09-eye-height"].location.z-qa["eye"]) < 1e-5

    depsgraph = bpy.context.evaluated_depsgraph_get()
    triangles = sum(check_mesh(obj,depsgraph) for obj in meshes)
    acceleration = bvh([*meshes,ref.objects["QA_Ground"]])
    down,up = (0,0,-1),(0,0,1)

    def probe(a,b,z_at,offset_axis):
        minimum = math.inf
        count = max(1,math.ceil(math.dist(a,b)/0.10))
        for i in range(count+1):
            f = i/count
            x,y = [u+(v-u)*f for u,v in zip(a,b)]
            expected = z_at(f)
            for offset in (-qa["probe_radius"],0,qa["probe_radius"]):
                xx,yy = (x+offset,y) if offset_axis == "X" else (x,y+offset)
                point,_,_,_ = acceleration.ray_cast((xx,yy,expected+0.065),down,0.13)
                if point is None or abs(point.z-expected) > 0.0002:
                    raise ValueError(f"No continuous floor at {(xx,yy,expected)}")
                _,_,_,clear = acceleration.ray_cast((xx,yy,point.z+0.002),up,30)
                if clear is not None:
                    headroom = clear+0.002
                    minimum = min(minimum,headroom)
                    if headroom < qa["min_headroom"]-1e-5:
                        raise ValueError(f"Headroom {headroom:.3f} m at {(xx,yy,expected)}")
        return None if math.isinf(minimum) else round(minimum,4)

    def flat(a,b,z,offset_axis):
        return probe(a,b,lambda _:z,offset_axis)

    def limits(obj, axis):
        return [limit[axis] for limit in bbox([obj])]

    results = []
    for i,(obj,start,end,y0,y1,low,high) in enumerate(tower.flights,1):
        center=(y0+y1)/2
        count=p["risers_per_flight"]
        pitch=p["tread_depth"]
        rise=(high-low)/count
        direction=1 if end > start else -1
        run=abs(end-start)
        station_x=sorted({round((obj.matrix_world @ v.co).x,5) for v in obj.data.vertices})
        assert len(station_x)==count and equals([b-a for a,b in zip(station_x,station_x[1:])],[pitch]*(count-1))
        # Read every tread at its centre, then append the landing as the final rise.
        stations=[start+direction*(j+0.5)*pitch for j in range(count-1)]
        sampled=[low]
        for j,x in enumerate(stations,1):
            z=low+j*rise
            point,_,_,_ = acceleration.ray_cast((x,center,z+0.07),down,0.14)
            assert point is not None
            sampled.append(point.z)
        landing_x=end+direction*0.015
        point,_,_,_=acceleration.ray_cast((landing_x,center,high+0.07),down,0.14)
        assert point is not None
        sampled.append(point.z)
        assert equals([b-a for a,b in zip(sampled,sampled[1:])],[rise]*count)
        width_obstacles = [o for o in tower.groups["RAILINGS"].objects if o.name.startswith("Guard_Post_")
                           and min(start,end)-0.051 <= o.location.x <= max(start,end)+0.051
                           and low-0.001 <= bbox([o])[0][2] < high-0.001]
        south=[limits(o,1)[1] for o in width_obstacles if y0-0.001 <= o.location.y < center]
        north=[limits(o,1)[0] for o in width_obstacles if center < o.location.y <= y1+0.001]
        width=min(north)-max(south)
        assert abs(width-p["stair_clear_width"]) < 0.0001, (obj.name,width)
        minimums=[]
        for j,x in enumerate(stations,1):
            half=pitch/2-0.005
            minimums.append(flat((x-half,center),(x+half,center),sampled[j],"Y"))
        headroom=min((value for value in minimums if value is not None),default=None)
        results.append({"flight":obj.name,"start":coordinates((start,center,low)),"end":coordinates((end,center,high)),
                        "risers":count,"treads":len(stations),"rise_m":rise,"tread_m":pitch,"run_m":round(run,4),
                        "clear_width_m":round(width,4),"min_headroom_m":headroom})

    turns=[]
    for index in range(3):
        previous,next_flight=results[index:index+2]
        seam, y0, z=previous["end"]
        y1=next_flight["start"][1]
        turn=tower.scene.objects[f"Turn_{index+1:02}"]
        xlow,xhigh=limits(turn,0)
        pivot=(xlow+xhigh)/2
        route=[flat((seam+(pivot-seam)*0.01,y0),(pivot,y0),z,"Y"),
               flat((pivot,y0),(pivot,y1),z,"X"),
               flat((pivot,y1),(seam+(pivot-seam)*0.01,y1),z,"Y")]
        nearby_posts=[o for o in tower.groups["RAILINGS"].objects if o.name.startswith("Guard_Post_")
                      and abs(bbox([o])[0][2]-z)<0.0001]
        if index%2==0:
            outside_clear=max(limits(o,0)[1] for o in nearby_posts if o.location.x<0.15)
            columns=[o for o in meshes if o.name.startswith("West_Column_") and bbox([o])[1][2]>z+0.001]
            depth=seam-max([outside_clear]+[limits(o,0)[1] for o in columns])
        else:
            outside_clear=min(limits(o,0)[0] for o in nearby_posts if o.location.x>xhigh-0.15)
            depth=outside_clear-seam
        assert depth >= p["stair_clear_width"]
        turns.append({"platform":turn.name,"level_m":z,"physical_depth_m":round(xhigh-xlow,4),
                      "clear_turn_depth_m":round(depth,4),"min_headroom_m":min((v for v in route if v is not None),default=None)})
    entry_x,entry_y,_=results[0]["start"]
    flat((7.65,-15.15),(7.65,entry_y),0,"X")
    flat((7.65,entry_y),(entry_x+0.01,entry_y),0,"Y")
    x,y,z=results[-1]["end"]
    slide=tower.anchors["slide_entry"]
    deck_checks=[flat((x+0.01,y),(9.18,y),z,"Y"),
                 flat((9.18,y),(9.18,slide.location.y),z,"X"),
                 flat((9.18,slide.location.y),(slide.location.x-0.01,slide.location.y),z,"Y")]
    aperture_posts=[o for o in tower.groups["RAILINGS"].objects if o.name.startswith("Guard_Post_")
                    and abs(o.location.x-(slide.location.x-p["rail"]["edge_inset"]))<0.001
                    and abs(bbox([o])[0][2]-z)<0.001]
    opening_high=min(limits(o,1)[0] for o in aperture_posts if o.location.y>slide.location.y)
    opening_low=max(limits(o,1)[1] for o in aperture_posts if o.location.y<slide.location.y)
    opening_width=opening_high-opening_low
    assert abs(opening_width-p["slide"]["opening_width"])<0.0001
    for i in range(1,10):
        yy=opening_low+opening_width*i/10
        for dz in (0.04,0.40,0.80,1.08):
            point,_,_,_=acceleration.ray_cast((11.55,yy,z+dz),(1,0,0),0.55)
            assert point is None, (point,yy,dz)
    return {"bounds_m":[coordinates(bounds_low),coordinates(bounds_high)],"mesh_count":len(meshes),
            "asset_object_count":len(objs),"triangles":triangles,"flights":results,"turns":turns,
            "deck_route_min_headroom_m":min(v for v in deck_checks if v is not None),
            "measured_slide_opening_m":round(opening_width,4),"headroom_probe_radius_m":qa["probe_radius"],
            "clearance_sample_step_m":0.1}


def interface_data(tower):
    bpy.context.view_layer.update()
    specs={}
    for name,obj in tower.anchors.items():
        pos = obj.matrix_world.translation
        forward = obj.matrix_world.to_quaternion() @ Vector((1,0,0))
        up = obj.matrix_world.to_quaternion() @ Vector((0,0,1))
        ox,oy,oz = tower.p["axes"]["godot_world_offset"]
        specs[name]={"blender_local_m":coordinates(pos),"blender_rotation_xyz_deg":coordinates(
                     [math.degrees(v) for v in obj.rotation_euler]),"blender_forward":coordinates(forward),
                     "blender_up":coordinates(up),"glb_local_m":coordinates((pos.x,pos.z,-pos.y)),
                     "glb_forward":coordinates((forward.x,forward.z,-forward.y)),"glb_up":[0,1,0],
                     "planned_godot_world_m":coordinates((ox+pos.x,oy+pos.z,oz-pos.y)),
                     "clear_opening_width_m":round(obj["opening_width_m"],4),
                     "contract_inner_width_m":round(obj["contract_width_m"],4),
                     "floor_or_channel_datum_m":obj["floor_datum_m"]}
    specs["slide_entry"]["reserved_wall_thickness_each_side_m"]=tower.p["slide"]["sidewall_allowance"]
    return {"units":"m","blender_asset_origin":"northwest ground corner; +X east, +Y north, +Z up",
            "anchor_local_axes":"+X forward; +Z up in Blender",
            "glb_conversion":"(x,z,-y); apply only Godot world offset for planned placement",
            "anchors":specs}


def verify_glb(tower,path,anchors,triangles):
    with path.open("rb") as stream:
        import struct
        magic,version,total=struct.unpack("<4sII",stream.read(12))
        length,kind=struct.unpack("<I4s",stream.read(8))
        assert (magic,version,total,kind)==(b"glTF",2,path.stat().st_size,b"JSON")
        gltf=json.loads(stream.read(length))
    for name,spec in anchors["anchors"].items():
        indexes=[i for i,n in enumerate(gltf["nodes"]) if n.get("name")==name]
        assert len(indexes)==1 and indexes[0] in gltf["scenes"][gltf["scene"]]["nodes"]
        node=gltf["nodes"][indexes[0]]
        assert equals(node["translation"],spec["glb_local_m"])
        x,y,z,w=node.get("rotation",(0,0,0,1))
        rotation=Quaternion((w,x,y,z))
        assert equals(rotation @ Vector((1,0,0)),spec["glb_forward"])
        # glTF exporter changes each object's local frame to Y-up.
        assert equals(rotation @ Vector((0,1,0)),spec["glb_up"])
    test=bpy.data.scenes.new("QA_WP002_GLB_Reimport")
    test.unit_settings.system='METRIC'
    test.unit_settings.scale_length=1
    window=bpy.context.window
    window.scene=test
    assert bpy.ops.import_scene.gltf(filepath=str(path)) == {'FINISHED'}
    window.view_layer.update()
    imported=list(test.objects)
    expected=asset_objects(tower)
    assert len(imported)==len(expected)
    assert sum(o.type == "EMPTY" for o in imported) == len(anchors["anchors"])
    assert all(o.type in {'MESH','EMPTY'} for o in imported)
    # Blender data-block names may acquire suffixes while the source scene is open.
    originals={o.name:o for o in expected}
    for obj in imported:
        source=originals.get(obj.name)
        if source is None:
            source=originals[obj.name.rsplit(".",1)[0]]
        assert obj.type==source.type and equals(obj.matrix_world.translation,source.matrix_world.translation)
        if obj.type=="MESH":
            assert all(equals(a,b) for a,b in zip(bbox([obj]),bbox([source])))
        else:
            assert equals(obj.matrix_world.to_quaternion() @ Vector((1,0,0)),
                          source.matrix_world.to_quaternion() @ Vector((1,0,0)))
            for key in ("opening_width_m","contract_width_m","floor_datum_m"):
                assert abs(obj[key]-source[key])<0.0001
    count=0
    for obj in imported:
        if obj.type=="MESH":
            obj.data.calc_loop_triangles()
            count+=len(obj.data.loop_triangles)
    assert count==triangles,(count,triangles)
    window.scene=tower.scene
    return {"scene":test.name,"objects":len(imported),"meshes":sum(o.type=='MESH' for o in imported),
            "triangles":count,"bounds_m":[coordinates(p) for p in bbox(imported)],"glb_root_anchors":3,
            "anchor_local_axes_and_extras_verified":True,"export_bytes":path.stat().st_size}


def output(tower,root,version,render):
    blender=root/"assets"/"blender"
    exports=root/"assets"/"exports"
    renders=root/"qa"/"screenshots"/"wp-002"
    for folder in (blender,exports,renders):
        folder.mkdir(parents=True,exist_ok=True)
    report=check_tower(tower)
    anchors=interface_data(tower)
    objs=asset_objects(tower)
    for obj in bpy.context.selected_objects:
        obj.select_set(False)
    for obj in objs:
        obj.select_set(True)
    glb=exports/f"wp-002-tower-blockout-{version}.glb"
    assert bpy.ops.export_scene.gltf(filepath=str(glb),export_format='GLB',use_selection=True,
                                    export_yup=True,export_extras=True,export_cameras=False,export_lights=False)=={'FINISHED'}
    for obj in objs:
        obj.select_set(False)
    blend=blender/f"wp-002-tower-blockout-{version}.blend"
    assert bpy.ops.wm.save_as_mainfile(filepath=str(blend),compress=True,copy=True)=={'FINISHED'}
    report["reimport"]=verify_glb(tower,glb,anchors,report["triangles"])
    report["blender_version"]=bpy.app.version_string
    report["render_engine"]=tower.scene.render.engine
    report["resolution"]=tower.p["qa"]["resolution"]
    write_json(exports/"wp-002-anchors.json",anchors)
    write_json(root/"qa"/f"wp-002-geometry-{version}.json",report)
    print(json.dumps(report,ensure_ascii=False),flush=True)
    if render:
        for name in tower.p["cameras"]:
            tower.scene.camera=tower.groups["QA_CAMERAS_LIGHTS"].objects[name]
            tower.scene.render.filepath=str(renders/f"{name}.png")
            assert bpy.ops.render.render(write_still=True,scene=tower.scene.name)=={'FINISHED'}
            print(f"RENDERED {name}",flush=True)
        tower.scene.camera=tower.groups["QA_CAMERAS_LIGHTS"].objects["05-overview-45"]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True,help="Directory for this build; use a new output directory to retain previous versions.")
    parser.add_argument("--parameters",type=Path,default=PARAMETERS)
    parser.add_argument("--version",default="v02")
    parser.add_argument("--no-render",action="store_true")
    args=parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    output_root=args.output.resolve()
    for relative in (f"assets/blender/wp-002-tower-blockout-{args.version}.blend",
                     f"assets/exports/wp-002-tower-blockout-{args.version}.glb",
                     "assets/exports/wp-002-anchors.json", "qa/screenshots/wp-002/01-front.png"):
        if (output_root/relative).exists():
            raise FileExistsError(output_root/relative)
    if any(list(s.objects) for s in bpy.data.scenes):
        raise RuntimeError("Use the command-line build with a blank Blender session (see the acceptance report).")
    old_scenes=list(bpy.data.scenes)
    tower=build(read_parameters(args.parameters))
    for scene in old_scenes:
        bpy.data.scenes.remove(scene)
    output(tower,output_root,args.version,not args.no_render)


if __name__ == "__main__":
    main()
