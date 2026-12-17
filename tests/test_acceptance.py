import numpy as np
import pytest

from acceptance.run_acceptance import check_pose, compare


def test_ssim_and_pixel_error():
    image = np.zeros((40, 40, 3), dtype=np.uint8)
    image[10:30, 10:30] = 200
    same = compare(image, image)
    assert same["ssim"] == pytest.approx(1.0)
    assert same["mean_abs_pixel_diff"] == 0
    changed = compare(image, 255 - image)
    assert changed["ssim"] < 0.98 and changed["mean_abs_pixel_diff"] > 2.5


def test_pose_gate():
    frame = {"lastState": {"joints": {"crank": 0, "left": 0, "right": 0}}, "opening": 0.05}
    check_pose(frame)
    with pytest.raises(ValueError, match="Rendered pose"):
        check_pose({**frame, "opening": 0.0494})
    frame["lastState"]["joints"]["crank"] = 1.7
    with pytest.raises(ValueError, match="Joint limit"):
        check_pose(frame)
