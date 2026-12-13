#!/bin/bash
# The FUEL detector: the dataset (scripts/fuel_dataset.py), then a nano YOLO on 640 px tiles (scripts/fuel_tiles.py).
cd "$(dirname "$0")/.."
set -e
[ -f data/fuel_air/fuel.yaml ] || .venv/bin/python scripts/fuel_dataset.py --frames 3000 --out data/fuel_air
[ -f data/fuel_tiles/fuel.yaml ] || .venv/bin/python scripts/fuel_tiles.py
.venv/bin/python - <<'PY'
from ultralytics import YOLO
m = YOLO("yolo26n.yaml").load("yolo26n-cls.pt")   # a nano detector; the backbone from the nano classifier in the repo (the robot model, yolo26l, was 30 s a step)
m.train(data="data/fuel_tiles/fuel.yaml", imgsz=640, epochs=25, patience=8, batch=6, device="mps", workers=4,
        project=str(__import__("pathlib").Path("outputs/fuel_train").resolve()), name="fuel1", exist_ok=True, mosaic=1.0, fliplr=0.5, hsv_h=0.005, plots=True)
import shutil; shutil.copy(str(m.trainer.best), "models/fuel_air.pt")
print("done: models/fuel_air.pt")
PY
