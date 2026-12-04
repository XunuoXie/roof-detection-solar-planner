"""卫星影像理解：调用 DashScope 上的 Qwen-VL。"""
import base64
import json
import re

import httpx

from .config import DASHSCOPE_API_KEY, VISION_MODEL

URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"

PROMPT = """你是城市遥感与低碳规划专家。这是一张卫星影像截图，覆盖范围约 {area} 公顷，
位于中国浙江省杭州市。请只根据画面判断，输出严格的 JSON（不要 markdown 代码块），字段：

{{
  "roofs": {{"flat_pct": 0-100, "pitched_pct": 0-100, "suitable_pct": 0-100}},
  "constraints": ["影像可见的光伏安装限制，如相邻建筑遮挡、屋顶设备"],
  "summary": "一句话概括屋顶光伏的初步选址建议"
}}
百分比以画面中可见屋顶面积为分母。只描述影像可见信息，不推断结构承载力。"""


def analyze(image_bytes, area_ha=0.0):
    if not DASHSCOPE_API_KEY:
        return {"available": False,
                "reason": "未配置 DASHSCOPE_API_KEY（在 backend/.env 中设置后重启）"}
    b64 = base64.b64encode(image_bytes).decode()
    payload = {
        "model": VISION_MODEL,
        "temperature": 0.1,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": PROMPT.format(area=round(area_ha, 1))},
                {"type": "image_url",
                 "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
            ],
        }],
    }
    try:
        r = httpx.post(URL, json=payload, timeout=120, headers={
            "Authorization": f"Bearer {DASHSCOPE_API_KEY}"})
        r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"]
    except Exception as e:  # noqa: BLE001
        return {"available": False, "reason": f"视觉模型调用失败：{e}"}

    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {"available": False, "reason": "模型未返回 JSON", "raw": text[:500]}
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        return {"available": False, "reason": f"JSON 解析失败：{e}", "raw": text[:500]}
    data["available"] = True
    data["model"] = VISION_MODEL
    return data
