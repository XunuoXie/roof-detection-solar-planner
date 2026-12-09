# 街区碳账本

在地图上圈选园区或街区，查看建筑轮廓、估算可用屋面、光伏发电量与投资，并查看单栋屋顶的组件排布示意。

## 当前实现

- Leaflet 显示高德卫星图。配置高德 Web Key 和安全密钥后可搜索地点、定位行政区。
- 在线分析在 18 级卫星影像上运行 BONAI / LOFT，将识别出的屋顶裁切到所选范围，并按球面多边形面积估算可用面积和装机。单栋排布是几何示意，现场需要复核结构和遮挡。[离线试验](models/ROOF-IMAGERY-TRIAL.md)
- 首屏展示识别方法与算法出处：BONAI 数据集与 LOFT 检测头，Wang et al., IEEE TPAMI 2022（arXiv:2204.13637）。
- 重叠的屋顶检测自动合并为一个轮廓（只要有实际交叠就取并集），避免同一屋顶重复计数或交叉显示；也可以在「合并屋顶」模式下手动点选两栋合并。
- 装机、发电和投资由规则计算。太阳能资源按圈选中心坐标查询 NASA POWER 月均辐照，按 0.5° 网格落盘缓存；按倾角、朝向换算到屋面后乘系统效率得到每 kWp 年发电量（方法见 Duffie & Beckman 月均法与 Erbs 漫射比例）。
- 结果页可调屋面可用率、朝向、倾角、系统效率，调整后即时重算；并按 25 年寿命给出累计发电、累计减碳、等效植树、施工周期与回本周期。「导出测算报告」可直接打印或存 PDF。影像校核（Qwen-VL）已从界面移除，后端 `/api/site/vision` 保留但不再调用。
- 精度核验见 [models/accuracy/REPORT.md](models/accuracy/REPORT.md)：尺度与配准准确，厂房覆盖率约 0.80–0.88。
- 地图右上角「矢量」按钮可叠加线下整理的建筑轮廓演示层（`static/data/buildings-demo.geojson`，杭州武林广场与城东两个片区共 11,377 栋），只做对比展示，不参与测算，13 级以下自动隐藏。
- 三维城市在 [`/3d-map.html`](backend/static/3d-map.html)：MapLibre GL JS 渲染全市 250,981 栋建筑，按视野加载 0.02° 瓦片（`static/data/hz/`，完整档 54.5 MB、简化档 17.4 MB），缩放 14 级以上自动切换高清档。高度取矢量数据 Z 值，即楼层 × 3 m 的估算。
- 单块精细版在 [`/3d.html`](backend/static/3d.html)：零依赖原生 WebGL，不加载任何第三方库，卫星瓦片贴地，数据见 `static/data/buildings-3d.geojson`（武林广场 9,750 栋），可作离线兜底。

## 文档

- [圈地输出参数](docs/圈地输出参数.md)：一次圈选能拿到哪些字段、单位、取整规则与派生关系。
- [光伏效益测算口径](docs/光伏效益测算口径.md)：入参、公式推导、参考文献与已知简化。

## 启动

以 `backend/.env.example` 为配置模板，将 `ROOF_MODEL_PYTHON` 指向已安装 BONAI / LOFT 依赖的 Python。将 BONAI 源码和权重放到 `models/`。地图搜索和影像校核凭据为可选项。

```bash
cd backend
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8090
```

打开 `http://127.0.0.1:8090/`，点击「示例区域」验证模型推理。
