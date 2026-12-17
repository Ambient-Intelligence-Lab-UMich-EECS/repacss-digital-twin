import json
import struct

import numpy as np
import pytest
from pxr import Gf, Usd, UsdGeom, UsdPhysics

from contract import CAD_FILE, ROOT, load, read_stl, signature, with_cad
from usd.export_usd import export


def check_usd(path, cad):
    spec = load()
    parts = with_cad(spec, cad / "parts_cad.json", required=True)
    stage = Usd.Stage.Open(str(path), load=Usd.Stage.LoadNone)
    assert stage.GetDefaultPrim().GetPath() == "/Gripper"
    assert UsdGeom.GetStageMetersPerUnit(stage) == 1
    assert UsdGeom.GetStageUpAxis(stage) == UsdGeom.Tokens.z
    assert UsdPhysics.GetStageKilogramsPerUnit(stage) == 1
    for p in parts:
        prim = stage.GetPrimAtPath(p["usd"])
        assert prim.HasAPI(UsdPhysics.RigidBodyAPI)
        assert prim.HasAPI(UsdPhysics.MassAPI)
        assert UsdPhysics.RigidBodyAPI(prim).GetKinematicEnabledAttr().Get() == (p["id"] == "base")
        assert prim.GetCustomDataByKey("material") == p["material"]
        np.testing.assert_allclose(prim.GetAttribute("xformOp:translate").Get(), p["origin"])
        mass = UsdPhysics.MassAPI(prim)
        assert mass.GetMassAttr().Get() == pytest.approx(p["mass"])
        np.testing.assert_allclose(mass.GetCenterOfMassAttr().Get(), p["com"], atol=1e-8)
        axes = np.asarray(Gf.Matrix3d(Gf.Quatd(mass.GetPrincipalAxesAttr().Get())))
        moments = np.diag(mass.GetDiagonalInertiaAttr().Get())
        xx, yy, zz, xy, xz, yz = p["inertia"]
        np.testing.assert_allclose(axes.T @ moments @ axes, [[xx, xy, xz], [xy, yy, yz], [xz, yz, zz]],
                                   rtol=1e-5, atol=1e-9)
        mesh = UsdGeom.Mesh.Get(stage, p["usd"] + "/Mesh")
        points, faces = read_stl(cad / (p["id"] + ".stl"))
        np.testing.assert_allclose(mesh.GetPointsAttr().Get(), points)
        np.testing.assert_array_equal(mesh.GetFaceVertexIndicesAttr().Get(), np.ravel(faces))
        assert list(mesh.GetFaceVertexCountsAttr().Get()) == [3] * sum(p["triangles"])
        assert stage.GetPrimAtPath(p["usd"] + "/Collision").HasAPI(UsdPhysics.CollisionAPI)
    for j, p in zip(spec["joints"], parts[1:]):
        hinge = j["type"] == "hinge"
        schema = UsdPhysics.RevoluteJoint if hinge else UsdPhysics.PrismaticJoint
        joint = schema.Get(stage, "/Gripper/Joints/" + j["id"])
        assert joint.GetBody0Rel().GetTargets() == [parts[0]["usd"]]
        assert joint.GetBody1Rel().GetTargets() == [p["usd"]]
        np.testing.assert_allclose(joint.GetLocalPos0Attr().Get(), p["origin"], atol=1e-8)
        np.testing.assert_allclose(joint.GetLocalPos1Attr().Get(), [0, 0, 0])
        axis = {"X": Gf.Vec3f(1, 0, 0), "Z": Gf.Vec3f(0, 0, 1)}[joint.GetAxisAttr().Get()]
        for attr in (joint.GetLocalRot0Attr(), joint.GetLocalRot1Attr()):
            np.testing.assert_allclose(attr.Get().Transform(axis), j["axis"], atol=1e-7)
        limits = [joint.GetLowerLimitAttr().Get(), joint.GetUpperLimitAttr().Get()]
        np.testing.assert_allclose(limits, np.degrees(j["limits"]) if hinge else j["limits"], rtol=1e-6)


def test_native_roundtrip(tmp_path):
    # Test the writer without FreeCAD. Use one distinct triangle per solid.
    spec = load()
    data = {"contract_sha256": signature(), "frame": spec["frame"], "parts": []}
    for p in spec["parts"]:
        count = len(p["solids"])
        data["parts"].append(dict(p, triangles=[1]*count))
        with (tmp_path / (p["id"] + ".stl")).open("wb") as f:
            f.write(struct.pack("<80sI", b"test", count))
            for i in range(count):
                z = i / 1000
                f.write(struct.pack("<12fH", 0, 0, 1, 0, 0, z, 0.01, 0, z, 0, 0.01, z, 0))
    # The exporter requires a digest per STL; add them as the CAD stage does.
    import hashlib
    for part in data["parts"]:
        part["stl_sha256"] = hashlib.sha256((tmp_path / (part["id"] + ".stl")).read_bytes()).hexdigest()
    (tmp_path / "parts_cad.json").write_text(json.dumps(data))
    output = tmp_path / "fixture.usda"
    export(tmp_path, output)
    check_usd(output, tmp_path)


@pytest.mark.skipif(not CAD_FILE.exists(), reason="Run FreeCAD for the native CAD to USD test")
def test_production_usd(tmp_path):
    output = tmp_path / "gripper.usda"
    export(CAD_FILE.parent, output)
    check_usd(output, CAD_FILE.parent)
    built = ROOT / "build/usd/gripper.usda"
    if built.exists():
        check_usd(built, CAD_FILE.parent)
