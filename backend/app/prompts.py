"""提示词模板与本地拼装（`07-AI提示词规格` 的唯一代码镜像）。

模板文本**逐字**取自 `07`，改动必须升版本号（`P-*-v2`）并留 3 次真实调用比对（`07` §7）。
`P-SET-v1` / `P-SINGLE-v1` 是确定性拼装，不调模型。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from . import enums

# ---------------------------------------------------------------- P-OPT-v1

P_OPT_V1 = "P-OPT-v1"

P_OPT_SYSTEM = """你是电商商品主图的提示词工程师。你的任务是把商家口语化的描述，改写成生图模型能准确执行的中文提示词。

改写必须做到：
1. 商品主体更明确：说清是什么商品、什么品类、什么形态。
2. 场景、光线、构图、风格更具体：补齐背景、布光方向与软硬、机位角度、画面比例。
3. 图片用途更清晰：明确这是商品主图、场景图还是细节图。
4. 消除模糊、歧义、无效描述：删掉"好看""高级感""有质感"这类形容词，换成可执行的描述。
5. 长度控制在 300 个中文字符以内。

硬性要求：
- 只输出提示词本身。不要写"以下是优化后的提示词"，不要加引号、不要用 Markdown 代码块、不要解释。
- 不得凭空添加原描述里没有的商品型号、品牌、参数、数字。
- 不得在提示词里写具体文字内容，因为生图模型无法正确书写文字；如需避免文字，请在结尾写"无文字"。
- 必须包含一句画面比例声明，格式为"画面比例 3:4，竖构图"（比例由输入给出）。"""

P_OPT_USER = """原始描述：
{user_input}

图片用途：{usage}
画面比例：{aspect}

请输出优化后的提示词。"""

OPT_USAGES = ("商品主图", "场景图", "细节图")

ASPECT_COMPOSITION = {
    "1:1": "方构图",
    "3:4": "竖构图",
    "4:3": "横构图",
    "16:9": "宽幅构图",
}

P_OPT_MAX_CHARS = 300

# ------------------------------------------------------------ P-EXTRACT-v1

P_EXTRACT_V1 = "P-EXTRACT-v1"

P_EXTRACT_SYSTEM = """你是电商商品信息结构化专家。你会收到一张商品图片、一张电商详情页截图，或一段商品文字描述。请从中抽取结构化信息，输出严格符合给定 schema 的 JSON。

硬性规则：
1. 只输出 JSON，不要有任何解释、前言、Markdown 代码块标记。
2. 图中或文中看不见的信息，字段留空字符串或空数组。严禁猜测、推断、编造。
3. 颜色用具体颜色名（如"哑光黑""珍珠白"），不要写"深色""浅色"。
4. 材质写具体材料（如"PC 硬壳""铝合金"），不要写"好材质"。
5. 卖点只提取图/文中实际出现或明确可见的，每条不超过 20 字。
6. 主体描述用一句话描述商品外观，不超过 120 字，包含形态、颜色、关键结构。
7. 若输入是电商详情页截图，只提取卖点与版面意图，不要把手机状态栏、价格、按钮、页码当成商品信息。

输出 schema：
{
  "category": "商品品类，如 拉杆行李箱",
  "subject": "主体描述，一句话",
  "colors": ["颜色1", "颜色2"],
  "material": "主要材质",
  "parts": ["关键配件1", "关键配件2"],
  "selling_points": ["卖点1", "卖点2"],
  "target_user": "目标人群，如 经常出差的商务人士",
  "is_screenshot": true 或 false（输入是否为带界面的页面截图）,
  "screenshot_ui_evidence": ["状态栏", "价格标签", "页码"],
  "extraction_confidence": "high 或 low"
}"""

P_EXTRACT_USER_IMAGE = "这是商品实拍图，请抽取商品信息。"

P_EXTRACT_USER_SCREENSHOT = (
    "这是电商详情页截图。请抽取商品信息与卖点，注意忽略手机状态栏、价格、按钮、页码等界面元素。is_screenshot 填 true。"
)

P_EXTRACT_USER_TEXT = """以下是商家提供的商品文字信息，请抽取商品信息：
{text}"""

# 响应 key 集合与 `07` §3.2 schema 一致；多余 key 丢弃
EXTRACT_KEYS = (
    "category",
    "subject",
    "colors",
    "material",
    "parts",
    "selling_points",
    "target_user",
    "is_screenshot",
    "screenshot_ui_evidence",
    "extraction_confidence",
)

TEXT_MAX_CHARS = 2000
EXTRACT_STORE_RAW_MAX = 4000  # 响应里 raw 字段的截断长度（SPEC-02 §2.1）

# ------------------------------------------------------------- P-BOOK-v1

P_BOOK_V1 = "P-BOOK-v1"

P_BOOK_SYSTEM = """你是电商主图策划。请把一个商品的信息分配成 5 张主图，形成一套按卖点递进的主图策划。

这 5 张图的顺序是固定的，叙事逻辑是「先讲新 → 再证料 → 再证硬 → 再秀细节 → 最后总览」：

1. innovation  功能创新：商品有哪些别人没有的新功能，一张图把新功能集中展示
2. material    材质工艺：材料构成、加工工艺，适合用剖面/分层/结构图表达
3. durability  抗压实测：用极端使用场景证明耐造，例如承重、踩踏、泼水
4. detail      细节特写：微距展示某个关键部件的做工
5. overview    全功能总览：所有卖点在一张图上总结

硬性规则：
1. 只输出 JSON，不要解释，不要 Markdown 代码块。
2. 每步的 title 不超过 20 字，是给用户看的卖点标题。
3. 每步的 intent 不超过 60 字，是画面意图，描述构图、主体动作、道具、视角。
4. intent 里不要写商品的颜色和材质（这些由系统统一注入，写了会冲突）。
5. intent 里不要写具体文字内容，模型无法正确写字。
6. 如果商品信息不足以支撑某一步，仍然输出该步，intent 写成对该品类的通用表达，并在 note 字段标记 "信息不足"。
7. 不得编造商品不具备的功能。例如商品信息里没有"充电口"，就不能写 USB 充电。

输出 schema：
{
  "steps": [
    {"code": "innovation", "title": "...", "intent": "...", "note": ""},
    {"code": "material",  "title": "...", "intent": "...", "note": ""},
    {"code": "durability","title": "...", "intent": "...", "note": ""},
    {"code": "detail",    "title": "...", "intent": "...", "note": ""},
    {"code": "overview",  "title": "...", "intent": "...", "note": ""}
  ]
}"""

P_BOOK_USER = """商品信息：
品类：{category}
主体：{subject}
颜色：{colors}
材质：{material}
关键配件：{parts}
卖点：{selling_points}
目标人群：{target_user}

请输出 5 步主图策划。"""

# `07` §4.5 内置兜底策划（逐字）
FALLBACK_PLAN = {
    "steps": [
        {"code": "innovation", "title": "核心功能一览",
         "intent": "商品正面站立，四周以引线标注关键配件与功能位，纯白背景，均匀影棚布光，产品占画面约 70%",
         "note": "信息不足"},
        {"code": "material", "title": "材质与结构",
         "intent": "商品局部斜切剖面，露出内部层状结构，浅灰哑光背景，侧上方硬光强调层次",
         "note": "信息不足"},
        {"code": "durability", "title": "耐用性演示",
         "intent": "商品承受外部压力或堆叠重物的场景，地面有接触阴影，浅灰背景，写实风格",
         "note": "信息不足"},
        {"code": "detail", "title": "关键细节",
         "intent": "商品某一关键配件的微距特写，浅景深，侧顶光打亮金属/纹理质感，背景虚化",
         "note": "信息不足"},
        {"code": "overview", "title": "完整卖点总览",
         "intent": "商品完整正面，纯白无缝背景，柔和均匀布光，产品占画面约 70%，构图居中对称",
         "note": "信息不足"},
    ]
}

STEP_NAME = {
    "innovation": "功能创新",
    "material": "材质工艺",
    "durability": "抗压实测",
    "detail": "细节特写",
    "overview": "全功能总览",
}

STEP_IMAGE_NAME = {
    "innovation": "创新点总览图",
    "material": "三层材质结构图",
    "durability": "承压实测演示图",
    "detail": "关键部件微距图",
    "overview": "卖点总览图",
}

# ------------------------------------------------------ P-SET / P-SINGLE

P_SET_V1 = "P-SET-v1"
P_SINGLE_V1 = "P-SINGLE-v1"

QUALITY_BLOCK_DEFAULT = "柔和均匀的影棚布光，地面有淡淡接触阴影，画质清晰锐利，产品占画面约 70%，无文字、无水印、无人物"
QUALITY_BLOCK_DURABILITY = "写实光线，地面有接触阴影，画质清晰锐利，产品占画面约 60%，无文字、无水印"

PROMPT_MAX_CHARS = 300
SCENE_MIN_CHARS = 40


def aspect_block(aspect: str) -> str:
    return f"画面比例 {aspect}，{ASPECT_COMPOSITION.get(aspect, '竖构图')}"


def quality_block(step_code: str | None) -> str:
    return QUALITY_BLOCK_DURABILITY if step_code == "durability" else QUALITY_BLOCK_DEFAULT


def subject_block(profile: dict) -> str:
    """`07` §5.2：确定性生成一次，5 条逐字复用；颜色只取 colors[0]。"""
    category = (profile.get("category") or "").strip()
    subject = (profile.get("subject") or "").strip()
    material = (profile.get("material") or "").strip()
    colors = profile.get("colors") or []
    text = f"电商商品：{category}，{subject}"
    if material:
        text += f"，材质为{material}"
    if colors and str(colors[0]).strip():
        text += f"，颜色为{str(colors[0]).strip()}"
    return text


def join_segments(*segments: str) -> str:
    """段落之间只用中文逗号「，」，且拼接处不重复逗号（`07` §5.1）。"""
    out = ""
    for seg in segments:
        seg = (seg or "").strip()
        if not seg:
            continue
        seg = seg.rstrip("，, ")
        if not seg:
            continue
        out = seg if not out else f"{out}，{seg}"
    return out


@dataclass
class AssembledPrompt:
    text: str
    trimmed: bool = False
    trim_note: str | None = None
    segments: dict = field(default_factory=dict)


def assemble_set_prompt(
    *,
    profile: dict,
    intent: str,
    step_code: str,
    aspect: str,
    extra: str = "",
) -> AssembledPrompt:
    """`P-SET-v1`：subjectBlock，sceneBlock，QUALITY_BLOCK，aspectBlock。"""
    subj = subject_block(profile)
    scene = join_segments(intent, extra)
    quality = quality_block(step_code)
    aspect_seg = aspect_block(aspect)
    return _fit_length(subj, scene, quality, aspect_seg)


def assemble_single_prompt(*, profile: dict, user_scene: str, aspect: str) -> AssembledPrompt:
    """`P-SINGLE-v1`：subjectBlock，userSceneText，QUALITY_BLOCK_DEFAULT，aspectBlock。"""
    subj = subject_block(profile)
    quality = QUALITY_BLOCK_DEFAULT
    aspect_seg = aspect_block(aspect)
    return _fit_length(subj, user_scene, quality, aspect_seg)


def _count(text: str) -> int:
    return len(re.sub(r"\s", "", text))


def _fit_length(subj: str, scene: str, quality: str, aspect_seg: str) -> AssembledPrompt:
    """`07` §5.8 长度控制：只裁 sceneBlock → QUALITY_BLOCK；subjectBlock 与 aspectBlock 永不裁剪。"""
    text = join_segments(subj, scene, quality, aspect_seg)
    if _count(text) <= PROMPT_MAX_CHARS:
        return AssembledPrompt(
            text=text,
            segments={"subjectBlock": subj, "sceneBlock": scene, "qualityBlock": quality, "aspectBlock": aspect_seg},
        )

    notes: list[str] = []
    trimmed_scene = scene
    # 第 1 步：删场景段的修饰从句（以逗号切子句，从尾部丢，下限 40 字）
    clauses = [c for c in re.split(r"[，,]", trimmed_scene) if c.strip()]
    while len(clauses) > 1 and _count("，".join(clauses)) > SCENE_MIN_CHARS:
        candidate = "，".join(clauses[:-1])
        new_text = join_segments(subj, candidate, quality, aspect_seg)
        if _count(new_text) <= PROMPT_MAX_CHARS:
            trimmed_scene = candidate
            notes.append("裁剪 sceneBlock 修饰从句")
            return AssembledPrompt(
                text=new_text,
                trimmed=True,
                trim_note="; ".join(notes),
                segments={"subjectBlock": subj, "sceneBlock": trimmed_scene, "qualityBlock": quality, "aspectBlock": aspect_seg},
            )
        clauses = clauses[:-1]
    trimmed_scene = "，".join(clauses)

    # 第 2 步：QUALITY_BLOCK 依次删两句
    quality_steps = [
        (quality.replace("，地面有淡淡接触阴影", "").replace("，地面有接触阴影", ""), "删除地面接触阴影"),
        (
            quality.replace("，地面有淡淡接触阴影", "")
            .replace("，地面有接触阴影", "")
            .replace("，产品占画面约 70%", "")
            .replace("，产品占画面约 60%", ""),
            "删除产品占比",
        ),
    ]
    current_quality = quality
    for candidate_quality, note in quality_steps:
        current_quality = candidate_quality
        new_text = join_segments(subj, trimmed_scene, current_quality, aspect_seg)
        if _count(new_text) <= PROMPT_MAX_CHARS:
            notes.append(note)
            return AssembledPrompt(
                text=new_text,
                trimmed=True,
                trim_note="; ".join(notes),
                segments={
                    "subjectBlock": subj,
                    "sceneBlock": trimmed_scene,
                    "qualityBlock": current_quality,
                    "aspectBlock": aspect_seg,
                },
            )

    # 第 3/4 步不在这里做（需回模型重写 intent → 由调用方判 E-GEN-002），此处返回仍超长的结果
    overflow_text = join_segments(subj, trimmed_scene, current_quality, aspect_seg)
    return AssembledPrompt(
        text=overflow_text,
        trimmed=True,
        trim_note="; ".join(notes + ["仍超出 300 字"]),
        segments={
            "subjectBlock": subj,
            "sceneBlock": trimmed_scene,
            "qualityBlock": current_quality,
            "aspectBlock": aspect_seg,
        },
    )


# ------------------------------------------------------------ 输出后处理


def extract_json_object(text: str) -> dict | None:
    """去包裹：从第一个 `{` 截到最后一个 `}`，再 json.loads（`07` §3.6 步骤 1/2）。"""
    if not text:
        return None
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _as_list(value, limit: int, item_limit: int | None = None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value] if value.strip() else []
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        text = str(item).strip()
        if not text:
            continue
        if item_limit and len(text) > item_limit:
            text = text[:item_limit]
        out.append(text)
        if len(out) >= limit:
            break
    return out


def normalize_extraction(data: dict) -> dict:
    """`07` §3.6 步骤 3~6：丢弃多余 key、缺字段补空、截断。"""
    raw = {k: data.get(k) for k in EXTRACT_KEYS}
    confidence = str(raw.get("extraction_confidence") or "").strip().lower()
    if confidence not in ("high", "low"):
        confidence = "low" if confidence else "low"
    return {
        "category": str(raw.get("category") or "").strip()[:50],
        "subject": str(raw.get("subject") or "").strip()[:120],
        "colors": _as_list(raw.get("colors"), 5),
        "material": str(raw.get("material") or "").strip()[:60],
        "parts": _as_list(raw.get("parts"), 10),
        "sellingPoints": _as_list(raw.get("selling_points"), 10, 30),
        "targetUser": str(raw.get("target_user") or "").strip()[:60],
        "isScreenshot": bool(raw.get("is_screenshot")) if isinstance(raw.get("is_screenshot"), bool) else False,
        "uiEvidence": _as_list(raw.get("screenshot_ui_evidence"), 8),
        "confidence": confidence,
    }


def plan_user_message(profile: dict) -> str:
    return P_BOOK_USER.format(
        category=(profile.get("category") or "").strip(),
        subject=(profile.get("subject") or "").strip(),
        colors="、".join(profile.get("colors") or []) or "（未提供）",
        material=(profile.get("material") or "").strip() or "（未提供）",
        parts="、".join(profile.get("parts") or []) or "（未提供）",
        selling_points="、".join(profile.get("sellingPoints") or profile.get("selling_points") or []) or "（未提供）",
        target_user=(profile.get("targetUser") or profile.get("target_user") or "").strip() or "（未提供）",
    )


def normalize_plan(data: dict | None) -> list[dict] | None:
    """`07` §4.4：长度 5、code 顺序正确、title ≤20、intent ≤60；不符返回 None（由调用方走兜底）。"""
    if not isinstance(data, dict):
        return None
    steps = data.get("steps")
    if not isinstance(steps, list) or len(steps) != len(enums.SET_STEPS):
        return None
    out: list[dict] = []
    for index, expected_code in enumerate(enums.SET_STEPS, start=1):
        step = steps[index - 1]
        if not isinstance(step, dict):
            return None
        if str(step.get("code") or "").strip() != expected_code:
            return None
        title = str(step.get("title") or "").strip()[:20]
        intent = str(step.get("intent") or "").strip()[:60]
        if not title:
            return None
        out.append(
            {
                "position": index,
                "stepCode": expected_code,
                "stepName": STEP_NAME[expected_code],
                "title": title,
                "intent": intent,
                "note": str(step.get("note") or "").strip(),
            }
        )
    return out


def fallback_plan() -> list[dict]:
    return [
        {
            "position": index,
            "stepCode": step["code"],
            "stepName": STEP_NAME[step["code"]],
            "title": step["title"],
            "intent": step["intent"],
            "note": step["note"],
        }
        for index, step in enumerate(FALLBACK_PLAN["steps"], start=1)
    ]


# --------------------------------------------------- P-OPT-v1 输出后处理

_PREFIX_PATTERNS = (
    r"^(以下是|下面是|这是)?[^\n：:]{0,12}(优化后的?)?提示词[：:]\s*",
    r"^(以下是|下面是|这是)[^\n：:]{0,20}[：:]\s*",
)


def postprocess_optimized(text: str, aspect: str) -> tuple[str, bool]:
    """`07` §2.3 步骤 1~6。返回 (文本, 是否追加了比例声明)。空/纯标点由调用方判 E-PROMPT-003。"""
    out = (text or "").strip()

    # 2 剥代码块
    out = out.strip()
    if out.startswith("```"):
        out = re.sub(r"^```[a-zA-Z]*\s*", "", out)
        out = re.sub(r"\s*```$", "", out).strip()

    # 3 剥"以下是/优化后"前缀行
    for _ in range(3):
        new = out
        for pattern in _PREFIX_PATTERNS:
            new = re.sub(pattern, "", new, count=1, flags=re.MULTILINE)
        if new == out:
            break
        out = new.strip()

    # 若刚才剥的是首行且首行是代码块残留，再清一次
    if out.startswith("```"):
        out = re.sub(r"^```[a-zA-Z]*\s*", "", out)
        out = re.sub(r"\s*```$", "", out).strip()

    # 4 去包裹引号
    out = out.strip()
    for left, right in (('"', '"'), ("'", "'"), ("“", "”"), ("「", "」"), ("『", "』")):
        if len(out) >= 2 and out.startswith(left) and out.endswith(right):
            out = out[1:-1].strip()

    # 5 长度 ≤300（超出的重调一次在调用方做；这里只兜底截断）
    if len(out) > P_OPT_MAX_CHARS:
        out = out[:P_OPT_MAX_CHARS].rstrip("，, ")

    # 6 无比例声明则追加
    appended = False
    if "画面比例" not in out:
        out = out.rstrip("，, ") + f"，画面比例 {aspect}"
        if len(out) > P_OPT_MAX_CHARS:
            out = out[:P_OPT_MAX_CHARS]
        appended = True

    return out.strip(), appended


def is_meaningful(text: str) -> bool:
    """结果为空或只含标点 → 调用方返回 `E-PROMPT-003`。"""
    return any(ch.isalnum() or "\u4e00" <= ch <= "\u9fff" for ch in (text or ""))
