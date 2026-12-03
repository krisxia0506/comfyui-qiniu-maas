"""Check shipped canvas workflows against the same node registration ComfyUI imports."""

import importlib.util
import inspect
import json
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "example_workflows"
EXAMPLES = {
    "qiniu-text-chat": ("QiniuChat", "openai/gpt-6.2-astra"),
    "qiniu-image-generate-and-edit": ("QiniuTextToImage", "openai/gpt-image-2"),
    "qiniu-seedance-mini-text-to-video": ("QiniuSeedanceTextToVideo", "bytedance/doubao-seedance-2-0-mini-260615"),
    "qiniu-minimax-h3-text-to-video": ("QiniuMiniMaxTextToVideo", "minimax/h3"),
}
# Built-in nodes used by the templates in ComfyUI 0.47.0. SaveVideo serializes its nested codec.
CORE = {
    "PreviewAny": ([("source", "*")], [("STRING", "STRING")], []),
    "PreviewImage": ([("images", "IMAGE")], [("images", "IMAGE")], []),
    "SaveVideo": ([("video", "VIDEO")], [("video", "VIDEO")], ["filename_prefix", "format", "format.codec"]),
    "SaveImage": ([("images", "IMAGE")], [("images", "IMAGE")], ["filename_prefix"]),
    "StringConcatenate": ([], [("STRING", "STRING")], ["string_a", "string_b", "delimiter"]),
    "StringSubstring": ([], [("STRING", "STRING")], ["string", "start", "end"]),
    "ImageFromBatch": ([("image", "IMAGE")], [("IMAGE", "IMAGE")], ["batch_index", "length"]),
    "GetVideoComponents": ([("video", "VIDEO")], [
        ("images", "IMAGE"), ("audio", "AUDIO"), ("fps", "FLOAT"), ("bit_depth", "COMBO"), ("color_space", "COMBO"),
    ], []),
}


@pytest.fixture(scope="module")
def registered():
    spec = importlib.util.spec_from_file_location(
        "qiniu_workflow_test", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
    )
    package = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = package
    spec.loader.exec_module(package)
    return package.NODE_CLASS_MAPPINGS


def serialized_ports(node, registered):
    kind = node["type"]
    if kind in CORE:
        inputs, outputs, widget_names = CORE[kind]
        assert len(widget_names) == len(node["widgets_values"])
        return inputs, outputs, dict(zip(widget_names, node["widgets_values"]))
    cls = registered[kind]
    inputs, widgets = [], {}
    definition = cls.INPUT_TYPES()
    for level in ("required", "optional"):
        for name, spec in definition.get(level, {}).items():
            value_type = spec[0]
            flags = spec[1] if len(spec) > 1 else {}
            is_widget = isinstance(value_type, list) or value_type in ("STRING", "INT", "FLOAT", "BOOLEAN")
            if not is_widget or flags.get("forceInput"):
                inputs.append((name, value_type))
                continue
            value = node["widgets_values"][len(widgets)]
            if isinstance(value_type, list):
                assert value in value_type
            else:
                assert type(value) is {"STRING": str, "INT": int, "BOOLEAN": bool, "FLOAT": float}[value_type]
            if name.endswith("_json"):
                assert isinstance(json.loads(value), dict)
            widgets[name] = value
    assert len(widgets) == len(node["widgets_values"])
    return inputs, list(zip(cls.RETURN_NAMES, cls.RETURN_TYPES)), widgets


def prompt_from_canvas(graph, registered):
    """Read widget positions and resolve every typed canvas edge to a prompt input."""
    prompt = {}
    nodes = {node["id"]: node for node in graph["nodes"]}
    assert len(nodes) == len(graph["nodes"])
    assert graph["last_node_id"] == max(nodes)
    for number, node in nodes.items():
        assert node["mode"] == 0
        inputs, outputs, widgets = serialized_ports(node, registered)
        slots = node["inputs"]
        assert len({slot["name"] for slot in slots}) == len(slots)
        assert [(s["name"], s["type"]) for s in slots if "widget" not in s] == inputs
        for slot in slots:
            if "widget" in slot:
                name = slot["name"]
                assert slot["widget"]["name"] == name and name in widgets
                if node["type"] in registered:
                    definition = registered[node["type"]].INPUT_TYPES()
                    field = {**definition["required"], **definition.get("optional", {})}[name][0]
                    assert slot["type"] == ("COMBO" if isinstance(field, list) else field)
                else:
                    widget_type = {str: "STRING", int: "INT", bool: "BOOLEAN", float: "FLOAT"}
                    assert slot["type"] == widget_type[type(widgets[name])]
        assert [(slot["name"], slot["type"]) for slot in node["outputs"]] == outputs
        prompt[number] = {"class_type": node["type"], "inputs": widgets}
    links = {link[0]: link for link in graph["links"]}
    assert len(links) == len(graph["links"])
    assert graph["last_link_id"] == max(links)
    for link_id, source, output, target, slot, wire_type in links.values():
        sender = nodes[source]["outputs"][output]
        receiver = nodes[target]["inputs"][slot]
        assert link_id in sender["links"] and receiver["link"] == link_id
        assert sender["type"] == wire_type and receiver["type"] in (wire_type, "*")
        assert nodes[source]["order"] < nodes[target]["order"]
        prompt[target]["inputs"][receiver["name"]] = [str(source), output]
    for node in nodes.values():
        for index, inp in enumerate(node["inputs"]):
            if inp["link"] is not None:
                assert links[inp["link"]][3:5] == [node["id"], index]
        for index, out in enumerate(node["outputs"]):
            for link in out["links"] or []:
                assert links[link][1:3] == [node["id"], index]
        if node["type"] in registered:
            cls = registered[node["type"]]
            args = prompt[node["id"]]["inputs"]
            assert set(cls.INPUT_TYPES()["required"]) <= args.keys()
            inspect.signature(getattr(cls(), cls.FUNCTION)).bind(**args)
            assert any(output["links"] for output in node["outputs"])
    return prompt


SUITE = sorted(FOLDER.glob("qiniu-suite-*.json"))


@pytest.mark.parametrize("path", SUITE, ids=lambda path: path.stem)
def test_suite_can_execute_every_node_from_an_output(path, registered):
    graph = json.loads(path.read_text())
    assert graph["version"] == 0.4
    prompt = prompt_from_canvas(graph, registered)
    pending = [n for n, spec in prompt.items()
               if spec["class_type"] in {"PreviewAny", "PreviewImage", "SaveImage", "SaveVideo"}]
    reached = set()
    while pending:
        node_id = pending.pop()
        if node_id in reached:
            continue
        reached.add(node_id)
        pending.extend(int(value[0]) for value in prompt[node_id]["inputs"].values() if isinstance(value, list))
    assert reached == set(prompt)


def test_suite_covers_the_entire_plugin(registered):
    used = {node["type"] for path in SUITE for node in json.loads(path.read_text())["nodes"]}
    assert used - CORE.keys() == registered.keys()


def test_storyboard_text_drives_the_saved_video(registered):
    graph = json.loads((FOLDER / "qiniu-suite-text-storyboard.json").read_text())
    prompt = prompt_from_canvas(graph, registered)
    save, = [n for n in prompt.values() if n["class_type"] == "SaveVideo"]
    video_id, video_slot = save["inputs"]["video"]
    video = prompt[int(video_id)]
    assert video["class_type"] == "QiniuSeedanceTextToVideo"
    assert video["inputs"]["model"] == "bytedance/doubao-seedance-2-5-260628"
    assert video["inputs"]["resolution"] == "1080p" and video["inputs"]["generate_audio"] == "enabled"
    assert registered[video["class_type"]].RETURN_NAMES[video_slot] == "video"
    storyboard_id, text_slot = video["inputs"]["prompt"]
    storyboard = prompt[int(storyboard_id)]
    assert storyboard["class_type"] == "QiniuResponses"
    assert storyboard["inputs"]["model"] == "openai/gpt-6.2-astra"
    assert registered[storyboard["class_type"]].RETURN_NAMES[text_slot] == "text"
    text_nodes = [n for n in prompt.values() if n["class_type"] in ("QiniuChat", "QiniuResponses")]
    assert len(text_nodes) == 2
    assert all(n["inputs"]["model"] == "openai/gpt-6.2-astra" for n in text_nodes)
    assert {n["class_type"] for n in prompt.values() if n["class_type"].startswith("Qiniu")} == {
        "QiniuWebSearch", "QiniuWebFetch", "QiniuChat", "QiniuResponses", "QiniuSeedanceTextToVideo",
    }


@pytest.mark.parametrize("filename", EXAMPLES)
def test_canvas_workflow_widgets_match_registered_order_and_typed_links(filename, registered):
    graph = json.loads((FOLDER / (filename + ".json")).read_text())
    assert graph["version"] == 0.4 and graph["nodes"] and graph["links"]
    prompt = prompt_from_canvas(graph, registered)
    kind, model = EXAMPLES[filename]
    first = prompt[1]
    assert first["class_type"] == kind and first["inputs"]["model"] == model
    assert first["inputs"]["prompt"].strip()
    if kind == "QiniuChat":
        assert first["inputs"]["endpoint"] == "/bypass/openai/v1/chat/completions"
        assert prompt[2] == {"class_type": "PreviewAny", "inputs": {"source": ["1", 0]}}
    elif kind == "QiniuTextToImage":
        edit = prompt[2]
        assert edit["class_type"] == "QiniuImageEdit" and edit["inputs"]["model"] == model
        assert edit["inputs"]["image"] == ["1", 0] and edit["inputs"]["prompt"].strip()
        assert first["inputs"]["protocol"] == edit["inputs"]["protocol"] == "OpenAI Images Bypass"
        assert first["inputs"]["n"] == edit["inputs"]["n"] == 1
        assert prompt[3]["inputs"]["images"] == ["1", 0] and prompt[4]["inputs"]["images"] == ["2", 0]
    else:
        save = prompt[2]
        assert save["class_type"] == "SaveVideo" and save["inputs"]["video"] == ["1", 0]
        assert save["inputs"]["format"] == save["inputs"]["format.codec"] == "auto"
        assert first["inputs"]["duration"] == 4
        assert first["inputs"]["resolution"] == ("480p" if kind == "QiniuSeedanceTextToVideo" else "768P")


def test_canvas_examples_have_distinct_graph_ids():
    files = list(FOLDER.glob("*.json"))
    assert set(EXAMPLES) <= {p.stem for p in files}
    assert len({json.loads(f.read_text())["id"] for f in files}) == len(files)


def test_zh_translates_all_registered_nodes_inputs_outputs_and_categories(registered):
    folder = ROOT / "locales" / "zh"
    defs = json.loads((folder / "nodeDefs.json").read_text())
    categories = json.loads((folder / "main.json").read_text())["nodeCategories"]
    assert set(defs) == set(registered)
    assert set(categories) == {part for cls in registered.values() for part in cls.CATEGORY.split("/")}
    for node_id, cls in registered.items():
        item = defs[node_id]
        assert "七牛" in item["display_name"] and item["description"]
        assert all(categories[part] for part in cls.CATEGORY.split("/"))
        inputs = cls.INPUT_TYPES()
        assert set(item.get("inputs", {})) == set(inputs.get("required", {})) | set(inputs.get("optional", {}))
        assert all(field["name"] for field in item.get("inputs", {}).values())
        assert set(item.get("outputs", {})) == {str(index) for index in range(len(cls.RETURN_TYPES))}
        assert all(field["name"] for field in item.get("outputs", {}).values())
