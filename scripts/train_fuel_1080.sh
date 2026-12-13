#!/bin/bash
# The FUEL detector, second try (2026-12-13): the 1080p60 set with balls in the air labelled from motion (scripts/fuel_air_1080.py),
# 640 px tiles (scripts/fuel_tiles.py), a nano YOLO started from the first try's weights (it already knows a ball). CPU: MPS ran out
# of memory with this many balls a tile.
cd "$(dirname "$0")/.."
set -e
[ -f data/fuel_air_1080/fuel.yaml ] || PYTHONPATH=scripts .venv/bin/python scripts/fuel_air_1080.py --out data/fuel_air_1080 --tries 25 --quiet 6
[ -f data/fuel_tiles_1080/fuel.yaml ] || .venv/bin/python scripts/fuel_tiles.py data/fuel_air_1080 data/fuel_tiles_1080
.venv/bin/python - <<'PY'
from pathlib import Path
from ultralytics import YOLO
first = Path("outputs/fuel_train/fuel1/weights/best.pt")
m = YOLO(str(first)) if first.exists() else YOLO("yolo26n.yaml").load("yolo26n-cls.pt")
m.train(data="data/fuel_tiles_1080/fuel.yaml", imgsz=640, epochs=10, patience=4, batch=8, device="cpu", workers=4,
        project=str(Path("outputs/fuel_train").resolve()), name="fuel1080", exist_ok=True, mosaic=1.0, fliplr=0.5, hsv_h=0.005, plots=True)
import shutil; shutil.copy(str(m.trainer.best), "models/fuel_air_1080.pt")
print("done: models/fuel_air_1080.pt")
PY
