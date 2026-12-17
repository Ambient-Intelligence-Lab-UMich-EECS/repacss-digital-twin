"""Write native OpenUSD geometry and physics. No external mesh references."""

import math
import sys
from pathlib import Path

import numpy as np
from pxr import Gf, Usd, UsdGeom, UsdPhysics, Vt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contract import CAD, ROOT, load, read_stl, with_cad


def mass_properties(prim, part):
    xx, yy, zz, xy, xz, yz = part["inertia"]
    moments, axes = np.linalg.eigh([[xx, xy, xz], [xy, yy, yz], [xz, yz, zz]])
    if np.linalg.det(axes) < 0:
        axes[:, 2] *= -1
    rotation = Gf.Matrix3d(*axes.T.ravel().tolist()).ExtractRotation().GetQuat()
    mass = UsdPhysics.MassAPI.Apply(prim)
    mass.CreateMassAttr(part["mass"])
    mass.CreateCenterOfMassAttr(Gf.Vec3f(*part["com"]))
    mass.CreateDiagonalInertiaAttr(Gf.Vec3f(*moments.tolist()))
    mass.CreatePrincipalAxesAttr(Gf.Quatf(rotation))


def write_body(stage, part, spec, cad):
    path = part["usd"]
    body = UsdGeom.Xform.Define(stage, path)
    body.AddTranslateOp().Set(Gf.Vec3d(*part["origin"]))
    prim = body.GetPrim()
    prim.SetDisplayName(part["display"])
    prim.SetCustomDataByKey("material", part["material"])
    rigid = UsdPhysics.RigidBodyAPI.Apply(prim)
    rigid.CreateKinematicEnabledAttr(part["id"] == "base")
    mass_properties(prim, part)

    vertices, faces = read_stl(cad / (part["id"] + ".stl"), part.get("stl_sha256"))
    if len(faces) != sum(part["triangles"]):
        raise ValueError(f"Triangle count mismatch at {path}")
    mesh = UsdGeom.Mesh.Define(stage, path + "/Mesh")
    points = Vt.Vec3fArray([Gf.Vec3f(*point) for point in vertices])
    mesh.CreatePointsAttr(points)
    mesh.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(points))
    mesh.CreateFaceVertexCountsAttr([3] * len(faces))
    mesh.CreateFaceVertexIndicesAttr([idx for tri in faces for idx in tri])
    mesh.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
    colors = [Gf.Vec3f(*spec["materials"][s["material"]][:3])
              for s, count in zip(part["solids"], part["triangles"]) for _ in range(count)]
    mesh.CreateDisplayColorPrimvar(UsdGeom.Tokens.uniform).Set(Vt.Vec3fArray(colors))

    box = part["collision"]
    proxy = UsdGeom.Cube.Define(stage, path + "/Collision")
    proxy.CreateSizeAttr(1.0)
    proxy.AddTranslateOp().Set(Gf.Vec3d(*box["center"]))
    proxy.AddScaleOp().Set(Gf.Vec3f(*box["size"]))
    proxy.CreatePurposeAttr(UsdGeom.Tokens.guide)
    UsdPhysics.CollisionAPI.Apply(proxy.GetPrim())


def export(cad=CAD, output=ROOT / "build/usd/gripper.usda"):
    spec = load()
    parts = with_cad(spec, cad / "parts_cad.json", required=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Usd.Stage.CreateNew(str(output))
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdPhysics.SetStageKilogramsPerUnit(stage, 1.0)
    root = UsdGeom.Xform.Define(stage, "/Gripper")
    stage.SetDefaultPrim(root.GetPrim())
    for part in parts:
        write_body(stage, part, spec, cad)
    base = parts[0]
    for j, part in zip(spec["joints"], parts[1:]):
        hinge = j["type"] == "hinge"
        schema = UsdPhysics.RevoluteJoint if hinge else UsdPhysics.PrismaticJoint
        joint = schema.Define(stage, "/Gripper/Joints/" + j["id"])
        joint.CreateBody0Rel().SetTargets([base["usd"]])
        joint.CreateBody1Rel().SetTargets([part["usd"]])
        pos = [a - b for a, b in zip(part["origin"], base["origin"])]
        joint.CreateLocalPos0Attr(Gf.Vec3f(*pos))
        joint.CreateLocalPos1Attr(Gf.Vec3f(0))
        # USD axis tokens are unsigned. Turn both frames for the right slide.
        index = next(k for k, v in enumerate(j["axis"]) if v)
        joint.CreateAxisAttr("XYZ"[index])
        q = Gf.Quatf(0, 0, 0, 1) if j["axis"][index] < 0 else Gf.Quatf(1)
        joint.CreateLocalRot0Attr(q)
        joint.CreateLocalRot1Attr(q)
        lo, hi = j["limits"]
        joint.CreateLowerLimitAttr(math.degrees(lo) if hinge else lo)
        joint.CreateUpperLimitAttr(math.degrees(hi) if hinge else hi)
        if not hinge:
            joint.GetPrim().SetCustomDataByKey("polycoef", Vt.DoubleArray(spec["coupling"]["polycoef"]))
    stage.GetRootLayer().Save()
    print(output)


if __name__ == "__main__":
    export()
