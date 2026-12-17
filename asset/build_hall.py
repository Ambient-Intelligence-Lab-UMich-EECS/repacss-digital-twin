"""Blender 5.3 background build of the contained aisle and Cycles still."""

import json
import math
import struct
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contract import CAD, ROOT, read_stl
from scene import load_layout, signature
from scene.geometry import FINISH, assembly, parts
from scene.mesh import triangles

SOURCE = CAD / "hall"
OUTPUT = ROOT / "build/asset"


def finishes():
    result = {}
    for name, (r, g, b, metal, rough, emission, alpha) in FINISH.items():
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        shader = mat.node_tree.nodes["Principled BSDF"]
        for key, value in {"Base Color": (r, g, b, 1), "Metallic": metal, "Roughness": rough,
                           "Alpha": alpha}.items():
            shader.inputs[key].default_value = value
        if emission:
            shader.inputs["Emission Color"].default_value = (r, g, b, 1)
            shader.inputs["Emission Strength"].default_value = emission
        if alpha < 1:
            mat.surface_render_method = "BLENDED"
        if name == "aluminium":
            shader.inputs["Anisotropic"].default_value = .42
        if name in ("concrete", "pipe", "powder"):
            tree = mat.node_tree
            grain = tree.nodes.new("ShaderNodeTexNoise")
            grain.inputs["Scale"].default_value = 240 if name == "concrete" else 460
            bump = tree.nodes.new("ShaderNodeBump")
            bump.inputs["Strength"].default_value = .18
            bump.inputs["Distance"].default_value = .001
            tree.links.new(grain.outputs["Fac"], bump.inputs["Height"])
            tree.links.new(bump.outputs["Normal"], shader.inputs["Normal"])
        result[name] = mat
    return result


def from_cad(key, record):
    points, faces = read_stl(SOURCE / (key+".stl"), record["stl_sha256"])
    if len(faces) != sum(record["triangles"]):
        raise ValueError("Stale CAD part "+key)
    groups, start = {}, 0
    for mat, count in zip(record["materials"], record["triangles"], strict=True):
        # The STEP and STL have the full grille. Rebuild it with nodes for export.
        if mat != "mesh":
            groups.setdefault(mat, (points, []))[1].extend(faces[start:start+count])
        start += count
    return groups


def make_object(key, groups, mats):
    points, faces, slots = [], [], []
    for index, (mat, (verts, tris)) in enumerate(groups.items()):
        indices = {}
        for tri in tris:
            for i in tri:
                if i not in indices:
                    indices[i] = len(points)
                    points.append(verts[i])
            faces.append(tuple(indices[i] for i in tri))
            slots.append(index)
    mesh = bpy.data.meshes.new(key)
    mesh.from_pydata(points, [], faces)
    for mat in groups:
        mesh.materials.append(mats[mat])
    mesh.polygons.foreach_set("material_index", slots)
    mesh.update()
    obj = bpy.data.objects.new(key, mesh)
    bpy.context.collection.objects.link(obj)
    return obj


def activate(obj):
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)


def repeat(obj, arrays):
    """Instance a seed on one or two perpendicular lines. Realize once per prototype."""
    group = bpy.data.node_groups.new(obj.name+" array", "GeometryNodeTree")
    for direction in ("INPUT", "OUTPUT"):
        group.interface.new_socket(name="Geometry", in_out=direction, socket_type="NodeSocketGeometry")
    new, link = group.nodes.new, group.links.new
    geometry = new("NodeGroupInput").outputs["Geometry"]
    for count, step in arrays:
        line = new("GeometryNodeMeshLine")
        line.mode = "OFFSET"
        line.inputs["Count"].default_value = count
        line.inputs["Start Location"].default_value = (0, 0, 0)
        line.inputs["Offset"].default_value = step
        scatter = new("GeometryNodeInstanceOnPoints")
        link(line.outputs["Mesh"], scatter.inputs["Points"])
        link(geometry, scatter.inputs["Instance"])
        geometry = scatter.outputs["Instances"]
    realize = new("GeometryNodeRealizeInstances")
    link(geometry, realize.inputs["Geometry"])
    link(realize.outputs["Geometry"], new("NodeGroupOutput").inputs["Geometry"])
    activate(obj)
    modifier = obj.modifiers.new("Repeat detail", "NODES")
    modifier.node_group = group
    bpy.ops.object.modifier_apply(modifier=modifier.name)


def prototype(key, shapes, record, mats):
    from dataclasses import replace

    groups = from_cad(key, record) if record else triangles([s for s in shapes if not s.arrays])
    obj = make_object(key, groups, mats)
    if record:
        activate(obj)
        bevel = obj.modifiers.new("Edge finish", "BEVEL")
        bevel.width, bevel.segments, bevel.limit_method = .00065, 2, "ANGLE"
        bpy.ops.object.modifier_apply(modifier=bevel.name)
    extras = []
    for shape in shapes:
        if shape.arrays:
            seed = make_object(key+"-"+shape.material, triangles([replace(shape, arrays=())]), mats)
            repeat(seed, shape.arrays)
            extras.append(seed)
    if extras:
        activate(obj)
        for child in extras:
            child.select_set(True)
        bpy.ops.object.join()
    return obj


def bake(objects):
    # Bake the floor and walls with all hall contents present as occluders.
    atlas = bpy.data.images.new("HallAO", width=2048, height=2048, alpha=False)
    atlas.colorspace_settings.name = "Non-Color"
    group = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
    group.interface.new_socket(name="Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
    activate(objects[0])
    for obj in objects:
        obj.select_set(True)
        for slot in obj.material_slots:
            mat = slot.material.copy()
            slot.material = mat
            tree = mat.node_tree
            node = tree.nodes.new("ShaderNodeGroup")
            node.node_tree = group
            tex = tree.nodes.new("ShaderNodeTexImage")
            tex.image = atlas
            tree.links.new(tex.outputs["Color"], node.inputs["Occlusion"])
            tree.nodes.active = tex
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(65), island_margin=.006)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.bake(type="AO", margin=5, use_clear=True)
    atlas.filepath_raw = str(OUTPUT / "hall_ao.png")
    atlas.file_format = "PNG"
    atlas.save()


def render(scene, view):
    for x in (-3, 0, 3):
        for y in (-3.6, 0, 3.6):
            bpy.ops.object.light_add(type="AREA", location=(x, y, 3.46))
            light = bpy.context.object.data
            light.energy, light.size = 94, 1.25
    for y in (-2, 0, 2):
        bpy.ops.object.light_add(type="AREA", location=(0, y, 2.13))
        light = bpy.context.object.data
        light.energy, light.size = 28, .85
    bpy.ops.object.camera_add(location=view["eye"])
    scene.camera = camera = bpy.context.object
    camera.rotation_euler = (Vector(view["look"])-camera.location).to_track_quat("-Z", "Y").to_euler()
    camera.data.sensor_fit = "VERTICAL"
    camera.data.lens = camera.data.sensor_height / (2*math.tan(math.radians(view["verticalFov"])/2))
    camera.data.clip_start = .015
    scene.render.resolution_x, scene.render.resolution_y = 1600, 1200
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(OUTPUT / "hall_render.png")
    scene.cycles.samples = 48
    bpy.ops.render.render(write_still=True)


def build():
    layout = load_layout()
    source = json.loads((SOURCE / "parts.json").read_text(encoding="utf-8"))
    if source["layout_sha256"] != signature() or set(source["parts"]) != set(parts(layout)):
        raise ValueError("Rebuild the hall CAD set")
    OUTPUT.mkdir(exist_ok=True, parents=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.render.engine = "CYCLES"
    scene.cycles.device, scene.cycles.samples, scene.cycles.seed = "CPU", 12, 37
    scene.world = bpy.data.worlds.new("Hall")
    scene.world.color = (.28, .3, .33)
    mats = finishes()
    shapes, instances = assembly(layout)
    prototypes = {k: prototype(k, v, source["parts"].get(k), mats) for k, v in shapes.items()}
    used, static = set(), []
    for item in instances:
        key = item["part"]
        obj = prototypes[key]
        if key in used:
            obj = bpy.data.objects.new(item["id"], obj.data)
            bpy.context.collection.objects.link(obj)
        used.add(key)
        obj.name = item["id"]
        obj.location = item["at"]
        obj.rotation_euler.z = math.pi if item["flip"] else 0
        for prop in ("id", "part", "layer", "parent", "u"):
            if prop in item:
                obj[prop] = item[prop]
        obj["layout_sha256"] = signature()
        if key in ("floor", "walls"):
            static.append(obj)
    bake(static)
    output = OUTPUT / "hall.glb"
    bpy.ops.export_scene.gltf(filepath=str(output), export_format="GLB", export_yup=True,
                              export_extras=True, export_animations=False, export_cameras=False)
    raw = output.read_bytes()
    size, = struct.unpack_from("<I", raw, 12)
    gltf = json.loads(raw[20:20+size])
    if not any("occlusionTexture" in m for m in gltf["materials"]):
        raise ValueError("Missing Cycles AO atlas")
    render(scene, layout["camera"])


if __name__ == "__main__":
    build()
