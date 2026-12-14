#!/bin/bash
# The 1080p FUEL detector, trained on (2026-12-14, overnight): the first run (train_fuel_1080.sh) stopped at 10 epochs still improving
# (mAP50 0.78 -> 0.86, +0.5 point an epoch at the end). Starts from its weights with a lower learning rate and no warm-up, 12 more
# epochs on the same tiles (~37 min each on CPU), writes models/fuel_air_1080b.pt (the model in use is not touched), then compares
# both on the two held-out matches (scripts/fuel_compare.py).
cd "$(dirname "$0")/.."
set -e
EPOCHS=${EPOCHS:-12}
.venv/bin/python - "$EPOCHS" <<'PY'
import sys, shutil
from pathlib import Path
from ultralytics import YOLO
m = YOLO("models/fuel_air_1080.pt")
m.train(data="data/fuel_tiles_1080/fuel.yaml", imgsz=640, epochs=int(sys.argv[1]), patience=5, batch=8, device="cpu", workers=4,
        lr0=0.002, lrf=0.1, warmup_epochs=0, project=str(Path("outputs/fuel_train").resolve()), name="fuel1080b", exist_ok=True,
        mosaic=1.0, fliplr=0.5, hsv_h=0.005, plots=True)
shutil.copy(str(m.trainer.best), "models/fuel_air_1080b.pt")
print("done: models/fuel_air_1080b.pt")
PY
for v in "bosphorus_reg/Qualification 55 - Bosphorus Regional:380" "training_data_rebuilt/Qualification 11 - Haliç Regional:270"; do
  echo "== ${v%:*}"
  PYTHONPATH=scripts .venv/bin/python scripts/fuel_compare.py "data/match_library_1080/${v%:*}.mp4" --field_top "${v##*:}" \
    --out "outputs/fuel_compare_b_$(basename "${v%:*}" | cut -d' ' -f2).jpg"
done
