"""Video submit operations and their distinct, documented polling families."""

from dataclasses import dataclass


SEEDANCE = "/v3/contents/generations/tasks"
MAGI = "/api/v3/contents/generations/tasks"
MAGI_MODEL = "sandai/magi-2"
OPENAI_VIDEO = "/v1/videos"
REMIX = "/v1/videos/{id}/remix"
DASHSCOPE = "/dashscope/api/v1/services/aigc/video-generation/video-synthesis"
WAN_TASKS = "/dashscope/api/v1/tasks"

SEEDANCE_MODELS = tuple(
    f"{vendor}/{brand}-seedance-{version}"
    for vendor, brand in (("bytedance", "doubao"), ("byteplus", "dreamina"))
    for version in (
        "2-0-260128",
        "2-0-fast-260128",
        "2-0-mini-260615",
        "2-5-260628",
        "2-5-flash-261115",
    )
)
MINIMAX_MODELS = ("minimax/h3", "minimax/h3-max")
VIDEO_MODELS = SEEDANCE_MODELS + MINIMAX_MODELS


@dataclass(frozen=True)
class Route:
    family: str
    origin: bool = False
    webhook: bool = False


def _routes():
    routes = {
        SEEDANCE: Route(SEEDANCE, origin=True),
        MAGI: Route(MAGI, origin=True),
        OPENAI_VIDEO: Route(OPENAI_VIDEO),
        REMIX: Route(OPENAI_VIDEO),
        DASHSCOPE: Route(WAN_TASKS),
    }
    for model in ("Berry1.0", "Berry1.0_Turbo", "Berry1.0_SD_Turbo", "Berry1.0_HD_Turbo"):
        path = f"/compat/vendors/mtree/{model}/v1/generation"
        routes[path] = Route(path, origin=True)

    def queue(family, modes, *, versions=("",), origin=False, webhook=True):
        for version in versions:
            for mode in modes:
                path = "/".join(part for part in (family, version, mode) if part)
                routes[path] = Route(family, origin, webhook)

    text, image, ref = "text-to-video", "image-to-video", "reference-to-video"
    frames = "start-end-to-video"
    for vendor in ("bytedance", "byteplus"):
        queue(f"/queue/{vendor}/seedance-2.0", (text, image, ref), versions=("", "fast", "mini"))
        family = f"/queue/{vendor}/seedance-2.5"
        queue(family, (text, image, ref, "draft/complete"))
        queue(family, (text, image, ref), versions=("flash",), origin=True)
    for model in MINIMAX_MODELS:
        queue(f"/queue/{model}", (text, image, ref), origin=True)
    for model in ("wan-3.0", "wan-3.0-prime"):
        queue(f"/queue/alibaba/{model}", (text, image, frames, ref))
    queue("/queue/fal-ai/veo3.1", ("", image, "first-last-frame-to-video"), versions=("", "fast"))

    vidu = "/queue/fal-ai/vidu"
    queue(vidu, (text, ref), versions=("q1", "q2"), origin=True)
    queue(vidu, (image, frames), versions=("q1",), origin=True, webhook=False)
    for variant in ("pro", "turbo"):
        queue(vidu, (f"{image}/{variant}", f"{frames}/{variant}"), versions=("q2", "q3"), origin=True)
        queue(vidu, (f"{text}/{variant}",), versions=("q3",), origin=True)
    queue(vidu, (f"{ref}/pro",), versions=("q2",), origin=True)
    queue(vidu, (ref, f"{ref}/turbo"), versions=("q3",), origin=True)
    queue(vidu, (image, ref), versions=("q4",), origin=True)

    kling = "/queue/fal-ai/kling-video"
    standard = ("standard", "std", "pro")
    versions_4k = standard + ("4k",)
    def kling_modes(version, variants, modes, *, webhook=True):
        queue(kling, modes, versions=[f"{version}/{mode}" for mode in variants],
              origin=True, webhook=webhook)

    kling_modes("v2.5-turbo", ("pro",), (text,))
    kling_modes("v2.5-turbo", standard, (image,))
    kling_modes("v2.6", ("pro",), (text, image))
    kling_modes("v2.6", standard, ("motion-control",))
    kling_modes("v3", versions_4k, (text, image))
    kling_modes("v3", standard, ("motion-control",))
    kling_modes("v3/turbo", ("standard", "pro"), (text, image))
    kling_modes("o1", standard, (image, ref))
    kling_modes("o1", standard, (text, "video-to-video/edit", "video-to-video/reference"), webhook=False)
    kling_modes("o3", versions_4k, (text, image, ref))
    kling_modes("o3", standard, ("video-to-video/edit", "video-to-video/reference"))
    queue("/queue/kling/v4", (text, image, ref, "video-to-video/edit"), origin=True)
    queue("/queue/kling/v4", (text, image, ref, "video-to-video"), versions=("flash",), origin=True)
    return routes


VIDEO_ROUTES = _routes()
VIDEO_FAMILIES = frozenset(route.family for route in VIDEO_ROUTES.values())
