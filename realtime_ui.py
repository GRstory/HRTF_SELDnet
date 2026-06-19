"""
SELD File Visualization UI
MP4 / MP3 / WAV 파일을 입력으로 실시간 SELD 결과를 표시합니다.

Usage:
  python realtime_ui.py <file.mp4>
  python realtime_ui.py <file.mp3>

조작:
  Q      : 종료
  Space  : 일시정지 / 재생
  ← →   : 5초 앞뒤 탐색
"""

import os
import sys
import time
import pickle
import argparse
import threading

import numpy as np
import cv2
import torch
import librosa
import sounddevice as sd

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(BASE_DIR, 'baseline'))
from model import SELDModel  # noqa: E402
import utils as baseline_utils  # noqa: E402

# ── 설정 ─────────────────────────────────────────────────────────────────────

CHECKPOINT = os.path.join(
    BASE_DIR, 'baseline', 'checkpoints',
    'SELDnet_audio_multiACCDOA_20260618_142537'
)
DEVICE = 'cuda:0' if torch.cuda.is_available() else 'cpu'

CLASS_NAMES = [
    'Engine', 'Burning Fire', 'Footsteps', 'Gunshot',
    'Speech', 'Explosion', 'Blade', 'Door',
]
CLASS_COLORS = [
    (0,  165, 255),   # Engine       - 주황
    (30,  60, 255),   # Burning Fire - 빨강
    (50, 220,  50),   # Footsteps    - 초록
    (0,  240, 240),   # Gunshot      - 노랑
    (240, 200,  0),   # Speech       - 하늘
    (255,  50,  50),  # Explosion    - 파랑
    (255,   0, 220),  # Blade        - 보라
    (180, 160, 255),  # Door         - 분홍
]

SR             = 24_000
BUF_SECS       = 5
BUF_LEN        = SR * BUF_SECS
HOP_MEL        = int(SR * 0.02)
WIN_LEN        = HOP_MEL * 2
N_FFT          = 1024
N_MELS         = 64
N_FRAMES       = 250
THRESH         = 0.5
INFER_INTERVAL = 0.3     # 추론 주기(초)
TARGET_FPS     = 30.0    # 오디오 전용 파일 재생 FPS

WIN_W, WIN_H = 1280, 720
VID_W        = 840
PANEL_X      = VID_W + 1
PANEL_W      = WIN_W - VID_W

VIDEO_EXTS = {'.mp4', '.mov', '.avi', '.mkv', '.webm'}

# ── 모델 로드 ─────────────────────────────────────────────────────────────────

def load_model():
    cfg_path = os.path.join(CHECKPOINT, 'config.pkl')
    with open(cfg_path, 'rb') as f:
        params = pickle.load(f)
    mdl = SELDModel(params=params).to(DEVICE)
    ckpt = torch.load(
        os.path.join(CHECKPOINT, 'best_model.pth'),
        map_location=DEVICE, weights_only=False,
    )
    mdl.load_state_dict(ckpt['seld_model'])
    mdl.eval()
    return mdl, params

# ── 특징 추출 ─────────────────────────────────────────────────────────────────

def buf_to_tensor(buf: np.ndarray) -> torch.Tensor:
    """buf: (2, BUF_LEN) → (1, 2, T, N_MELS) matching training preprocessing."""
    feat = baseline_utils.extract_log_mel_spectrogram(
        buf, SR, N_FFT, HOP_MEL, WIN_LEN, N_MELS
    )  # (2, T, N_MELS)
    return torch.tensor(feat, dtype=torch.float32).unsqueeze(0)  # (1, 2, T, N_MELS)

# ── 출력 디코딩 ───────────────────────────────────────────────────────────────

def decode(logits: np.ndarray, nb_classes: int) -> list:
    """Returns [(class_idx, az_deg, dist_m), ...] 최근 500ms 기준, 클래스 중복 제거."""
    pred   = logits[0]
    recent = pred[-5:].mean(axis=0)

    seen, results = set(), []
    nc = nb_classes
    for track in range(3):
        base = track * 3 * nc
        x    = recent[base        : base + nc]
        y    = recent[base + nc   : base + 2*nc]
        dist = recent[base + 2*nc : base + 3*nc]
        mag  = np.hypot(x, y)
        for cls in range(nc):
            if mag[cls] > THRESH and cls not in seen:
                seen.add(cls)
                az     = float(np.degrees(np.arctan2(y[cls], x[cls])))
                dist_m = float(max(dist[cls], 0.0) * 10)
                results.append((cls, az, dist_m))
    return results

# ── 드로잉 유틸 ───────────────────────────────────────────────────────────────

def draw_radar(canvas: np.ndarray, dets: list, cx: int, cy: int, r: int):
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.circle(canvas, (cx, cy), r, (32, 32, 32), -1)
    for frac in (0.33, 0.67, 1.0):
        cv2.circle(canvas, (cx, cy), int(r * frac), (65, 65, 65), 1)
    cv2.line(canvas, (cx, cy - r), (cx, cy + r), (55, 55, 55), 1)
    cv2.line(canvas, (cx - r, cy), (cx + r, cy), (55, 55, 55), 1)
    for label, ox, oy in [
        ('F',  -5, -r - 8), ('B',  -5,  r + 16),
        ('L', -r - 20, 5), ('R',  r + 5,  5),
    ]:
        cv2.putText(canvas, label, (cx + ox, cy + oy), font, 0.4, (110, 110, 110), 1)
    cv2.circle(canvas, (cx, cy), 6, (220, 220, 220), -1)
    for cls_idx, az_deg, _ in dets:
        rad = np.radians(az_deg)
        px  = int(cx + np.sin(rad) * r * 0.82)
        py  = int(cy - np.cos(rad) * r * 0.82)
        col = CLASS_COLORS[cls_idx]
        cv2.line(canvas, (cx, cy), (px, py), col, 1)
        cv2.circle(canvas, (px, py), 10, col, -1)
        cv2.circle(canvas, (px, py), 10, (255, 255, 255), 1)
        cv2.putText(canvas, CLASS_NAMES[cls_idx][:4],
                    (px + 13, py + 5), font, 0.35, col, 1)


def draw_event_list(canvas: np.ndarray, dets: list, x0: int, y0: int):
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(canvas, 'DETECTED EVENTS', (x0, y0), font, 0.52, (200, 200, 200), 1)
    cv2.line(canvas, (x0, y0 + 8), (x0 + PANEL_W - 30, y0 + 8), (70, 70, 70), 1)
    if not dets:
        cv2.putText(canvas, '(없음)', (x0 + 12, y0 + 36),
                    font, 0.48, (90, 90, 90), 1)
        return
    for i, (cls_idx, az_deg, dist_m) in enumerate(dets):
        y   = y0 + 36 + i * 36
        col = CLASS_COLORS[cls_idx]
        cv2.rectangle(canvas, (x0, y - 14), (x0 + 10, y + 2), col, -1)
        label = f'{CLASS_NAMES[cls_idx]:<13}  {az_deg:+.0f}\xb0'
        cv2.putText(canvas, label, (x0 + 18, y), font, 0.48, col, 1)


def draw_progress_bar(canvas: np.ndarray, cur_t: float, total_t: float,
                      x0: int, y0: int, w: int):
    font    = cv2.FONT_HERSHEY_SIMPLEX
    frac    = min(cur_t / total_t, 1.0) if total_t > 0 else 0.0
    filled  = int(frac * w)
    mm, ss  = divmod(int(cur_t), 60)
    tm, ts  = divmod(int(total_t), 60)
    cv2.putText(canvas, f'{mm:02d}:{ss:02d} / {tm:02d}:{ts:02d}',
                (x0, y0 - 4), font, 0.38, (120, 120, 120), 1)
    cv2.rectangle(canvas, (x0, y0), (x0 + w, y0 + 8), (50, 50, 50), -1)
    cv2.rectangle(canvas, (x0, y0), (x0 + filled, y0 + 8), (0, 160, 80), -1)

# ── 메인 ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description='SELD File Visualization')
    parser.add_argument('file', help='입력 파일 (mp4 / mp3 / wav)')
    args = parser.parse_args()

    if not os.path.exists(args.file):
        print(f'[오류] 파일을 찾을 수 없습니다: {args.file}')
        sys.exit(1)

    # 모델 로드
    print('[SELD] 모델 로딩 중...')
    model, model_params = load_model()
    nb_classes = model_params['nb_classes']
    print(f'[SELD] 모델 준비 완료 ({DEVICE})  nb_classes={nb_classes}')

    # 오디오 로드
    print('[오디오] 로딩 중... (시간이 걸릴 수 있습니다)')
    audio, _ = librosa.load(args.file, sr=SR, mono=False)
    if audio.ndim == 1:
        audio = np.stack([audio, audio])
    total_samples = audio.shape[1]
    total_secs    = total_samples / SR
    print(f'[오디오] {total_secs:.1f}초 로드 완료')

    # 앞에 5초 무음 패딩 → 영상 t=0부터 즉시 추론 가능
    silence      = np.zeros((2, BUF_LEN), dtype=np.float32)
    padded_audio = np.concatenate([silence, audio], axis=1)

    # ── 오디오 재생 설정 ──────────────────────────────────────────────────────
    audio_T      = audio.T.astype(np.float32)   # (samples, 2)
    audio_total  = len(audio_T)
    audio_pos    = [0]   # 현재 재생 샘플 위치 (스레드 공유)
    audio_lock   = threading.Lock()

    def _audio_cb(outdata, frames, time_info, status):
        with audio_lock:
            pos = audio_pos[0]
        end    = pos + frames
        chunk  = audio_T[pos:end]
        n      = len(chunk)
        outdata[:n]  = chunk
        if n < frames:
            outdata[n:] = 0
        with audio_lock:
            audio_pos[0] = min(end, audio_total)

    audio_stream = sd.OutputStream(
        samplerate=SR, channels=2, dtype='float32',
        callback=_audio_cb, blocksize=512,
    )
    audio_stream.start()

    # 비디오 열기 (mp4 등)
    ext = os.path.splitext(args.file)[1].lower()
    cap = None
    fps = TARGET_FPS
    if ext in VIDEO_EXTS:
        cap = cv2.VideoCapture(args.file)
        if cap.isOpened():
            fps = cap.get(cv2.CAP_PROP_FPS) or TARGET_FPS
            print(f'[비디오] {fps:.1f} FPS')
        else:
            cap = None
            print('[비디오] 열 수 없습니다. 오디오 전용 모드로 실행합니다.')

    frame_dur = 1.0 / fps

    # 재생 상태
    dets              = []
    paused            = False
    current_frame     = 0
    last_infer_sample = -(BUF_LEN + 1)

    cv2.namedWindow('SELD Monitor', cv2.WINDOW_NORMAL)
    cv2.resizeWindow('SELD Monitor', WIN_W, WIN_H)
    cv2.setWindowProperty('SELD Monitor', cv2.WND_PROP_TOPMOST, 1)

    RADAR_CX = PANEL_X + PANEL_W // 2
    RADAR_CY = 195
    RADAR_R  = 155
    LIST_X   = PANEL_X + 18
    LIST_Y   = 395
    BAR_X    = PANEL_X + 18
    BAR_Y    = WIN_H - 50
    BAR_W    = PANEL_W - 36

    fname = os.path.basename(args.file)

    while True:
        now = time.perf_counter()

        with audio_lock:
            current_sample = audio_pos[0]
        current_time  = current_sample / SR
        current_frame = int(current_time * fps)

        if not paused:
            if current_time >= total_secs or current_sample >= audio_total:
                print('[완료] 파일 재생 완료')
                break

            # 추론: padded_audio[t*SR : (t+5)*SR] → 영상 t=0부터 즉시 풀 창
            if current_sample - last_infer_sample >= int(INFER_INTERVAL * SR):
                buf = padded_audio[:, current_sample : current_sample + BUF_LEN]
                try:
                    feat = buf_to_tensor(buf).to(DEVICE)
                    with torch.no_grad():
                        logits = model(feat, None)
                    dets = decode(logits.cpu().numpy(), nb_classes)
                except Exception as e:
                    print(f'[추론] 오류: {e}')
                last_infer_sample = current_sample

        # 캔버스 생성
        canvas = np.zeros((WIN_H, WIN_W, 3), dtype=np.uint8)

        # 비디오 영역
        if cap is not None:
            cap.set(cv2.CAP_PROP_POS_FRAMES, current_frame)
            ret, vid = cap.read()
            if ret:
                canvas[:, :VID_W] = cv2.resize(vid, (VID_W, WIN_H))
        else:
            canvas[:, :VID_W] = (12, 12, 20)
            cv2.putText(canvas, fname,
                        (20, WIN_H // 2 - 10),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.65, (70, 70, 80), 1)
            cv2.putText(canvas, 'Audio Only',
                        (20, WIN_H // 2 + 20),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45, (50, 50, 60), 1)

        # 우측 패널
        canvas[:, VID_W:] = (22, 22, 22)
        cv2.line(canvas, (VID_W, 0), (VID_W, WIN_H), (70, 70, 70), 2)

        # 헤더
        cv2.putText(canvas, 'SELD MONITOR',
                    (PANEL_X + 85, 36), cv2.FONT_HERSHEY_DUPLEX,
                    0.78, (240, 240, 240), 1)
        cv2.line(canvas, (PANEL_X + 14, 48), (WIN_W - 14, 48), (65, 65, 65), 1)

        draw_radar(canvas, dets, RADAR_CX, RADAR_CY, RADAR_R)
        draw_event_list(canvas, dets, LIST_X, LIST_Y)
        draw_progress_bar(canvas, current_time, total_secs, BAR_X, BAR_Y, BAR_W)

        hint = '||  PAUSED  (Space: 재생 / ←→: 탐색 / Q: 종료)' if paused \
               else 'Q: 종료   Space: 일시정지   ← →: ±5초'
        hint_col = (200, 100, 100) if paused else (80, 80, 80)
        cv2.putText(canvas, hint,
                    (PANEL_X + 18, WIN_H - 10),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.33, hint_col, 1)

        cv2.imshow('SELD Monitor', canvas)
        key = cv2.waitKeyEx(1)

        if key in (ord('q'), ord('Q')):
            break
        elif key == ord(' '):
            if paused:
                audio_stream.start()
                paused = False
            else:
                audio_stream.stop()
                paused = True
        elif key in (81, 2, 0x250000, 65361):   # ← (Linux / Windows / macOS)
            with audio_lock:
                audio_pos[0] = max(0, audio_pos[0] - 5 * SR)
            last_infer_sample = -(BUF_LEN + 1)
            dets = []
        elif key in (83, 3, 0x270000, 65363):   # →
            with audio_lock:
                audio_pos[0] = min(audio_total, audio_pos[0] + 5 * SR)
            last_infer_sample = -(BUF_LEN + 1)
            dets = []

        # FPS 조절
        elapsed = time.perf_counter() - now
        sleep_t = frame_dur - elapsed
        if sleep_t > 0:
            time.sleep(sleep_t)

    audio_stream.stop()
    audio_stream.close()
    if cap:
        cap.release()
    cv2.destroyAllWindows()


if __name__ == '__main__':
    main()
