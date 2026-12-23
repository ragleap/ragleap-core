"""MujocoAdapter refuses every MJCF attribute that names a file, not only ``file``.

MuJoCo reads a cube texture from six attributes (fileright, fileleft, fileup, filedown, filefront, fileback) and the
other asset elements from ``file``. Caller-supplied XML must stay self-contained, so any attribute whose name starts
with ``file`` is refused before the simulator parses the text. A model with no file reference still loads.
"""
import pytest

pytest.importorskip("mujoco")
from ragleap_physical.adapters.mujoco import MujocoAdapter  # noqa: E402

CUBE_FACES = ["fileright", "fileleft", "fileup", "filedown", "filefront", "fileback"]
WRAP = ('<mujoco><asset>{asset}</asset><worldbody><body><joint name="joint_1" type="hinge" axis="0 1 0"/>'
        '<geom type="sphere" size="0.1"/></body></worldbody></mujoco>')


def model(asset: str) -> str:
    return WRAP.format(asset=asset)


@pytest.mark.parametrize("face", CUBE_FACES)
def test_a_cube_texture_face_file_is_refused(face):
    with pytest.raises(ValueError, match="self-contained"):
        MujocoAdapter(model(f'<texture name="t" type="cube" {face}="face.png"/>'))


def test_a_cube_texture_with_all_six_faces_is_refused():
    faces = " ".join(f'{name}="{name}.png"' for name in CUBE_FACES)
    with pytest.raises(ValueError, match="self-contained"):
        MujocoAdapter(model(f'<texture name="t" type="cube" {faces}/>'))


@pytest.mark.parametrize("element", [
    '<texture name="t" type="2d" file="a.png"/>', '<mesh name="m" file="m.stl"/>',
    '<hfield name="h" file="h.png" size="1 1 1 1"/>', '<skin name="s" file="s.skn"/>'])
def test_the_plain_file_attribute_is_still_refused(element):
    with pytest.raises(ValueError, match="self-contained"):
        MujocoAdapter(model(element))


def test_a_model_without_file_references_still_loads():
    adapter = MujocoAdapter(model('<texture name="t" type="skybox" builtin="gradient" rgb1="1 1 1" rgb2="0 0 0" width="8" height="8"/>'))
    assert adapter.simulated is True
