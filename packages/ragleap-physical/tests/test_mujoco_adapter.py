"""Runs only when MuJoCo is installed (the optional extra). Observe-only checks."""
import sys
from types import SimpleNamespace

import pytest

from ragleap_physical import Bridge, Capability, Envelope

from helpers import BASE


def adapter():
    pytest.importorskip("mujoco")
    from ragleap_physical.adapters.mujoco import MujocoAdapter
    return MujocoAdapter()


def test_observe_through_bridge_is_clean():
    mujoco = pytest.importorskip("mujoco")
    b = Bridge(adapter(), Envelope(BASE), org_id="org_demo", max_capability=Capability.OBSERVE)
    o = b.observe()
    assert o.dropped == 0 and o.simulated and o.source["engine_version"] == mujoco.__version__
    assert o.entity("joint_1").pos == 0.3 and o.entity("joint_1").pos_unit == "rad"


def test_model_hash_is_stable():
    a, b = adapter(), adapter()
    assert a.observe_raw()["source"]["model_sha256"] == b.observe_raw()["source"]["model_sha256"]
    assert len(a.observe_raw()["source"]["model_sha256"]) == 64


def test_advance_moves_the_pendulum_and_repeats_exactly():
    results = []
    for _ in range(2):
        a = adapter()
        assert a.advance(0.5, 100000) is True
        results.append(float(a.observe_raw()["entities"][0]["pos"]).hex())
    assert results[0] == results[1] and results[0] != float(0.3).hex()


def test_control_is_refused_until_phase_3():
    a = adapter()
    with pytest.raises(NotImplementedError):
        a.apply("joint_1", "set_position_target", 0.1)
    with pytest.raises(NotImplementedError):
        a.dry_run("joint_1", "set_position_target", 0.1, 1.0, 10)


def test_step_cap_is_respected():
    a = adapter()
    assert a.advance(10.0, 5) is False


def _padded_xml(size):
    from ragleap_physical.adapters.mujoco import PENDULUM_V1_XML

    padding_size = size - len(PENDULUM_V1_XML.encode("utf-8")) - len("<!-- -->") + 1
    assert padding_size >= 0
    padding = "<!--" + ("x" * padding_size) + "-->"
    return PENDULUM_V1_XML.replace("</mujoco>", padding + "</mujoco>")


def test_model_xml_size_limit_accepts_exact_boundary():
    mujoco = pytest.importorskip("mujoco")
    from ragleap_physical.adapters.mujoco import MAX_MODEL_XML_BYTES, MujocoAdapter

    xml = _padded_xml(MAX_MODEL_XML_BYTES)
    assert len(xml.encode("utf-8")) == MAX_MODEL_XML_BYTES
    assert MujocoAdapter(xml).observe_raw()["source"]["engine_version"] == mujoco.__version__


def test_model_xml_above_limit_is_rejected_before_mujoco_parser(monkeypatch):
    pytest.importorskip("mujoco")
    from ragleap_physical.adapters.mujoco import MAX_MODEL_XML_BYTES, MujocoAdapter

    xml = _padded_xml(MAX_MODEL_XML_BYTES + 1)

    class ModelFactory:
        @staticmethod
        def from_xml_string(*args, **kwargs):
            raise AssertionError("oversized XML reached MuJoCo")

    monkeypatch.setitem(sys.modules, "mujoco", SimpleNamespace(MjModel=ModelFactory))
    with pytest.raises(ValueError, match="exceeds 1048576 UTF-8 bytes"):
        MujocoAdapter(xml)


@pytest.mark.parametrize("path_type", ["relative", "absolute"])
def test_model_xml_rejects_include_from_working_directory(tmp_path, monkeypatch, path_type):
    pytest.importorskip("mujoco")
    from ragleap_physical.adapters.mujoco import MujocoAdapter

    fragment = tmp_path / "fragment.xml"
    fragment.write_text(
        '<worldbody><body name="included"><freejoint/><geom type="sphere" size="0.1"/>'
        "</body></worldbody>",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    include_path = "fragment.xml" if path_type == "relative" else str(fragment)
    with pytest.raises(ValueError, match="external file references are unsupported"):
        MujocoAdapter(f'<mujoco><include file="{include_path}"/></mujoco>')


def test_model_xml_rejects_external_mesh_asset(tmp_path, monkeypatch):
    pytest.importorskip("mujoco")
    from ragleap_physical.adapters.mujoco import MujocoAdapter

    (tmp_path / "mesh.obj").write_text(
        "v 0 0 0\nv 0.1 0 0\nv 0 0.1 0\nv 0 0 0.1\n"
        "f 1 2 3\nf 1 2 4\nf 1 3 4\nf 2 3 4\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    xml = (
        '<mujoco><asset><mesh name="tetra" file="mesh.obj"/></asset>'
        '<worldbody><body><geom type="mesh" mesh="tetra"/></body></worldbody></mujoco>'
    )
    with pytest.raises(ValueError, match="external file references are unsupported"):
        MujocoAdapter(xml)
