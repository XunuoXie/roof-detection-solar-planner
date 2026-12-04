"""Run the official LOFT roof head on local imagery and save review artifacts."""

import argparse
import json
from pathlib import Path
import sys
import time

import cv2
import mmcv
import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent / "BONAI"))


def load_model(checkpoint_path, device):
    # BONAI pins MMCV 1.0.5. This runner uses the tested 1.7 API subset.
    if mmcv.__version__ != "1.7.2":
        raise RuntimeError("This trial runner requires mmcv-full 1.7.2")
    version = mmcv.__version__
    mmcv.__version__ = "1.0.5"
    try:
        import mmdet
    finally:
        mmcv.__version__ = version
    from mmdet.models import build_detector

    checkpoint = torch.load(checkpoint_path, map_location="cpu")
    cfg = mmcv.Config.fromstring(checkpoint["meta"]["config"], ".py")
    cfg.model.type = "LOFT"
    cfg.model.roi_head.type = "LoftRoIHead"
    cfg.model.pretrained = None
    model = build_detector(cfg.model, test_cfg=cfg.test_cfg)
    model.load_state_dict(checkpoint["state_dict"], strict=True)
    model.cfg = cfg
    return model.to(device).eval()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--checkpoint", type=Path, default=Path(__file__).with_name(
        "BONAI-LOFT-ROA-F1Score-64.31.pth"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--threshold", type=float, default=0.5)
    parser.add_argument("--device", default="cuda:0")
    parser.add_argument("--tile-origin", nargs=2, type=int, metavar=("X", "Y"),
                        help="top-left Web Mercator tile index for georeferenced output")
    parser.add_argument("--zoom", type=int, default=18)
    args = parser.parse_args()
    if not 0 <= args.threshold <= 1:
        parser.error("--threshold must be between 0 and 1")
    image = cv2.imread(str(args.image))
    if image is None:
        parser.error(f"Cannot read image: {args.image}")

    device = torch.device(args.device)
    model = load_model(args.checkpoint, device)
    from mmdet.apis import inference_detector

    if device.type == "cuda":
        torch.cuda.synchronize(device)
        torch.cuda.reset_peak_memory_stats(device)
    start = time.perf_counter()
    boxes, masks, *_ = inference_detector(model, image)
    if device.type == "cuda":
        torch.cuda.synchronize(device)
    elapsed = time.perf_counter() - start

    instances = []
    features = []
    overlay = image.copy()
    if args.tile_origin:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
        from app.geo import gcj02_to_wgs84

    for box, mask in zip(boxes[0], masks[0]):
        if box[4] < args.threshold:
            continue
        binary = np.asarray(mask, dtype=np.uint8)
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        overlay[binary.astype(bool)] = (155, 221, 36)
        outlines = [c for c in contours if len(c) >= 3]
        instances.append({
            "score": float(box[4]), "bbox_px": box[:4].tolist(),
            "mask_area_px": int(binary.sum()),
            "outlines_px": [contour.reshape(-1, 2).tolist() for contour in outlines],
        })
        if args.tile_origin:
            tile_x, tile_y = args.tile_origin
            world_pixels = 256 * 2**args.zoom
            rings = []
            for contour in outlines:
                ring = []
                for px, py in contour.reshape(-1, 2):
                    gx = tile_x * 256 + int(px)
                    gy = tile_y * 256 + int(py)
                    lng = gx / world_pixels * 360 - 180
                    lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * gy / world_pixels))))
                    ring.append(list(gcj02_to_wgs84(lng, float(lat))))
                if len(ring) >= 3:
                    rings.append([ring + [ring[0]]])
            if rings:
                coordinates = rings[0] if len(rings) == 1 else [ring[0] for ring in rings]
                features.append({
                    "type": "Feature",
                    "properties": {"score": float(box[4]), "mask_area_px": int(binary.sum())},
                    "geometry": {"type": "Polygon" if len(rings) == 1 else "MultiPolygon",
                                 "coordinates": coordinates},
                })

    preview = cv2.addWeighted(image, 0.65, overlay, 0.35, 0)
    for instance in instances:
        contours = [np.asarray(c, dtype=np.int32) for c in instance["outlines_px"]]
        cv2.drawContours(preview, contours, -1, (122, 240, 56), 1)
    report = {
        "source": str(args.image), "width": image.shape[1], "height": image.shape[0],
        "threshold": args.threshold, "predictions": len(instances),
        "inference_seconds": round(elapsed, 3), "instances": instances,
    }
    if device.type == "cuda":
        report["peak_torch_allocated_mib"] = round(torch.cuda.max_memory_allocated(device) / 2**20)
    args.output.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(args.output / "overlay.png"), preview):
        raise OSError("Could not save roof preview")
    (args.output / "predictions.json").write_text(json.dumps(report, indent=2) + "\n")
    if features:
        (args.output / "roof-polygons.geojson").write_text(json.dumps({
            "type": "FeatureCollection", "features": features,
        }, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "instances"}))


if __name__ == "__main__":
    main()
