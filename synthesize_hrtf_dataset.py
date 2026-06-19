#!/usr/bin/env python3
"""
synthesize_hrtf_dataset.py

DCASE 2025 Task 3 호환 바이노럴 스테레오 SELD 합성 데이터셋 생성기.

NIGENS 사운드 이벤트 및/또는 커스텀 오디오 클립을 HRTF(SOFA 형식)로
공간화하여 스테레오 장면을 합성하고, 대응하는 DCASE 메타데이터 CSV를 생성합니다.

출력 디렉터리 구조:
    <output_dir>/
    ├── stereo_dev/dev-train-synth/fold1_synth00000.wav
    └── metadata_dev/dev-train-synth/fold1_synth00000.csv

CSV 형식 (DCASE 2025 Task 3):
    frame_idx, class_idx, track_num, azimuth, elevation, distance
    - azimuth  : 정수, 도(°), 전면 반구 -90 ~ +90
    - elevation: 정수, 도(°), -90 ~ +90
    - distance : 정수, 데시미터(dm) = metres × 10  (utils.py 가 /100 으로 정규화)

사용법:
    python synthesize_hrtf_dataset.py \\
        --nigens_dir  /path/to/NIGENS \\
        --custom_dir  /path/to/custom_clips \\
        --hrtf_sofa   /path/to/hrtf.sofa \\
        --output_dir  ../DCASE2025_SELD_dataset \\
        --n_scenes    5000

    # SOFA 파일 없이 ITD/ILD 근사 모델 사용:
    python synthesize_hrtf_dataset.py \\
        --nigens_dir /path/to/NIGENS \\
        --output_dir ../DCASE2025_SELD_dataset

    python synthesize_hrtf_dataset.py --help

HRTF SOFA 파일 무료 다운로드:
    MIT KEMAR : https://sound.media.mit.edu/resources/KEMAR.html
    CIPIC     : https://www.ece.ucdavis.edu/cipic/spatial-sound/hrtf-data/
    SADIE-II  : https://www.york.ac.uk/sadie-project/database.html
    (Zenodo 에서도 다수의 SOFA 파일 검색 가능)

NIGENS 다운로드:
    https://zenodo.org/record/2535878
"""

from __future__ import annotations

import argparse
import glob
import math
import os
import random
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import h5py
import librosa
import numpy as np
import soundfile as sf
from scipy.signal import fftconvolve
from tqdm import tqdm


# ──────────────────────────────────────────────────────────────────────────────
# DCASE 2025 Task 3 상수
# ──────────────────────────────────────────────────────────────────────────────

SAMPLE_RATE   = 24_000
CLIP_DURATION = 5.0
CLIP_SAMPLES  = int(SAMPLE_RATE * CLIP_DURATION)   # 120 000
FRAME_HOP_S   = 0.10                               # 100 ms hop
N_FRAMES      = int(CLIP_DURATION / FRAME_HOP_S)   # 50 frames / clip
FRAME_SAMPLES = int(SAMPLE_RATE * FRAME_HOP_S)     # 2 400 samples / frame

# utils.py 의 dist_label = active_event[4] / 100 에 맞춰
# CSV 에는 metres * DIST_SCALE(정수)를 저장 → /100 후 0.1~1.0 범위
DIST_SCALE = 10   # 1 m = 10 dm, 10 m = 100 dm; /100 → 0.1 ~ 1.0

CAMERA_FOV_DEG = 100.0   # STARSS23/DCASE2025 수평 FOV

# ── 사용자 정의 5개 클래스 ──────────────────────────────────────────────────
# 커스텀 데이터 추가 시 커스텀 폴더 이름을 아래 인덱스에 맞춰 지정하세요.
# 예) custom_dir/0_crash/, custom_dir/3_footsteps/
DCASE_CLASSES: List[str] = [
    "Engine",        # 0  — NIGENS: engine
    "Burning Fire",  # 1  — NIGENS: fire
    "Footsteps",     # 2  — NIGENS: footsteps
    "Gunshot",       # 3  — 커스텀 전용 (NIGENS 없음)
    "Speech",        # 4  — NIGENS: femalespeech / malespeech / femalescream / malescream
    "Explosion",     # 5  — 커스텀 전용 (NIGENS 없음)
    "Blade",         # 6  — 커스텀 전용 (NIGENS 없음)
    "Door",          # 7  — 커스텀 전용 (NIGENS 없음)
]

# NIGENS 서브폴더 이름 → 위 클래스 인덱스
# Gunshot·Explosion·Blade·Door 는 NIGENS 에 없으므로
# --custom_dir 에서 3_gunshot/ 5_explosion/ 6_blade/ 7_door/ 로 추가하세요.
NIGENS_TO_DCASE: Dict[str, int] = {
    "engine":         0,   # Engine
    "fire":           1,   # Burning Fire
    "footsteps":      2,   # Footsteps
    "femalespeech":   4,   # Speech
    "malespeech":     4,   # Speech
}

# CSV 헤더 (utils.py load_labels 와 일치)
_CSV_HEADER = "frame_idx,class_idx,track_num,azimuth,elevation,distance"

# ── 버스트 합성 설정 ─────────────────────────────────────────────────────────
# 키: DCASE 클래스 인덱스 / 값: 반복 횟수 범위 + 발사 간격(ms) 범위
# 여기 없는 클래스는 단발(파일 전체) 그대로 사용.
BURST_CONFIG: Dict[int, Dict[str, int]] = {
    2: {  # Footsteps — 걷기 리듬
        "n_min":          4,
        "n_max":         20,
        "interval_ms_min": 280,   # 빠른 걸음
        "interval_ms_max": 700,   # 느린 걸음
    },
}

# 키: DCASE 클래스 인덱스 / 값: 추출 구간 길이(초) 범위 + 시작 위치 제한 비율
# 여기 있는 클래스는 클립 전체 대신 지정 범위 내 랜덤 구간만 잘라서 사용.
CROP_CONFIG: Dict[int, Dict] = {
    3: {  # Gunshot — 연사 클립에서 1~5초 랜덤 크롭
        "dur_min_s": 1.0,
        "dur_max_s": 5.0,
    },
}


# ──────────────────────────────────────────────────────────────────────────────
# HRTF 데이터베이스
# ──────────────────────────────────────────────────────────────────────────────

class HRTFDatabase:
    """
    SOFA 형식 HRTF 파일을 로드하고 방향별 최근접 HRTF 쌍을 반환.
    SOFA 파일이 없으면 ITD/ILD 근사 모델로 폴백.
    """

    def __init__(self, sofa_path: Optional[str] = None, target_sr: int = SAMPLE_RATE):
        self.target_sr  = target_sr
        self.use_simple = sofa_path is None

        if self.use_simple:
            warnings.warn(
                "SOFA 파일 미제공 — 단순 ITD/ILD 모델을 사용합니다.\n"
                "공간감은 생성되지만 실측 HRTF보다 정확도가 낮습니다.\n"
                "정확한 바이노럴 합성을 위해 --hrtf_sofa 를 지정하세요.",
                UserWarning,
                stacklevel=2,
            )
        else:
            self._load_sofa(sofa_path)

    # ── SOFA 로더 ─────────────────────────────────────────────────────────────

    def _load_sofa(self, path: str) -> None:
        """HDF5 기반 SOFA 파일에서 HRTF 어레이와 방향 테이블을 로드."""
        with h5py.File(path, "r") as f:
            # (M, 3): 각 측정의 [azimuth_deg, elevation_deg, radius_m]
            positions = np.array(f["SourcePosition"])
            # (M, 2, N_ir): 측정 × 귀 × IR 샘플
            hrtfs = np.array(f["Data.IR"])
            try:
                hrtf_sr = int(np.atleast_1d(f["Data.SamplingRate"][()])[0])
            except (KeyError, IndexError, TypeError):
                hrtf_sr = 44_100
                warnings.warn(f"Data.SamplingRate 읽기 실패, {hrtf_sr} Hz 가정", UserWarning)

        self._az_rad = np.radians(positions[:, 0])
        self._el_rad = np.radians(positions[:, 1])

        # 필요 시 HRTF 를 target_sr 로 리샘플
        if hrtf_sr != self.target_sr:
            print(f"  HRTF 리샘플: {hrtf_sr} Hz → {self.target_sr} Hz …")
            ch_list = [
                librosa.resample(
                    hrtfs[:, ch, :].astype(np.float32),
                    orig_sr=hrtf_sr,
                    target_sr=self.target_sr,
                )
                for ch in range(2)
            ]
            self._hrtfs = np.stack(ch_list, axis=1).astype(np.float32)
        else:
            self._hrtfs = hrtfs.astype(np.float32)

        print(
            f"  HRTF 로드 완료: {len(positions)} 방향, "
            f"IR 길이 {self._hrtfs.shape[-1]} 샘플 @ {self.target_sr} Hz"
        )

    # ── 방향 조회 ─────────────────────────────────────────────────────────────

    def get_hrtf(self, azimuth_deg: float, elevation_deg: float = 0.0) -> np.ndarray:
        """
        요청 방향에 가장 가까운 HRTF 쌍 (2, N_ir) 반환.
        SOFA 파일이 없으면 합성 ITD/ILD 임펄스 응답 반환.
        """
        if self.use_simple:
            return self._simple_hrtf(azimuth_deg, elevation_deg)

        q_az = math.radians(azimuth_deg)
        q_el = math.radians(elevation_deg)

        # 구면 내적 거리 → 가장 가까운 측정 인덱스
        cos_dist = (
            math.sin(q_el) * np.sin(self._el_rad)
            + math.cos(q_el) * np.cos(self._el_rad) * np.cos(q_az - self._az_rad)
        )
        idx = int(np.argmax(np.clip(cos_dist, -1.0, 1.0)))
        return self._hrtfs[idx]   # (2, N_ir)

    def _simple_hrtf(self, azimuth_deg: float, elevation_deg: float) -> np.ndarray:
        """
        Woodworth ITD 공식 + 1차 ILD 근사로 최소 IR 쌍 합성.
        실제 HRTF 대비 주파수 의존성 없음 — 방향성은 재현되나 음색 변화 없음.
        """
        HEAD_RADIUS = 0.0875    # m (표준 성인 머리 반경)
        SOUND_SPEED = 343.0     # m/s
        IR_LEN      = 256       # 샘플

        az  = math.radians(azimuth_deg)
        el  = math.radians(elevation_deg)

        # ITD (Woodworth): 오른쪽 양수 → 오른쪽 귀 앞섬
        itd_s    = (HEAD_RADIUS / SOUND_SPEED) * (az + math.sin(az))
        itd_samp = min(int(abs(itd_s) * self.target_sr), IR_LEN - 1)

        # ILD: 오른쪽 방향 → 오른쪽 귀 레벨 높음
        ild_db  = 8.0 * math.sin(az) * math.cos(el)
        ild_lin = 10.0 ** (ild_db / 20.0)

        ir_l = np.zeros(IR_LEN, dtype=np.float32)
        ir_r = np.zeros(IR_LEN, dtype=np.float32)

        if itd_s >= 0:   # 오른쪽 소스 → 오른쪽 귀 선도
            ir_r[0]         = float(ild_lin)
            ir_l[itd_samp]  = 1.0
        else:             # 왼쪽 소스 → 왼쪽 귀 선도
            ir_l[0]         = 1.0 / max(ild_lin, 1e-6)
            ir_r[itd_samp]  = 1.0

        return np.stack([ir_l, ir_r])   # (2, IR_LEN)


# ──────────────────────────────────────────────────────────────────────────────
# AudioClip: 소스 파일 + 활성 구간 정보
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class AudioClip:
    """
    하나의 오디오 소스 이벤트를 나타냄.

    onset_s / offset_s:
        - NIGENS .txt 또는 커스텀 사이드카 .txt 가 있으면 해당 값 사용.
        - offset_s == -1.0 이면 파일 끝까지 (annotation 없음).

    auto_trim:
        - True이면 로드 시 librosa.effects.trim 으로 무음 구간 자동 제거.
        - 커스텀 데이터에 annotation 없을 때 사용.
    """
    path:      str
    onset_s:   float = 0.0
    offset_s:  float = -1.0   # -1.0 = 파일 끝
    auto_trim: bool  = False


# ──────────────────────────────────────────────────────────────────────────────
# 사운드 풀 구성
# ──────────────────────────────────────────────────────────────────────────────

def build_sound_pool(
    nigens_dir: Optional[str],
    custom_dir: Optional[str],
) -> Dict[int, List[AudioClip]]:
    """
    NIGENS 및/또는 커스텀 디렉터리를 스캔하여
    { DCASE 클래스 인덱스: [AudioClip, ...] } 딕셔너리 반환.

    NIGENS:
        각 오디오 파일과 동명의 .txt annotation 파일을 파싱해
        onset~offset 구간만 이벤트로 등록.
        .txt 없으면 전체 파일 사용.

    커스텀 (--custom_dir):
        폴더명: '<idx>_label'  또는  NIGENS 폴더명
        - 동명 .txt 있음 → annotation 파싱 (NIGENS 와 동일 형식)
        - .txt 없음      → 로드 시 자동 트리밍(auto_trim=True)

    커스텀 annotation .txt 형식 (탭 또는 공백 구분):
        onset_s  offset_s  [label(무시)]
        예)  0.30  2.85  gunshot
    """
    pool: Dict[int, List[AudioClip]] = {}

    def _add(cls_idx: int, clips: List[AudioClip]) -> None:
        pool.setdefault(cls_idx, []).extend(clips)

    # ── NIGENS ──────────────────────────────────────────────────────────────
    if nigens_dir and os.path.isdir(nigens_dir):
        print(f"\n[NIGENS] 스캔: {nigens_dir}")
        for entry in sorted(os.scandir(nigens_dir), key=lambda e: e.name):
            if not entry.is_dir():
                continue
            key     = entry.name.lower()
            cls_idx = NIGENS_TO_DCASE.get(key)
            if cls_idx is None:
                print(f"  건너뜀 (미매핑): {entry.name!r}")
                continue
            clips = _collect_nigens_clips(entry.path)
            if clips:
                _add(cls_idx, clips)
                ann = sum(1 for c in clips if c.offset_s > 0)
                print(f"  {entry.name!r} → [{cls_idx}] «{DCASE_CLASSES[cls_idx]}» "
                      f"({len(clips)} 구간, annotation {ann}개)")
    elif nigens_dir:
        warnings.warn(f"NIGENS 디렉터리를 찾을 수 없음: {nigens_dir}", UserWarning)

    # ── 커스텀 클립 ──────────────────────────────────────────────────────────
    if custom_dir and os.path.isdir(custom_dir):
        print(f"\n[custom] 스캔: {custom_dir}")
        for entry in sorted(os.scandir(custom_dir), key=lambda e: e.name):
            if not entry.is_dir():
                continue
            key     = entry.name.lower()
            cls_idx = _parse_leading_int(key)
            if cls_idx is None:
                cls_idx = NIGENS_TO_DCASE.get(key)
            if cls_idx is None or not (0 <= cls_idx < len(DCASE_CLASSES)):
                print(f"  건너뜀 (미인식): {entry.name!r}  "
                      f"→ 폴더명을 '<idx>_label' 또는 NIGENS 이름으로 지정하세요.")
                continue
            clips = _collect_custom_clips(entry.path)
            if clips:
                _add(cls_idx, clips)
                ann   = sum(1 for c in clips if c.offset_s > 0)
                atrim = sum(1 for c in clips if c.auto_trim)
                print(f"  {entry.name!r} → [{cls_idx}] «{DCASE_CLASSES[cls_idx]}» "
                      f"({len(clips)} 구간: annotation {ann}개 / auto-trim {atrim}개)")
    elif custom_dir:
        warnings.warn(f"커스텀 디렉터리를 찾을 수 없음: {custom_dir}", UserWarning)

    if not pool:
        raise RuntimeError(
            "사운드 풀이 비어 있습니다.\n"
            "--nigens_dir 또는 --custom_dir 경로를 확인하세요."
        )

    total = sum(len(v) for v in pool.values())
    print(f"\n사운드 풀 완성: {len(pool)}개 클래스, 총 {total}개 구간\n")
    return pool


def _collect_nigens_clips(directory: str) -> List[AudioClip]:
    """
    NIGENS 클래스 폴더 스캔.
    오디오마다 동명 .txt 를 파싱 → 각 행이 하나의 AudioClip.
    .txt 없으면 전체 파일을 하나의 AudioClip 으로 등록.
    """
    clips: List[AudioClip] = []
    for path in _audio_paths(directory):
        stem    = os.path.splitext(path)[0]
        txt     = stem + ".txt"
        if os.path.isfile(txt):
            for onset_s, offset_s in _parse_annotation_txt(txt):
                clips.append(AudioClip(path=path, onset_s=onset_s, offset_s=offset_s))
        else:
            clips.append(AudioClip(path=path))   # 전체 파일
    return clips


def _collect_custom_clips(directory: str) -> List[AudioClip]:
    """커스텀 클래스 폴더 스캔. 파일 전체를 그대로 사용."""
    return [AudioClip(path=p) for p in _audio_paths(directory)]


def _parse_annotation_txt(txt_path: str) -> List[Tuple[float, float]]:
    """
    탭/공백 구분 annotation 파일 파싱.
    각 행: onset_s  offset_s  [label(무시)]
    유효한 (onset, offset) 쌍만 반환.
    """
    segments: List[Tuple[float, float]] = []
    with open(txt_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            try:
                onset_s  = float(parts[0])
                offset_s = float(parts[1])
                if offset_s > onset_s >= 0:
                    segments.append((onset_s, offset_s))
            except ValueError:
                continue
    return segments


def _audio_paths(directory: str) -> List[str]:
    """디렉터리 내 오디오 파일 경로 재귀 수집."""
    paths: List[str] = []
    for ext in ("*.wav", "*.flac", "*.ogg", "*.oga", "*.mp3"):
        paths.extend(glob.glob(os.path.join(directory, "**", ext), recursive=True))
    return sorted(paths)


def _parse_leading_int(name: str) -> Optional[int]:
    """'4_gunshot' → 4, '12_knock' → 12, 'engine' → None."""
    try:
        return int(name.split("_", 1)[0])
    except ValueError:
        return None


# ──────────────────────────────────────────────────────────────────────────────
# 오디오 유틸리티
# ──────────────────────────────────────────────────────────────────────────────

def load_segment(clip: AudioClip) -> np.ndarray:
    """
    AudioClip 에 따라 오디오를 로드하고 float32 모노 @ SAMPLE_RATE 로 반환.

    우선순위:
      1. annotation 있음 (offset_s > 0): onset~offset 구간만 슬라이스
      2. auto_trim=True              : librosa.effects.trim 으로 무음 제거
      3. 기본                         : 파일 전체 반환
    """
    audio, sr = sf.read(clip.path, dtype="float32", always_2d=False)
    if audio.ndim == 2:
        audio = audio.mean(axis=1)
    if sr != SAMPLE_RATE:
        audio = librosa.resample(audio, orig_sr=sr, target_sr=SAMPLE_RATE)

    if clip.offset_s > 0:                          # annotation 구간
        s = int(clip.onset_s  * SAMPLE_RATE)
        e = int(clip.offset_s * SAMPLE_RATE)
        audio = audio[s:e]
    elif clip.auto_trim:                            # 무음 자동 제거
        audio, _ = librosa.effects.trim(audio, top_db=20)

    return audio


def spatialize(mono: np.ndarray, hrtf: np.ndarray) -> np.ndarray:
    """
    모노 신호를 HRTF 쌍으로 컨볼루션 → 스테레오 (2, T).
    full 모드 컨볼루션 후 원본 길이로 트리밍 (무향실 HRTF 가정).
    """
    n = len(mono)
    left  = fftconvolve(mono, hrtf[0], mode="full")[:n]
    right = fftconvolve(mono, hrtf[1], mode="full")[:n]
    return np.stack([left, right]).astype(np.float32)


def synthesize_burst(
    single_shot: np.ndarray,
    n_shots: int,
    interval_ms_min: int,
    interval_ms_max: int,
) -> np.ndarray:
    """
    단발 클립을 n_shots 회 반복해 연사/발걸음 패턴을 생성.

    각 발사 간격은 [interval_ms_min, interval_ms_max] ms 범위에서 랜덤.
    반환값은 단발들을 침묵 간격으로 이어붙인 1-D float32 배열.
    전체 길이가 CLIP_SAMPLES 를 넘을 경우 generate_scene 에서 크롭됨.
    """
    iv_min = int(interval_ms_min * SAMPLE_RATE / 1000)
    iv_max = int(interval_ms_max * SAMPLE_RATE / 1000)
    parts: List[np.ndarray] = []
    for i in range(n_shots):
        parts.append(single_shot)
        if i < n_shots - 1:
            gap = random.randint(iv_min, iv_max)
            parts.append(np.zeros(gap, dtype=np.float32))
    return np.concatenate(parts)


def peak_normalize(signal: np.ndarray, target_dbfs: float = -3.0) -> np.ndarray:
    """피크 레벨을 target_dbfs dBFS 로 정규화."""
    peak = np.abs(signal).max()
    if peak < 1e-9:
        return signal
    return signal * (10.0 ** (target_dbfs / 20.0) / peak)


# ──────────────────────────────────────────────────────────────────────────────
# 장면 합성
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class ActiveEvent:
    class_idx:     int
    track_num:     int
    onset_sample:  int
    offset_sample: int
    azimuth_deg:   float
    elevation_deg: float
    distance_m:    float


def generate_scene(
    pool:           Dict[int, List[AudioClip]],
    hrtf_db:        HRTFDatabase,
    min_events:     int   = 1,
    max_events:     int   = 3,
    az_range:       Tuple[float, float] = (-90.0, 90.0),
    el_range:       Tuple[float, float] = (-30.0, 30.0),
    dist_range:     Tuple[float, float] = (1.0, 5.0),
    snr_range_db:   Tuple[float, float] = (-6.0, 6.0),
) -> Tuple[np.ndarray, List[ActiveEvent]]:
    """
    5초짜리 합성 SELD 장면 1개 생성.

    Returns:
        mix    : 스테레오 float32 배열 (2, CLIP_SAMPLES), 피크 정규화됨
        events : ActiveEvent 리스트 (메타데이터 CSV 생성용)
    """
    mix:    np.ndarray     = np.zeros((2, CLIP_SAMPLES), dtype=np.float32)
    events: List[ActiveEvent] = []

    n_events   = random.randint(min_events, max_events)
    class_list = list(pool.keys())

    for track_num in range(n_events):
        cls_idx = random.choice(class_list)
        clip    = random.choice(pool[cls_idx])

        try:
            audio = load_segment(clip)
        except Exception as exc:
            warnings.warn(f"파일 건너뜀 ({clip.path}): {exc}", UserWarning)
            continue

        if len(audio) == 0:
            continue

        # ── 버스트 합성 (Footsteps / Gunshot) ───────────────────────────────
        if cls_idx in BURST_CONFIG:
            cfg   = BURST_CONFIG[cls_idx]
            n     = random.randint(cfg["n_min"], cfg["n_max"])
            audio = synthesize_burst(
                audio,
                n_shots       = n,
                interval_ms_min = cfg["interval_ms_min"],
                interval_ms_max = cfg["interval_ms_max"],
            )

        # ── 클래스별 크롭 ────────────────────────────────────────────────────
        if cls_idx in CROP_CONFIG:
            cfg = CROP_CONFIG[cls_idx]
            dur_samples = random.randint(
                int(cfg["dur_min_s"] * SAMPLE_RATE),
                int(cfg["dur_max_s"] * SAMPLE_RATE),
            )
            max_start = max(0, len(audio) - dur_samples)
            crop_start = random.randint(0, max_start) if max_start > 0 else 0
            audio = audio[crop_start : crop_start + dur_samples]

        # ── 시간 배치 ────────────────────────────────────────────────────────
        if len(audio) >= CLIP_SAMPLES:
            # 긴 파일: 무작위 구간 크롭
            start = random.randint(0, len(audio) - CLIP_SAMPLES)
            audio = audio[start : start + CLIP_SAMPLES]
            onset = 0
        else:
            # 짧은 파일: 무작위 위치에 삽입
            onset = random.randint(0, CLIP_SAMPLES - len(audio))

        offset = min(onset + len(audio), CLIP_SAMPLES)
        chunk  = audio[: offset - onset]

        # ── 공간화 ───────────────────────────────────────────────────────────
        az   = random.uniform(*az_range)
        el   = random.uniform(*el_range)
        dist = random.uniform(*dist_range)

        hrtf    = hrtf_db.get_hrtf(az, el)
        spatial = spatialize(chunk, hrtf)                     # (2, len(chunk))

        # 이벤트별 무작위 레벨 (SNR 다양성 확보)
        snr_db  = random.uniform(*snr_range_db)
        spatial = peak_normalize(spatial, target_dbfs=snr_db)

        # ── 믹스에 합산 ──────────────────────────────────────────────────────
        mix[:, onset:offset] += spatial

        events.append(ActiveEvent(
            class_idx     = cls_idx,
            track_num     = track_num,
            onset_sample  = onset,
            offset_sample = offset,
            azimuth_deg   = az,
            elevation_deg = el,
            distance_m    = dist,
        ))

    # 최종 피크 정규화 (클리핑 방지)
    peak = np.abs(mix).max()
    if peak > 0.98:
        mix *= 0.98 / peak

    return mix, events


# ──────────────────────────────────────────────────────────────────────────────
# CSV 레이블 생성
# ──────────────────────────────────────────────────────────────────────────────

def events_to_csv(events: List[ActiveEvent]) -> str:
    """
    ActiveEvent 리스트를 DCASE 2025 Task 3 메타데이터 CSV 문자열로 변환.

    distance 단위: 데시미터(int) = metres × DIST_SCALE(10)
    utils.py 의 /100 정규화 후 0.1 ~ 1.0 범위 (1 m = 0.1, 10 m = 1.0).
    """
    rows = [_CSV_HEADER]
    for ev in events:
        onset_frame  = ev.onset_sample  // FRAME_SAMPLES
        offset_frame = math.ceil(ev.offset_sample / FRAME_SAMPLES)
        az_int   = int(round(ev.azimuth_deg))
        el_int   = int(round(ev.elevation_deg))
        dist_int = max(1, int(round(ev.distance_m * DIST_SCALE)))

        for f_idx in range(onset_frame, min(offset_frame, N_FRAMES)):
            rows.append(
                f"{f_idx},{ev.class_idx},{ev.track_num},"
                f"{az_int},{el_int},{dist_int}"
            )

    return "\n".join(rows) + "\n"


# ──────────────────────────────────────────────────────────────────────────────
# 데이터셋 생성 루프
# ──────────────────────────────────────────────────────────────────────────────

def generate_dataset(args: argparse.Namespace) -> None:
    random.seed(args.seed)
    np.random.seed(args.seed)

    # ── 출력 경로 ──────────────────────────────────────────────────────────
    audio_out = Path(args.output_dir) / "stereo_dev"   / args.split
    label_out = Path(args.output_dir) / "metadata_dev" / args.split
    audio_out.mkdir(parents=True, exist_ok=True)
    label_out.mkdir(parents=True, exist_ok=True)
    print(f"오디오 출력 → {audio_out}")
    print(f"레이블 출력 → {label_out}")

    # ── 사운드 풀 ──────────────────────────────────────────────────────────
    pool = build_sound_pool(args.nigens_dir, args.custom_dir)

    # ── HRTF 데이터베이스 ──────────────────────────────────────────────────
    print("HRTF 데이터베이스 로드 중 …")
    hrtf_db = HRTFDatabase(sofa_path=args.hrtf_sofa, target_sr=SAMPLE_RATE)

    # ── 합성 루프 ──────────────────────────────────────────────────────────
    print(f"\n장면 합성 시작: {args.n_scenes}개\n")
    for i in tqdm(range(args.n_scenes), desc="합성 중", unit="scene"):
        stem = f"{args.fold}_synth{i:05d}"

        mix, events = generate_scene(
            pool         = pool,
            hrtf_db      = hrtf_db,
            min_events   = args.min_events,
            max_events   = args.max_events,
            az_range     = (args.az_min, args.az_max),
            el_range     = (args.el_min, args.el_max),
            dist_range   = (args.dist_min, args.dist_max),
            snr_range_db = (args.snr_min, args.snr_max),
        )

        # 길이 보정 (정확히 CLIP_SAMPLES)
        if mix.shape[1] < CLIP_SAMPLES:
            mix = np.pad(mix, ((0, 0), (0, CLIP_SAMPLES - mix.shape[1])))
        else:
            mix = mix[:, :CLIP_SAMPLES]

        # WAV 저장
        sf.write(str(audio_out / f"{stem}.wav"), mix.T, SAMPLE_RATE, subtype="PCM_16")

        # CSV 저장
        (label_out / f"{stem}.csv").write_text(
            events_to_csv(events), encoding="utf-8"
        )

    print(f"\n완료 — {args.n_scenes}개 장면을 {args.output_dir} 에 저장했습니다.")
    _print_class_summary(pool)


def _print_class_summary(pool: Dict[int, List[AudioClip]]) -> None:
    print("\n클래스별 소스 구간 수:")
    for idx in sorted(pool):
        print(f"  [{idx:2d}] {DCASE_CLASSES[idx]:<22} {len(pool[idx]):>5} 구간")


# ──────────────────────────────────────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="DCASE 2025 Task 3 HRTF 바이노럴 합성 데이터셋 생성기",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    # 입출력
    io = p.add_argument_group("입출력 경로")
    io.add_argument(
        "--nigens_dir", default=None, metavar="DIR",
        help="NIGENS 데이터셋 루트 (서브폴더 = 클래스명). "
             "https://zenodo.org/record/2535878",
    )
    io.add_argument(
        "--custom_dir", default=None, metavar="DIR",
        help="커스텀 클립 루트 (서브폴더명: '<idx>_label' 또는 NIGENS 이름).",
    )
    io.add_argument(
        "--hrtf_sofa", default=None, metavar="FILE",
        help="SOFA 형식 HRTF 파일 경로. 미지정 시 ITD/ILD 근사 모델 사용.",
    )
    io.add_argument(
        "--output_dir", default="../DCASE2025_SELD_dataset", metavar="DIR",
        help="DCASE2025 데이터셋 루트 디렉터리.",
    )
    io.add_argument(
        "--split", default="dev-train-synth", metavar="NAME",
        help="출력 서브폴더명 (stereo_dev/<NAME>/).",
    )
    io.add_argument(
        "--fold", default="fold1", metavar="FOLD",
        help="파일명 프리픽스. DataGenerator 가 glob 으로 수집하는 fold 이름. "
             "학습용: fold1, 테스트용: fold4.",
    )

    # 장면 파라미터
    sc = p.add_argument_group("장면 파라미터")
    sc.add_argument("--n_scenes",   type=int,   default=5000,  help="생성할 장면 수.")
    sc.add_argument("--min_events", type=int,   default=1,     help="장면당 최소 이벤트 수.")
    sc.add_argument("--max_events", type=int,   default=3,     help="장면당 최대 이벤트 수.")

    # 공간 파라미터
    sp = p.add_argument_group("공간 파라미터")
    sp.add_argument("--az_min",   type=float, default=-90.0, help="최소 방위각 (°).")
    sp.add_argument("--az_max",   type=float, default=90.0,  help="최대 방위각 (°).")
    sp.add_argument("--el_min",   type=float, default=-30.0, help="최소 고도각 (°).")
    sp.add_argument("--el_max",   type=float, default=30.0,  help="최대 고도각 (°).")
    sp.add_argument("--dist_min", type=float, default=1.0,   help="최소 거리 (m).")
    sp.add_argument("--dist_max", type=float, default=5.0,   help="최대 거리 (m).")
    sp.add_argument("--snr_min",  type=float, default=-6.0,  help="이벤트 최소 레벨 (dBFS).")
    sp.add_argument("--snr_max",  type=float, default=-3.0,  help="이벤트 최대 레벨 (dBFS).")

    # 재현성
    p.add_argument("--seed", type=int, default=42, help="난수 시드.")

    return p.parse_args()


# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    args = parse_args()

    if args.nigens_dir is None and args.custom_dir is None:
        raise SystemExit(
            "오류: --nigens_dir 또는 --custom_dir 중 하나 이상 지정해야 합니다."
        )

    generate_dataset(args)
