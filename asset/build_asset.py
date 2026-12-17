"""Build the GLB and the reference render with Blender 5 in background mode."""

import json
import math
import struct
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contract import CAD, ROOT, load, read_stl, signature, with_cad

OUTPUT = ROOT / "build/asset"


def finishes(spec, atlas):
    # The glTF exporter reads an Occlusion input from this node group.
    output = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
    output.interface.new_socket(name="Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
    result = {}
    for name, (r, g, b, metallic, roughness) in spec["materials"].items():
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        tree = mat.node_tree
        shader = tree.nodes["Principled BSDF"]
        shader.inputs["Base Color"].default_value = (r, g, b, 1)
        shader.inputs["Metallic"].default_value = metallic
        shader.inputs["Roughness"].default_value = roughness
        ao = tree.nodes.new("ShaderNodeGroup")
        ao.node_tree = output
        tex = tree.nodes.new("ShaderNodeTexImage")
        tex.image = atlas
        tree.links.new(tex.outputs["Color"], ao.inputs["Occlusion"])
        tree.nodes.active = tex
        result[name] = mat
    return result


def guide_marks(obj, material):
    """Add a row of raised index marks to the front of the base."""
    group = bpy.data.node_groups.new("Guide marks", "GeometryNodeTree")
    for direction in ("INPUT", "OUTPUT"):
        group.interface.new_socket(name="Geometry", in_out=direction, socket_type="NodeSocketGeometry")
    new = group.nodes.new
    link = group.links.new
    line = new("GeometryNodeMeshLine")
    line.mode = "OFFSET"
    line.inputs["Count"].default_value = 9
    line.inputs["Start Location"].default_value = (-0.061, -0.034, 0.01835)
    line.inputs["Offset"].default_value = (0.003, 0, 0)
    cube = new("GeometryNodeMeshCube")
    cube.inputs["Size"].default_value = (0.001, 0.007, 0.0007)
    marks = new("GeometryNodeInstanceOnPoints")
    link(line.outputs["Mesh"], marks.inputs["Points"])
    link(cube.outputs["Mesh"], marks.inputs["Instance"])
    realize = new("GeometryNodeRealizeInstances")
    link(marks.outputs["Instances"], realize.inputs["Geometry"])
    finish = new("GeometryNodeSetMaterial")
    link(realize.outputs["Geometry"], finish.inputs["Geometry"])
    finish.inputs["Material"].default_value = material
    join = new("GeometryNodeJoinGeometry")
    link(new("NodeGroupInput").outputs["Geometry"], join.inputs["Geometry"])
    link(finish.outputs["Geometry"], join.inputs["Geometry"])
    link(join.outputs["Geometry"], new("NodeGroupOutput").inputs["Geometry"])
    modifier = obj.modifiers.new("Index marks", "NODES")
    modifier.node_group = group
    bpy.ops.object.modifier_apply(modifier=modifier.name)


def import_part(part, materials):
    # Read the binary STL directly to retain solid order and metre coordinates.
    points, faces = read_stl(CAD / (part["id"] + ".stl"), part["stl_sha256"])
    if len(faces) != sum(part["triangles"]):
        raise ValueError(f"Stale STL for {part['id']}")
    mesh = bpy.data.meshes.new(part["id"] + "_surface")
    mesh.from_pydata(points, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(part["glb"], mesh)
    bpy.context.collection.objects.link(obj)
    obj.location = part["origin"]
    for key in ("id", "mass", "com", "inertia", "material"):
        obj[key] = part[key]
    obj["contract_sha256"] = signature()
    obj["source"] = "FreeCAD + Blender"
    start = 0
    for index, (solid, count) in enumerate(zip(part["solids"], part["triangles"])):
        mesh.materials.append(materials[solid["material"]])
        for i in range(start, start + count):
            mesh.polygons[i].material_index = index
        start += count
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bevel = obj.modifiers.new("Edge breaks", "BEVEL")
    bevel.width = 0.00035
    bevel.segments = 3
    bevel.limit_method = "ANGLE"
    bpy.ops.object.modifier_apply(modifier=bevel.name)
    if part["id"] == "base":
        guide_marks(obj, materials["amber"])
    return obj


def bake(objects, atlas):
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(65), island_margin=0.014)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.bake(type="AO", margin=2, use_clear=True)
    atlas.filepath_raw = str(OUTPUT / "ao.png")
    atlas.file_format = "PNG"
    atlas.save()


def render(scene):
    bpy.ops.mesh.primitive_plane_add(size=3, location=(0, 0, -0.0002))
    ground = bpy.data.materials.new("Studio floor")
    ground.diffuse_color = (0.13, 0.16, 0.19, 1)
    bpy.context.object.data.materials.append(ground)
    focus = Vector((0, 0, 0.038))
    for pos, power, size in [((0.2, -0.25, 0.32), 4, 0.24),
                             ((-0.2, 0.1, 0.18), 3, 0.15),
                             ((0.02, 0.23, 0.26), 2, 0.18)]:
        bpy.ops.object.light_add(type="AREA", location=pos)
        light = bpy.context.object
        light.data.energy = power
        light.data.size = size
        light.rotation_euler = (focus - light.location).to_track_quat("-Z", "Y").to_euler()
    bpy.ops.object.camera_add(location=(0.18, -0.32, 0.26))
    scene.camera = camera = bpy.context.object
    camera.rotation_euler = (focus - camera.location).to_track_quat("-Z", "Y").to_euler()
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 0.235
    camera.data.clip_start = 0.001
    scene.render.resolution_x, scene.render.resolution_y = 1200, 900
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(OUTPUT / "render.png")
    scene.cycles.samples = 48
    bpy.ops.render.render(write_still=True)


def build():
    spec = load()
    parts = with_cad(spec, required=True)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 16
    scene.cycles.seed = 37
    scene.world = bpy.data.worlds.new("Studio")
    scene.world.color = (0.45, 0.5, 0.6)
    atlas = bpy.data.images.new("GripperAO", width=256, height=256, alpha=False)
    atlas.colorspace_settings.name = "Non-Color"
    materials = finishes(spec, atlas)
    objects = [import_part(part, materials) for part in parts]
    bake(objects, atlas)
    output = OUTPUT / "gripper.glb"
    bpy.ops.export_scene.gltf(filepath=str(output), export_format="GLB", use_selection=True,
                              export_extras=True, export_yup=True, export_animations=False)
    raw = output.read_bytes()
    length, = struct.unpack_from("<I", raw, 12)
    gltf = json.loads(raw[20:20 + length])
    nodes = {node["name"]: node for node in gltf["nodes"]}
    for part in parts:
        node = nodes[part["glb"]]
        x, y, z = part["origin"]
        if (node["extras"]["id"] != part["id"] or
                math.dist(node.get("translation", [0, 0, 0]), (x, z, -y)) > 1e-6):
            raise ValueError(f"Invalid GLB node for {part['id']}")
    if not any("occlusionTexture" in mat for mat in gltf["materials"]):
        raise ValueError("The glTF exporter did not bind the AO atlas")
    render(scene)


if __name__ == "__main__":
    build()
