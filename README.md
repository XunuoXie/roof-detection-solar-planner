# 街区碳账本

在地图上圈选园区或街区，查看建筑轮廓、估算可用屋面、光伏发电量与投资，并查看单栋屋顶的组件排布示意。

## 当前实现

- Leaflet 显示高德卫星图。配置高德 Web Key 和安全密钥后可搜索地点、定位行政区。
- 在线分析在 18 级卫星影像上运行 BONAI / LOFT，将识别出的屋顶裁切到所选范围，并按投影面积估算可用面积和装机。单栋排布是几何示意，现场需要复核结构和遮挡。[离线试验](models/ROOF-IMAGERY-TRIAL.md)
- 配置 DashScope 后，Qwen-VL 可补充影像可见的安装限制和选址建议。当前装机、发电和投资由规则计算。

## 启动

以 `backend/.env.example` 为配置模板，将 `ROOF_MODEL_PYTHON` 指向已安装 BONAI / LOFT 依赖的 Python。将 BONAI 源码和权重放到 `models/`。地图搜索和影像校核凭据为可选项。

```bash
cd backend
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8090
```

打开 `http://127.0.0.1:8090/`，点击「示例区域」验证模型推理。
