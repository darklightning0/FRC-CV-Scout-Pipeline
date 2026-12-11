"""
homography.py — interactive 10-point field homography and pixel -> field mapping
=================================================================================
A scout clicks 10 landmarks on one broadcast frame (the guardrail corners,
the centre line ends and the two hub lines' ends; the prompts in POINT_NAMES
give the order). The matrix maps pixels to 2026 field metres in the field
file's frame, which is WPILib's and robot_gym's: blue wall at X = 0, Y = 0 on
the right of a blue driver looking at red. The clicks put the red wall on the
video's left, which means the camera stands on the high-Y side: the near
guardrail is Y = 8.069. (Confirmed from the hub AprilTags the broadcast sees,
which face +Y: scripts/check_frame.py.) Saved to config/homography_<event>.json
for every match of that event.

Older files are fixed on load: those saved for 16.54 x 8.21 are rescaled, and
those without "frame": "wpilib" (saved with the near guardrail at Y = 0 before
2026-12-11) are mirrored in Y.
"""

import json
from pathlib import Path
import cv2
import numpy as np
from typing import Tuple, List, Optional, Dict

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = PROJECT_ROOT / "config"
CONFIG_DIR.mkdir(parents=True, exist_ok=True)

# 2026 FRC field (inside the guardrails, metres), the same file robot_gym uses.
# Calibrations saved with the old 16.54 x 8.21 size are rescaled on load.
FIELD_LENGTH_M = 16.541  # Long side (X), blue wall at X = 0
FIELD_WIDTH_M = 8.069    # Short side (Y)
BLUE_LINE_X = 4.6256     # hub centre lines (the clicked tape lines)
RED_LINE_X = FIELD_LENGTH_M - BLUE_LINE_X
RANSAC_THRESH_M = 0.15   # reprojection error allowed per clicked point (metres)
ROBOT_HALF_DEPTH_M = 0.45  # bumper edge to robot centre (robots are ~0.9 m with bumpers)
FRAME = "wpilib"           # saved with every calibration; files without it are mirrored on load


def legacy_to_wpilib(M: np.ndarray, width: float = FIELD_WIDTH_M) -> np.ndarray:
    """A pixel -> field matrix saved with the near guardrail at Y = 0 -> the field file's frame."""
    return np.array([[1.0, 0.0, 0.0], [0.0, -1.0, width], [0.0, 0.0, 1.0]]) @ np.asarray(M, dtype=np.float64)

# Target 10 points in real-world 2D field meters
POINT_NAMES = [
    "1/10: Click TOP-LEFT Corner (Red Alliance Upper Edge in Video [Far Guardrail])",
    "2/10: Click BOTTOM-LEFT Corner (Red Alliance Lower Edge in Video [Near Guardrail])",
    "3/10: Click TOP-RIGHT Corner (Blue Alliance Upper Edge in Video [Far Guardrail])",
    "4/10: Click BOTTOM-RIGHT Corner (Blue Alliance Lower Edge in Video [Near Guardrail])",
    "5/10: Click UPPER Center White Line Intersection",
    "6/10: Click BOTTOM Center White Line Intersection",
    "7/10: Click UPPER Blue Tape Line (Right Side Upper in Video)",
    "8/10: Click BOTTOM Blue Tape Line (Right Side Lower in Video)",
    "9/10: Click UPPER Red Tape Line (Left Side Upper in Video)",
    "10/10: Click BOTTOM Red Tape Line (Left Side Lower in Video)",
]

# far guardrail (video top) = Y 0, near guardrail (video bottom) = Y FIELD_WIDTH_M
DEFAULT_REAL_POINTS = np.array([
    [FIELD_LENGTH_M, 0.0],                   # 1. Video Top-Left (Red Wall Far Guardrail)
    [FIELD_LENGTH_M, FIELD_WIDTH_M],         # 2. Video Bottom-Left (Red Wall Near Guardrail)
    [0.0, 0.0],                              # 3. Video Top-Right (Blue Wall Far Guardrail, (0, 0))
    [0.0, FIELD_WIDTH_M],                    # 4. Video Bottom-Right (Blue Wall Near Guardrail)
    [FIELD_LENGTH_M / 2.0, 0.0],             # 5. Upper Center Line
    [FIELD_LENGTH_M / 2.0, FIELD_WIDTH_M],   # 6. Bottom Center Line
    [BLUE_LINE_X, 0.0],                      # 7. Upper Blue Line
    [BLUE_LINE_X, FIELD_WIDTH_M],            # 8. Bottom Blue Line
    [RED_LINE_X, 0.0],                       # 9. Upper Red Line
    [RED_LINE_X, FIELD_WIDTH_M],             # 10. Bottom Red Line
], dtype=np.float32)


class HomographyEngine:
    """Handles 10-point interactive calibration, matrix persistence, and pixel->field conversion."""

    def __init__(self, event_key: str = "default_event", field_length: float = FIELD_LENGTH_M, field_width: float = FIELD_WIDTH_M):
        self.event_key = event_key
        self.field_length = field_length
        self.field_width = field_width
        self.config_path = CONFIG_DIR / f"homography_{self.event_key}.json"
        self.matrix: Optional[np.ndarray] = None
        L, W = self.field_length, self.field_width    # video top = far = Y 0, video bottom = near = Y W
        self.real_points = np.array([
            [L, 0.0], [L, W], [0.0, 0.0], [0.0, W],
            [L / 2.0, 0.0], [L / 2.0, W],
            [BLUE_LINE_X, 0.0], [BLUE_LINE_X, W],
            [RED_LINE_X, 0.0], [RED_LINE_X, W],
        ], dtype=np.float32)

        # Attempt auto-loading existing config
        self.load()

    def is_calibrated(self) -> bool:
        return self.matrix is not None

    def save(self):
        """Save the homography matrix to JSON."""
        if self.matrix is None:
            return
        data = {
            "event_key": self.event_key,
            "field_length_m": self.field_length,
            "field_width_m": self.field_width,
            "frame": FRAME,
            "matrix": self.matrix.tolist()
        }
        with open(self.config_path, "w") as f:
            json.dump(data, f, indent=2)
        print(f"[HOMOGRAPHY] Matrix saved to: {self.config_path}")

    def load(self) -> bool:
        """Load homography matrix from JSON if it exists."""
        if self.config_path.exists():
            try:
                with open(self.config_path, "r") as f:
                    data = json.load(f)
                self.matrix = np.array(data["matrix"], dtype=np.float64)
                # A matrix calibrated for another field size maps the same
                # clicked guardrails to other numbers: rescale to ours.
                old_l = float(data.get("field_length_m", self.field_length))
                old_w = float(data.get("field_width_m", self.field_width))
                if abs(old_l - self.field_length) > 1e-4 or abs(old_w - self.field_width) > 1e-4:
                    scale = np.diag([self.field_length / old_l, self.field_width / old_w, 1.0])
                    self.matrix = scale @ self.matrix
                    print(f"[HOMOGRAPHY] Rescaled {old_l} x {old_w} calibration to {self.field_length} x {self.field_width}")
                if data.get("frame") != FRAME:
                    self.matrix = legacy_to_wpilib(self.matrix, self.field_width)
                    print("[HOMOGRAPHY] Older calibration (near guardrail at Y = 0): mirrored to the field file's frame")
                print(f"[HOMOGRAPHY] Loaded saved matrix for event '{self.event_key}' from {self.config_path.name}")
                return True
            except Exception as e:
                print(f"[HOMOGRAPHY] Error loading matrix: {e}")
                self.matrix = None
        return False

    def calibrate_interactive(self, frame: np.ndarray) -> Optional[np.ndarray]:
        """
        Launches an interactive OpenCV window where the user clicks the 10 points in POINT_NAMES, starting with:
        1. Top-Left Corner
        2. Bottom-Left Corner
        3. Top-Right Corner
        4. Bottom-Right Corner
        5. Upper Center Line
        6. Bottom Center Line
        """
        image_points: List[Tuple[float, float]] = []
        display_frame = frame.copy()
        h, w = display_frame.shape[:2]

        # Calculate scale factor for display if image is large
        max_dim = 1280
        scale = min(1.0, max_dim / max(h, w))
        if scale < 1.0:
            resized_display = cv2.resize(display_frame, (int(w * scale), int(h * scale)))
        else:
            resized_display = display_frame.copy()

        window_name = f"10-Point Field Calibration — {self.event_key}"

        def mouse_callback(event, x, y, flags, param):
            nonlocal resized_display, image_points
            if event == cv2.EVENT_LBUTTONDOWN and len(image_points) < 10:
                # Convert back to unscaled frame coordinates
                orig_x = float(x) / scale
                orig_y = float(y) / scale
                image_points.append((orig_x, orig_y))
                
                # Draw point and label
                idx = len(image_points) - 1
                cv2.circle(resized_display, (x, y), 6, (0, 0, 255), -1)
                cv2.putText(resized_display, f"P{idx+1}", (x + 8, y - 8),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
                cv2.imshow(window_name, resized_display)

        cv2.namedWindow(window_name, cv2.WINDOW_AUTOSIZE)
        cv2.setMouseCallback(window_name, mouse_callback)

        print("\n=======================================================")
        print(f" 🎯 INTERACTIVE 10-POINT HOMOGRAPHY CALIBRATION ({self.event_key})")
        print("=======================================================")
        print("Please click the following 10 points on the video window in order:")
        for idx, text in enumerate(POINT_NAMES):
            print(f"  {idx+1}. {text}")
        print("Press 'r' to reset points. Press 'q' or 'ESC' to cancel.")
        print("=======================================================\n")

        while True:
            # Draw current instructions on screen
            canvas = resized_display.copy()
            if len(image_points) < 10:
                prompt_str = POINT_NAMES[len(image_points)]
                cv2.rectangle(canvas, (0, 0), (canvas.shape[1], 40), (0, 0, 0), -1)
                cv2.putText(canvas, prompt_str, (15, 26),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 255, 0), 2)
            else:
                cv2.rectangle(canvas, (0, 0), (canvas.shape[1], 40), (0, 128, 0), -1)
                cv2.putText(canvas, "✅ 10 Points Selected! Press ENTER / SPACE to confirm or 'r' to reset.",
                            (15, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)

            cv2.imshow(window_name, canvas)
            key = cv2.waitKey(20) & 0xFF

            if key in [13, 32] and len(image_points) == 10:  # Enter or Space
                break
            elif key == ord('r'):
                image_points.clear()
                resized_display = cv2.resize(display_frame, (int(w * scale), int(h * scale))) if scale < 1.0 else display_frame.copy()
                print("[HOMOGRAPHY] Points reset. Start clicking again from Point 1.")
            elif key in [27, ord('q')]:
                print("[HOMOGRAPHY] Calibration cancelled by user.")
                cv2.destroyWindow(window_name)
                return None

        cv2.destroyWindow(window_name)

        # Compute Homography Matrix using RANSAC
        src_pts = np.array(image_points, dtype=np.float32)
        H, mask = cv2.findHomography(src_pts, self.real_points, cv2.RANSAC, RANSAC_THRESH_M)

        if H is not None:
            proj = cv2.perspectiveTransform(src_pts.reshape(-1, 1, 2), H).reshape(-1, 2)
            err = np.hypot(*(proj - self.real_points).T)
            print(f"[HOMOGRAPHY] Reprojection error: mean {err.mean():.3f} m, worst {err.max():.3f} m "
                  f"(point {int(err.argmax()) + 1}); inliers {int(mask.sum())}/{len(mask)}")
            self.matrix = H
            self.save()
            print(f"[HOMOGRAPHY] Successfully calibrated matrix for event '{self.event_key}'!")
            return H
        else:
            print("[HOMOGRAPHY] ❌ Failed to calculate Homography matrix from points.")
            return None

    # ── Per-video camera check ──────────────────────────────────────────
    @property
    def ref_path(self) -> Path:
        return CONFIG_DIR / f"homography_{self.event_key}_ref.jpg"

    def save_reference(self, frame: np.ndarray):
        """Keep the full broadcast frame the calibration belongs to."""
        cv2.imwrite(str(self.ref_path), frame, [cv2.IMWRITE_JPEG_QUALITY, 92])

    def load_reference(self) -> Optional[np.ndarray]:
        if not self.ref_path.exists():
            return None
        return cv2.imread(str(self.ref_path))

    def set_alignment(self, A: Optional[np.ndarray]):
        """A: this video's pixels -> the reference frame's pixels (camera_align)."""
        self.align = None if A is None else np.asarray(A, dtype=np.float64)

    @property
    def effective(self) -> np.ndarray:
        """The matrix to use for this video: the calibration, corrected if the camera moved."""
        if self.matrix is None:
            raise ValueError("Homography engine is not calibrated! Run calibrate_interactive() or load a config first.")
        return self.matrix if getattr(self, "align", None) is None else self.matrix @ self.align

    # ── Pixel -> field ──────────────────────────────────────────────────
    def pixel_to_field(self, px: float, py: float, clamp: bool = False) -> Tuple[float, float]:
        """
        Converts pixel coordinates (px, py) on the video frame into
        real-world field coordinates (X_meters, Y_meters) on the carpet.

        Not clamped by default: a point outside the field is evidence of a
        false box and the cleaner drops it. Clamping turned such points into
        believable wall positions.
        """
        x_m, y_m = px_to_field(self.effective, px, py)
        if clamp:
            x_m = float(np.clip(x_m, 0.0, self.field_length))
            y_m = float(np.clip(y_m, 0.0, self.field_width))
        return round(float(x_m), 3), round(float(y_m), 3)

    def box_center_to_field(self, box_xyxy: List[float]) -> Tuple[float, float]:
        """The old point: 70 % down the box (on the robot's body)."""
        return _r(box_point(self.effective, box_xyxy, "body70"))

    def box_ground_to_field(self, box_xyxy: List[float], depth_m: float = ROBOT_HALF_DEPTH_M) -> Tuple[float, float]:
        """Robot centre on the carpet from its box (see box_point, mode "ground")."""
        return _r(box_point(self.effective, box_xyxy, "ground", depth_m))

    def box_to_field(self, box_xyxy: List[float], mode: str = "ground") -> Tuple[float, float]:
        """mode "ground" (bottom edge + half a robot) or "body70" (the old point)."""
        return _r(box_point(self.effective, box_xyxy, mode))

    def box_width_to_field(self, box_xyxy: List[float]) -> float:
        """Width of the box at its ground point, in metres (robots are ~0.7-1.0 m)."""
        x1, y1, x2, y2 = box_xyxy
        ax, ay = px_to_field(self.effective, x1, y2)
        bx, by = px_to_field(self.effective, x2, y2)
        return round(float(np.hypot(bx - ax, by - ay)), 3)

    def bottom_center_to_field(self, box_xyxy: List[float]) -> Tuple[float, float]:
        """Alias for backward compatibility using 30% box point."""
        return self.box_center_to_field(box_xyxy)


# ── Pure helpers (also used offline by telemetry_clean) ──────────────────
def _r(p):
    return round(float(p[0]), 3), round(float(p[1]), 3)


def px_to_field(M: np.ndarray, px: float, py: float) -> Tuple[float, float]:
    t = np.asarray(M, dtype=np.float64) @ np.array([px, py, 1.0])
    if abs(t[2]) < 1e-9:
        return float("nan"), float("nan")
    return float(t[0] / t[2]), float(t[1] / t[2])


def box_point(M: np.ndarray, box_xyxy, mode: str = "ground",
              depth_m: float = ROBOT_HALF_DEPTH_M) -> Tuple[float, float]:
    """Field position of a robot box.

    "ground": the bottom edge of the box is where the robot's near bumper
    meets the carpet. Project that point, then step half a robot length away
    from the camera; the direction comes from the homography itself (a pixel
    just above the bottom maps further from the camera), so no camera model
    is needed and the near and far side are treated alike.
    "body70": the old point 70 % down the box. It sits on the robot's body,
    above the floor, so it lands too far from the camera.
    """
    x1, y1, x2, y2 = box_xyxy
    cx = (x1 + x2) / 2.0
    if mode == "body70":
        return px_to_field(M, cx, y1 + 0.7 * (y2 - y1))
    gx, gy = px_to_field(M, cx, y2)
    ux, uy = px_to_field(M, cx, y2 - 8.0)
    d = float(np.hypot(ux - gx, uy - gy))
    if not d > 1e-6:
        return gx, gy
    return gx + (ux - gx) / d * depth_m, gy + (uy - gy) / d * depth_m


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Calibrate or check the 10-point homography")
    parser.add_argument("--video", type=str, default=str(PROJECT_ROOT / "outputs" / "temp_1080p_match.mp4"), help="Path to match video")
    parser.add_argument("--event", type=str, default="2026tuis2", help="Event key")
    parser.add_argument("--seek-sec", type=float, default=5.0, help="Seconds into video to sample calibration frame (skips thumbnail intro)")
    args = parser.parse_args()

    engine = HomographyEngine(event_key=args.event)

    if engine.is_calibrated():
        print(f"✅ Found existing calibration matrix for '{args.event}'.")
        print("Matrix:\n", engine.matrix)
    else:
        print(f"No existing calibration for '{args.event}'. Opening video at {args.seek_sec}s for 10-point calibration...")
        cap = cv2.VideoCapture(args.video)
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        seek_frame = int(args.seek_sec * fps)
        cap.set(cv2.CAP_PROP_POS_FRAMES, seek_frame)
        ret, frame = cap.read()
        cap.release()

        if ret:
            engine.calibrate_interactive(frame)
        else:
            print(f"❌ Could not read video frame at {args.seek_sec}s from: {args.video}")
