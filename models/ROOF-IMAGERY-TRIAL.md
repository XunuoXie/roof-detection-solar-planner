# Roof imagery trial

## Track A: BONAI / LOFT on the current Amap imagery

- Source image: `../backend/data/cache/img/274a6f5c53dd043b500358fccec03145.jpg`
- The 1024 x 1024 image matches a contiguous 4 x 4 set of zoom-18 Amap tiles.
- Approximate ground sampling distance in Hangzhou: 0.516 m/pixel.
- Trial area: approximately 530 m x 530 m; polygon in `hangzhou-roof-trial.geojson`.
- Model: official BONAI checkpoint `BONAI-LOFT-ROA-F1Score-64.31.pth`.
- Threshold: 0.40; returned 21 roof-mask candidates.
- Inference: 2.281 seconds on RTX 4090; peak PyTorch allocated VRAM: 4045 MiB.
- Outputs: `trial-results/overlay.png` and `trial-results/predictions.json`.
- Pixel masks can also be exported to WGS-84 GeoJSON with the source tile origin.

This is a smoke test, not an accuracy score. No manually verified roof labels exist for this site yet, and the Amap capture date is unknown. Review the overlay and label a representative subset before measuring precision, recall, IoU, or area error.

Re-run in the prepared environment with:

```bash
/tmp/guotu-loft-venv/bin/python carbon-site/models/loft_trial.py \
  carbon-site/backend/data/cache/img/274a6f5c53dd043b500358fccec03145.jpg \
  --output carbon-site/models/trial-results --threshold 0.4 \
  --tile-origin 218668 107947 --zoom 18
```

## Track B: higher-resolution orthophoto comparison

Use the polygon in `hangzhou-roof-trial.geojson` to request imagery for the exact same area. Ask the provider for:

- georeferenced orthophoto GeoTIFF, preferably 0.2-0.3 m/pixel;
- acquisition date, cloud cover, off-nadir angle, and native pixel size;
- written permission for local storage, automated inference, and derived roof polygons;
- a small sample clip and price before ordering the full scene.

First request access to **Tianditu Zhejiang**. The latest 2026 release reports provincewide 0.5 m satellite imagery; its 2025 release also listed a 0.2 m digital imagery service for government users and 1999-2023 historical imagery available by request. Verify whether that 0.2 m layer remains available, whether the trial polygon is covered, its acquisition date, whether source pixels can be exported, and whether the license covers inference and derived roof polygons. These service specifications do not imply that the source GeoTIFF is publicly downloadable.

If the provincial service cannot provide an export license, compare commercial archive imagery such as Pléiades Neo through OneAtlas and Jilin-1 archived scenes. A map preview or XYZ tile service is not equivalent to permission to download and retain the source raster for inference.

When a licensed image is available, run the same model and threshold on the same polygon, preserving each image's native pixel size. Compare visually first, then measure against hand-labeled roofs: detection precision/recall, roof-mask IoU, and roof-area error, stratified by small residential roofs and large industrial roofs.
