# 실험 결과 보고서
## DCASE 2025 Task 3 — HRTF 합성 데이터 기반 SELDnet 베이스라인

---

## 1. 실험 개요

| 항목 | 내용 |
|------|------|
| 과제 | Sound Event Localization and Detection (SELD) |
| 모델 | SELDnet (CNN-RNN-Transformer, audio-only) |
| 출력 형식 | Multi-ACCDOA (최대 동시 3개 이벤트) |
| 데이터 | HRTF 바이노럴 합성 데이터 (자체 구축) |
| 클래스 수 | 8개 (게임 환경 특화) |
| 방위각 범위 | ±180° (전방향) |
| Checkpoint | SELDnet_audio_multiACCDOA_20260618_142537 |

---

## 2. 데이터셋 구성

### 2.1 클래스 정의 및 오디오 소스

| 클래스 인덱스 | 클래스명 | 오디오 소스 | 소스 파일 수 |
|:---:|---|---|:---:|
| 0 | Engine | NIGENS | 39 WAV |
| 1 | Burning Fire | NIGENS | 51 WAV |
| 2 | Footsteps | NIGENS + 커스텀 | 42 + 52 WAV |
| 3 | Gunshot | 커스텀 게임 사운드 | 30 WAV/OGG |
| 4 | Speech | NIGENS Speech 전용 | 60 WAV |
| 5 | Explosion | 커스텀 클립 | 47 WAV |
| 6 | Blade | 커스텀 클립 | 11 WAV |
| 7 | Door | 커스텀 클립 | — WAV |

### 2.2 합성 설정

- **HRTF**: Neumann KU100 SOFA (Zenodo 3928297), 2354 방향, 48kHz → 24kHz 리샘플
- **장면 구성**: 5초, 최대 3개 이벤트 동시 존재 (max_polyphony=3)
- **방향 범위**: Azimuth ±180°, Elevation ±30°
- **거리 범위**: 1~5 m
- **SNR**: −6 ~ −3 dBFS (이벤트별 무작위 레벨)
- **Footsteps 합성**: 버스트 반복 (4~20회, 280~700 ms 간격)
- **Gunshot 합성**: 원본 클립에서 1~5초 구간 랜덤 크롭

### 2.3 데이터 분할

| 분할 | Fold | 장면 수 | 총 길이 | 시드 |
|---|---|:---:|:---:|:---:|
| 학습 | fold1 | 9,000 | 12.5시간 | 42 |
| 검증 (LR 스케줄러) | fold4 | 1,800 | 2.5시간 | 456 |
| **독립 테스트 (best model 기준)** | **fold5** | **1,800** | **2.5시간** | **123** |

---

## 3. 모델 및 학습 설정

### 3.1 모델 하이퍼파라미터

| 파라미터 | 값 |
|---|---|
| 입력 특징 | Log Mel Spectrogram |
| 샘플링 레이트 | 24,000 Hz |
| Hop length | 20 ms (480 샘플) |
| Mel 밴드 수 | 64 |
| CNN 블록 수 | 3 |
| CNN 필터 수 | 64 |
| Frequency pooling | [4, 4, 2] |
| Time pooling | [5, 1, 1] |
| RNN 크기 | 128 (Bidirectional GRU) |
| RNN 레이어 수 | 2 |
| Self-attention 레이어 | 2 |
| Attention 헤드 수 | 8 |
| Transformer 레이어 | 2 |
| FNN 크기 | 128 |
| Dropout | 0.05 |

### 3.2 학습 하이퍼파라미터

| 파라미터 | 값 |
|---|---|
| Optimizer | AdamW |
| 초기 학습률 | 1e-3 |
| Weight decay | 1e-4 |
| LR Scheduler | ReduceLROnPlateau (max, ×0.5, patience=5, min=1e-5) |
| 손실 함수 | ADPIT (Auxiliary Duplicating PIT) |
| Batch size | 32 |
| 총 에폭 | 100 |

---

## 4. 최종 성능 (fold5 독립 테스트)

> 학습: fold1 / 검증(LR 스케줄러): fold4 / Best model 선택 + 최종 테스트: fold5

### 4.1 전체 지표

| 지표 | 값 |
|---|---|
| **SELD F-score (macro, 공식)** | **78.1%** |
| **DOA Error** | **8.6°** |
| **Distance Error** | **15.17** |

### 4.2 클래스별 성능

| 클래스 | 클래스명 | F-score | DOA Error (°) | Dist Error |
|:---:|---|:---:|:---:|:---:|
| 0 | Engine | **0.89** | 7.52 | 16.07 |
| 1 | Burning Fire | **0.84** | 7.64 | 15.71 |
| 2 | Footsteps | 0.75 | 9.09 | 15.31 |
| 3 | Gunshot | **0.84** | 7.05 | 15.17 |
| 4 | Speech | 0.73 | 12.80 | 14.11 |
| 5 | Explosion | 0.71 | 8.22 | 14.96 |
| 6 | Blade | 0.79 | 8.87 | 14.87 |
| 7 | Door | 0.71 | 7.54 | 15.19 |
| **평균 (macro)** | | **0.781** | **8.6** | **15.17** |

---

## 5. 데이터 생성 방법론 (논문 기술용)

### 5.1 개요

본 연구에서는 DCASE 2025 Task 3 형식에 호환되는 바이노럴 스테레오 SELD 합성 데이터셋을 자체 구축하였다. 실제 공간 녹음 데이터의 취득에는 다채널 마이크로폰 어레이와 정밀한 음원 배치 환경이 요구되므로, 대규모 어노테이션 데이터 확보가 현실적으로 어렵다. 이를 극복하기 위해 공개된 단음원(monaural) 사운드 이벤트 데이터베이스와 측정 기반 HRTF를 활용하여 가상의 3차원 청각 장면을 프로그래밍 방식으로 생성하는 파이프라인을 구현하였다.

### 5.2 음원 데이터베이스 구축

8개의 DCASE 클래스에 대한 단음원 오디오 클립은 두 가지 공개 데이터베이스와 자체 수집 클립을 조합하여 구성하였다.

- **NIGENS** [Trowitzsch et al., 2019]: 자연 환경 및 도심 소음 클래스(Engine, Burning Fire, Footsteps, Speech)에 해당하는 클립을 사용하였다. 각 파일에는 활성 구간을 나타내는 onset/offset 어노테이션 파일(.txt)이 제공되며, 이를 파싱하여 유효한 음향 이벤트 구간만을 추출하였다. 어노테이션이 없는 파일의 경우 librosa의 자동 무음 제거(top_db=20) 기능을 적용하였다.

- **ESC-50** [Piczak, 2015]: 환경 음향 분류용 50-클래스 데이터셋으로부터 Footsteps 클래스에 해당하는 클립을 추가 활용하였다.

- **자체 수집 클립**: Gunshot, Explosion, Blade, Door, Footsteps 클래스에 대하여 상업용 효과음 라이브러리 및 생성형 AI 툴에서 수집한 클립을 사용하였다.

### 5.3 HRTF 기반 바이노럴 공간화

음원의 3차원 방향 정보를 인코딩하기 위해 실측 HRTF를 사용한 컨볼루션 방식을 채택하였다. HRTF 데이터베이스로는 Neumann KU100 바이노럴 마이크로폰 측정 기반의 SOFA 형식 파일(Zenodo 레코드 3928297)을 사용하였으며, 수평면 전방위를 포함하는 2,354개 방향에 대한 임펄스 응답을 제공한다. 원본 샘플링 레이트(48 kHz)는 24 kHz로 리샘플링하여 사용하였다.

임의의 방위각 $\phi$, 앙각 $\theta$에 대한 HRTF는 구면 내적 거리 기반의 최근접 측정 방향 탐색으로 선택된다:

$$d(\hat{u}, \hat{u}_i) = \sin\theta\sin\theta_i + \cos\theta\cos\theta_i\cos(\phi - \phi_i)$$

선택된 HRTF 쌍 $(h_L, h_R)$을 단음원 신호 $x(t)$와 FFT 기반 컨볼루션으로 합성하여 바이노럴 신호를 생성한다:

$$y_L(t) = x(t) * h_L(t), \quad y_R(t) = x(t) * h_R(t)$$

### 5.4 청각 장면 합성 절차

각 5초 장면은 다음 절차에 따라 생성된다.

1. **이벤트 수 결정**: 장면당 동시 이벤트 수 $N$을 균등 분포 $\mathcal{U}(1, 3)$에서 무작위 선택
2. **음원 선택**: 8개 클래스 중 $N$개의 클래스를 무작위 선택, 각 클래스 풀에서 클립 임의 추출
3. **클래스별 처리**: Footsteps는 버스트 반복(4~20회, 280~700 ms 간격); Gunshot은 원본 클립에서 1~5초 구간 랜덤 크롭
4. **시간 배치**: 클립 길이가 5초를 초과하는 경우 무작위 구간 크롭, 짧은 경우 무작위 위치에 삽입
5. **공간 파라미터 샘플링**: 방위각 $\phi \sim \mathcal{U}(-180°, 180°)$, 앙각 $\theta \sim \mathcal{U}(-30°, 30°)$, 거리 $r \sim \mathcal{U}(1\text{ m}, 5\text{ m})$
6. **공간화 및 믹싱**: HRTF 컨볼루션 후 이벤트별 레벨 $L \sim \mathcal{U}(-6, -3)$ dBFS로 정규화하여 스테레오 믹스에 합산
7. **최종 정규화**: 피크 레벨이 0.98을 초과하는 경우 전체 스케일링

---

*실험 환경: Windows 11, CUDA GPU (RTX), PyTorch 2.7, SELDnet baseline (Tampere University, 2025)*
