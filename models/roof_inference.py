"""Run LOFT on overlapping image patches and return masks as pixel outlines."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np

from loft_trial import load_model


def patch_starts(size):
    last = max(0, size - 1024)
    return [*range(0, last, 768), last]


def main(image_path, output, checkpoint, device):
    image = cv2.imread(image_path)
    if image is None:
        raise ValueError("Cannot read inference image")
    model = load_model(checkpoint, device)
    from mmdet.apis import inference_detector

    instances = []
    for y in patch_starts(image.shape[0]):
        for x in patch_starts(image.shape[1]):
            patch = image[y:y + 1024, x:x + 1024].copy()
            boxes, masks = inference_detector(model, patch)[:2]
            for box, mask in zip(boxes[0], masks[0]):
                if box[4] < 0.4:
                    continue
                contours, _ = cv2.findContours(np.asarray(mask, dtype=np.uint8),
                                               cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                rings = [(contour.reshape(-1, 2) + [x, y]).tolist()
                         for contour in contours if len(contour) >= 3]
                if rings:
                    instances.append({"score": float(box[4]), "rings": rings})
    Path(output).write_text(json.dumps(instances), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
