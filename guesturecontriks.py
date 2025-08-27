import cv2
import mediapipe as mp
import time
import math
import ctypes

# COM / Pycaw
import comtypes
from comtypes import CLSCTX_ALL
from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume, IAudioEndpointVolume

print("Press 'q' to exit or end the script.")

# ---------------- CONFIG ----------------
DEADZONE = 30
PIXEL_PER_PERCENT = 8
APP_NAME = ""  # e.g., "chrome.exe" for Chrome, leave empty for system/master volume

# Slider UI config
SLIDER_SHOW_MS = 900           # how long to keep showing after you release pinch
SLIDER_WIDTH = 24              # track width (px)
SLIDER_HANDLE_RADIUS = 10      # handle radius
SLIDER_MARGIN_RIGHT = 40       # distance from right screen edge
SLIDER_TOP_RATIO = 0.2         # top position as a fraction of screen height
SLIDER_BOTTOM_RATIO = 0.8      # bottom position as a fraction of screen height
SLIDER_SMOOTH = 0.25           # 0..1, higher = snappier updates
# ----------------------------------------

cap = cv2.VideoCapture(0)
mphands = mp.solutions.hands
hands = mphands.Hands(static_image_mode=False, max_num_hands=1,
                      min_detection_confidence=0.5, min_tracking_confidence=0.5)
mpDraw = mp.solutions.drawing_utils
pTime = 0
frame_count = 0

coordDict = [
    {"wrist_X": 0, "wrist_Y": 0},
    {"thumbCMC_X": 0, "thumbCMC_Y": 0},
    {"thumbMCP_X": 0, "thumbMCP_Y": 0},
    {"thumbIP_X": 0, "thumbIP_Y": 0},
    {"thumbTIP_X": 0, "thumbTIP_Y": 0},
    {"indexMCP_X": 0, "indexMCP_Y": 0},
    {"indexPIP_X": 0, "indexPIP_Y": 0},
    {"indexDIP_X": 0, "indexDIP_Y": 0},
    {"indexTIP_X": 0, "indexTIP_Y": 0},
    {"middleMCP_X": 0, "middleMCP_Y": 0},
    {"middlePIP_X": 0, "middlePIP_Y": 0},
    {"middleDIP_X": 0, "middleDIP_Y": 0},
    {"middleTIP_X": 0, "middleTIP_Y": 0},
    {"ringMCP_X": 0, "ringMCP_Y": 0},
    {"ringPIP_X": 0, "ringPIP_Y": 0},
    {"ringDIP_X": 0, "ringDIP_Y": 0},
    {"ringTIP_X": 0, "ringTIP_Y": 0},
    {"pinkyMCP_X": 0, "pinkyMCP_Y": 0},
    {"pinkyPIP_X": 0, "pinkyPIP_Y": 0},
    {"pinkyDIP_X": 0, "pinkyDIP_Y": 0},
    {"pinkyTIP_X": 0, "pinkyTIP_Y": 0}
]

fingerTipMap = {
    "thumb": 4,
    "index": 8,
    "middle": 12,
    "ring": 16,
    "pinky": 20
}

fingerPairs = {
    ("thumb", "index"): (0, 0, 255),   # Red
    ("thumb", "middle"): (0, 255, 0),  # Green
    ("thumb", "ring"): (255, 0, 0),    # Blue
    ("thumb", "pinky"): (255, 0, 255)  # Magenta
}
startpos = {pair: [0, 0] for pair in fingerPairs}


# ---------- Volume Controller (cache + explicit release) ----------
class VolumeController:
    def __init__(self, app_name: str = ""):
        comtypes.CoInitialize()
        self._coinit = True

        self.app_name = app_name.lower().strip()
        self._endpoint_ptr = None  # IUnknown from Activate
        self._endpoint_vol = None  # IAudioEndpointVolume*

        if self.app_name == "":
            devices = AudioUtilities.GetSpeakers()
            endpoint = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            self._endpoint_ptr = endpoint
            self._endpoint_vol = ctypes.cast(endpoint, ctypes.POINTER(IAudioEndpointVolume))

    def get_volume(self):
        if self.app_name == "":
            return self._endpoint_vol.GetMasterVolumeLevelScalar()

        sessions = AudioUtilities.GetAllSessions()
        for s in sessions:
            if s.Process and s.Process.name().lower() == self.app_name:
                vol_if = s._ctl.QueryInterface(ISimpleAudioVolume)
                try:
                    return vol_if.GetMasterVolume()
                finally:
                    try:
                        vol_if.Release()
                    except Exception:
                        pass
        return None

    def set_volume(self, level: float):
        level = max(0.0, min(1.0, float(level)))
        if self.app_name == "":
            self._endpoint_vol.SetMasterVolumeLevelScalar(level, None)
            return True

        sessions = AudioUtilities.GetAllSessions()
        for s in sessions:
            if s.Process and s.Process.name().lower() == self.app_name:
                vol_if = s._ctl.QueryInterface(ISimpleAudioVolume)
                try:
                    vol_if.SetMasterVolume(level, None)
                    return True
                finally:
                    try:
                        vol_if.Release()
                    except Exception:
                        pass
        return False

    def close(self):
        if self._endpoint_vol is not None:
            try:
                self._endpoint_vol.Release()
            except Exception:
                pass
            self._endpoint_vol = None

        self._endpoint_ptr = None

        if getattr(self, "_coinit", False):
            try:
                comtypes.CoUninitialize()
            except Exception:
                pass
            self._coinit = False


# ---------- Gesture helpers ----------
def close_pair(fingers, deadzone=DEADZONE, smoothing=True):
    """Return True if two finger tips are close together."""
    try:
        finger1 = coordDict[fingerTipMap[fingers[0]]]
        finger2 = coordDict[fingerTipMap[fingers[1]]]

        f1x, f1y = finger1[f"{fingers[0]}TIP_X"], finger1[f"{fingers[0]}TIP_Y"]
        f2x, f2y = finger2[f"{fingers[1]}TIP_X"], finger2[f"{fingers[1]}TIP_Y"]

        if (f1x == 0 and f1y == 0) or (f2x == 0 and f2y == 0):
            return False

        dist = math.hypot(f1x - f2x, f1y - f2y)

        if smoothing:
            if not hasattr(close_pair, "history"):
                close_pair.history = {}
            key = tuple(fingers)
            if key not in close_pair.history:
                close_pair.history[key] = []
            hist = close_pair.history[key]
            hist.append(dist)
            if len(hist) > 5:
                hist.pop(0)
            dist = sum(hist) / len(hist)

        return dist < deadzone
    except Exception as e:
        print("close_pair() error:", e)
        return False


def get_current_pos(fingers):
    finger1 = coordDict[fingerTipMap[fingers[0]]]
    finger2 = coordDict[fingerTipMap[fingers[1]]]

    f1x = finger1[f"{fingers[0]}TIP_X"]
    f1y = finger1[f"{fingers[0]}TIP_Y"]
    f2x = finger2[f"{fingers[1]}TIP_X"]
    f2y = finger2[f"{fingers[1]}TIP_Y"]

    x = int((f1x + f2x) / 2)
    y = int((f1y + f2y) / 2)
    return [x, y]


# ---------- Slider state ----------
slider_active = False
slider_value = 0.5
slider_last_seen_ms = 0
slider_start_center = None  # <-- Add this


def map_y_to_value(y, top_y, bottom_y):
    """Map a Y pixel to a 0..1 volume (top = 1, bottom = 0)."""
    y = max(top_y, min(bottom_y, y))
    rng = float(bottom_y - top_y) if bottom_y > top_y else 1.0
    v = 1.0 - (y - top_y) / rng
    return max(0.0, min(1.0, v))


def draw_slider(img, value, center_x, center_y):
    """Draw the slider UI centered at (center_x, center_y)."""
    h, w = img.shape[:2]
    slider_height = int(h * (SLIDER_BOTTOM_RATIO - SLIDER_TOP_RATIO))
    top_y = center_y - slider_height // 2
    bottom_y = center_y + slider_height // 2

    x1 = center_x - SLIDER_WIDTH // 2
    x2 = center_x + SLIDER_WIDTH // 2
    cx = center_x

    # Track background
    cv2.rectangle(img, (x1, top_y), (x2, bottom_y), (40, 40, 40), thickness=-1)
    cv2.rectangle(img, (x1, top_y), (x2, bottom_y), (200, 200, 200), thickness=2)

    # Fill (from bottom up)
    fill_height = int(value * (bottom_y - top_y))
    cv2.rectangle(img, (x1 + 2, bottom_y - fill_height), (x2 - 2, bottom_y), (90, 180, 255), thickness=-1)

    # Handle
    handle_y = int(bottom_y - value * (bottom_y - top_y))
    cv2.circle(img, (cx, handle_y), SLIDER_HANDLE_RADIUS, (255, 255, 255), thickness=-1)
    cv2.circle(img, (cx, handle_y), SLIDER_HANDLE_RADIUS, (60, 60, 60), thickness=2)

    # Percent text
    pct = int(round(value * 100))
    cv2.putText(img, f"{pct}%", (x1 - 10 - 70, handle_y + 6),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)

    return (x1, top_y, x2, bottom_y)


# -------------------- Main loop --------------------
vc = VolumeController(APP_NAME)

try:
    while True:
        success, img = cap.read()
        if not success:
            break

        imgRGB = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        results = hands.process(imgRGB)

        pinch_center = None

        if results.multi_hand_landmarks:
            for handLms in results.multi_hand_landmarks:
                for idx, lm in enumerate(handLms.landmark):
                    h, w, _ = img.shape
                    cx, cy = int(lm.x * w), int(lm.y * h)

                    if idx == 0:
                        coordDict[0] = {"wrist_X": cx, "wrist_Y": cy}
                    elif idx == 1:
                        coordDict[1] = {"thumbCMC_X": cx, "thumbCMC_Y": cy}
                    elif idx == 2:
                        coordDict[2] = {"thumbMCP_X": cx, "thumbMCP_Y": cy}
                    elif idx == 3:
                        coordDict[3] = {"thumbIP_X": cx, "thumbIP_Y": cy}
                    elif idx == 4:
                        coordDict[4] = {"thumbTIP_X": cx, "thumbTIP_Y": cy}
                    elif idx == 5:
                        coordDict[5] = {"indexMCP_X": cx, "indexMCP_Y": cy}
                    elif idx == 6:
                        coordDict[6] = {"indexPIP_X": cx, "indexPIP_Y": cy}
                    elif idx == 7:
                        coordDict[7] = {"indexDIP_X": cx, "indexDIP_Y": cy}
                    elif idx == 8:
                        coordDict[8] = {"indexTIP_X": cx, "indexTIP_Y": cy}
                    elif idx == 9:
                        coordDict[9] = {"middleMCP_X": cx, "middleMCP_Y": cy}
                    elif idx == 10:
                        coordDict[10] = {"middlePIP_X": cx, "middlePIP_Y": cy}
                    elif idx == 11:
                        coordDict[11] = {"middleDIP_X": cx, "middleDIP_Y": cy}
                    elif idx == 12:
                        coordDict[12] = {"middleTIP_X": cx, "middleTIP_Y": cy}
                    elif idx == 13:
                        coordDict[13] = {"ringMCP_X": cx, "ringMCP_Y": cy}
                    elif idx == 14:
                        coordDict[14] = {"ringPIP_X": cx, "ringPIP_Y": cy}
                    elif idx == 15:
                        coordDict[15] = {"ringDIP_X": cx, "ringDIP_Y": cy}
                    elif idx == 16:
                        coordDict[16] = {"ringTIP_X": cx, "ringTIP_Y": cy}
                    elif idx == 17:
                        coordDict[17] = {"pinkyMCP_X": cx, "pinkyMCP_Y": cy}
                    elif idx == 18:
                        coordDict[18] = {"pinkyPIP_X": cx, "pinkyPIP_Y": cy}
                    elif idx == 19:
                        coordDict[19] = {"pinkyDIP_X": cx, "pinkyDIP_Y": cy}
                    elif idx == 20:
                        coordDict[20] = {"pinkyTIP_X": cx, "pinkyTIP_Y": cy}

                mpDraw.draw_landmarks(img, handLms, mphands.HAND_CONNECTIONS)

                # ----- Slider logic for thumb+index -----
                pair = ("thumb", "index")
                if close_pair(pair):
                    curpos = get_current_pos(pair)
                    pinch_center = curpos

                    # Activate slider if not already visible; start at current system/app volume
                    if not slider_active:
                        vol = vc.get_volume()
                        slider_value = vol if (vol is not None) else slider_value
                        slider_active = True

                        # --- Align slider so handle is at finger Y for current volume ---
                        h, w = img.shape[:2]
                        slider_height = int(h * (SLIDER_BOTTOM_RATIO - SLIDER_TOP_RATIO))
                        # Place slider so handle is at curpos[1] for current volume
                        slider_start_center = [
                            curpos[0],
                            int(curpos[1] + (slider_value * slider_height) - slider_height // 2)
                        ]
                    # Always keep slider at the start pinch position
                    slider_center = slider_start_center if slider_start_center is not None else curpos

                    # Map the finger Y to slider value, using the slider at the start position
                    h, w = img.shape[:2]
                    slider_height = int(h * (SLIDER_BOTTOM_RATIO - SLIDER_TOP_RATIO))
                    top_y = slider_center[1] - slider_height // 2
                    bottom_y = slider_center[1] + slider_height // 2
                    target_value = map_y_to_value(curpos[1], top_y, bottom_y)

                    # Smooth follow
                    slider_value = (1.0 - SLIDER_SMOOTH) * slider_value + SLIDER_SMOOTH * target_value
                    vc.set_volume(slider_value)

                    slider_last_seen_ms = int(time.time() * 1000)
                else:
                    slider_start_center = None  # Reset when not pinching
                    slider_active = False  # <-- Add this line

        # Draw slider if active or within grace period
        now_ms = int(time.time() * 1000)
        if slider_active and slider_start_center is not None:
            draw_slider(img, slider_value, slider_start_center[0], slider_start_center[1])
            if now_ms - slider_last_seen_ms > SLIDER_SHOW_MS:
                slider_active = False

        frame_count += 1
        if time.time() - pTime > 1:
            fps = frame_count
            frame_count = 0
            pTime = time.time()
            # Optional FPS text:
            # cv2.putText(img, f"FPS: {fps}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, (255,255,255), 2)

        cv2.imshow("Image", img)
        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

finally:
    # Clean shutdown to avoid destructor races
    try:
        hands.close()
    except Exception:
        pass
    try:
        cap.release()
    except Exception:
        pass
    try:
        cv2.destroyAllWindows()
    except Exception:
        pass
    try:
        vc.close()
    except Exception:
        pass
