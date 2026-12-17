"""Write native Z-up prototypes and an instance for each layout item."""

import sys
from pathlib import Path

from pxr import Gf, Tf, Usd, UsdGeom

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contract import ROOT
from scene import load_layout, signature
from scene.geometry import FINISH, assembly
from scene.mesh import triangles


def export(output=ROOT / "build/usd/hall.usda"):
    layout = load_layout()
    parts, instances = assembly(layout)
    output.parent.mkdir(exist_ok=True, parents=True)
    stage = Usd.Stage.CreateNew(str(output))
    UsdGeom.SetStageMetersPerUnit(stage, 1)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    root = UsdGeom.Xform.Define(stage, "/Hall")
    stage.SetDefaultPrim(root.GetPrim())
    root.GetPrim().SetCustomDataByKey("layout_sha256", signature())
    UsdGeom.Xform.Define(stage, "/Parts").MakeInvisible()
    paths = {k: "/Parts/"+Tf.MakeValidIdentifier(k) for k in parts}
    for name, shapes in parts.items():
        UsdGeom.Xform.Define(stage, paths[name])
        for mat, (points, faces) in triangles(shapes).items():
            mesh = UsdGeom.Mesh.Define(stage, paths[name]+"/"+mat)
            mesh.CreatePointsAttr(points)
            mesh.CreateFaceVertexCountsAttr([3]*len(faces))
            mesh.CreateFaceVertexIndicesAttr([i for tri in faces for i in tri])
            mesh.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
            mesh.CreateDoubleSidedAttr(mat == "mesh")
            mesh.CreateDisplayColorAttr([Gf.Vec3f(*FINISH[mat][:3])])
            mesh.CreateDisplayOpacityAttr([FINISH[mat][-1]])
    for item in instances:
        path = "/Hall/"+Tf.MakeValidIdentifier(item["id"])
        obj = UsdGeom.Xform.Define(stage, path)
        obj.AddTranslateOp().Set(Gf.Vec3d(*item["at"]))
        if item["flip"]:
            obj.AddRotateZOp().Set(180)
        prim = obj.GetPrim()
        kind = item["part"]
        prim.GetReferences().AddInternalReference(paths[kind])
        prim.SetInstanceable(True)
        prim.SetDisplayName(item["id"])
        for key in ("id", "part", "parent", "u", "source"):
            if key in item:
                prim.SetCustomDataByKey(key, item[key])
        if kind in ("rack", "cooler"):
            for key in ("model", "status"):
                prim.SetCustomDataByKey(key, layout[kind][key])
        if "u" in item:
            prim.SetCustomDataByKey("heightU", layout["equipment"][kind]["heightU"])
            prim.SetCustomDataByKey("heightSource", layout["equipment"][kind]["source"])
    stage.GetRootLayer().Save()
    print(output)


if __name__ == "__main__":
    export()
