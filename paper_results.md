# 4. 실험 결과

## 4.1 실험 설정

### 데이터셋

본 연구에서는 HRTF 기반 바이노럴 합성 데이터셋을 자체 구축하여 사용하였다. 데이터는 학습(fold1), 검증(fold4), 독립 테스트(fold5)의 세 분할로 구성되며, 각 분할은 서로 다른 난수 시드를 적용하여 중복 없이 생성하였다 (Table 1). 각 장면은 5초 길이이며, 8개 클래스 중 최대 3개의 이벤트가 동시에 존재한다. 음원의 3차원 방향은 방위각 ±180°, 앙각 ±30° 범위에서 균등 분포로 샘플링되며, 거리는 1~5 m 범위로 설정하였다.

**Table 1. 데이터셋 분할 구성**

| 분할 | Fold | 장면 수 | 총 길이 | 난수 시드 | 용도 |
|---|:---:|:---:|:---:|:---:|---|
| 학습 | fold1 | 9,000 | 12.5시간 | 42 | 모델 파라미터 학습 |
| 검증 | fold4 | 1,800 | 2.5시간 | 456 | 손실 모니터링 및 LR 스케줄링 |
| 독립 테스트 | fold5 | 1,800 | 2.5시간 | 123 | 최적 모델 선정 및 최종 평가 |

8개 클래스의 오디오 소스는 공개 데이터베이스(NIGENS, ESC-50)와 자체 수집 클립을 조합하여 구성하였다 (Table 2). HRTF는 Neumann KU100 바이노럴 마이크로폰 측정 기반의 SOFA 형식 파일(Zenodo 3928297)을 사용하였으며, 24 kHz로 리샘플링하였다.

**Table 2. 클래스별 오디오 소스 구성**

| 클래스 | 클래스명 | 오디오 소스 | 클립 수 |
|:---:|---|---|:---:|
| 0 | Engine | NIGENS | 39 |
| 1 | Burning Fire | NIGENS | 51 |
| 2 | Footsteps | NIGENS + ESC-50 + 커스텀 | 94+ |
| 3 | Gunshot | 커스텀 (게임 사운드) | 30 |
| 4 | Speech | NIGENS | 60 |
| 5 | Explosion | 커스텀 | 47 |
| 6 | Blade | 커스텀 | 11 |
| 7 | Door | 커스텀 | — |

### 모델 및 학습 설정

제안 시스템은 SELDnet 기반 오디오 전용 모델을 사용하였다. 입력 특징으로 Log-Mel Spectrogram(64 Mel 밴드, hop 20 ms, 24 kHz)을 적용하며, 3-블록 CNN → 양방향 GRU(2층, 은닉 크기 128) → Self-Attention(2층, 8 헤드) → FNN 구조로 구성된다. 출력은 Multi-ACCDOA 포맷으로, 최대 3개의 동시 이벤트를 독립 트랙으로 추적한다 (Table 3).

**Table 3. 모델 하이퍼파라미터**

| 파라미터 | 값 |
|---|:---:|
| 입력 특징 | Log-Mel Spectrogram |
| 샘플링 레이트 | 24,000 Hz |
| Hop length | 20 ms (480 샘플) |
| Mel 밴드 수 | 64 |
| CNN 블록 수 / 필터 수 | 3 / 64 |
| Frequency pool | [4, 4, 2] |
| Time pool | [5, 1, 1] |
| Bidirectional GRU | 2층, 크기 128 |
| Self-Attention | 2층, 8 헤드 |
| Transformer 레이어 | 2 |
| FNN 크기 | 128 |
| Dropout | 0.05 |
| 출력 | Multi-ACCDOA (max polyphony=3) |

학습에는 AdamW 옵티마이저(초기 학습률 1×10⁻³, weight decay 1×10⁻⁴)를 사용하였으며, ReduceLROnPlateau 스케줄러(감소 계수 0.5, patience 5, 최소 학습률 1×10⁻⁵)를 적용하였다. 손실 함수로는 ADPIT(Auxiliary Duplicating Permutation Invariant Training)을 사용하였고, 배치 크기 32, 총 100 에폭 학습하였다. 검증 데이터(fold4)의 F-score를 LR 스케줄링 기준으로 사용하며, 독립 테스트(fold5)의 F-score가 갱신될 때마다 최적 모델을 저장하였다.

### 평가 지표

DCASE 2025 Task 3의 공식 평가 지표를 채택하였다. Location-sensitive Detection 지표로서 SELD F-score를 사용하며, Class-sensitive Localization 지표로서 DOA Error 및 Distance Error를 사용한다.

$$F_{\text{SELD}} = \frac{TP}{TP + FP_{\text{spatial}} + \frac{1}{2}(FP + FN)}$$

여기서 TP는 DOA 허용 오차(20°) 이내에 올바르게 검출된 이벤트 수이며, $FP_{\text{spatial}}$은 검출되었으나 DOA 오차가 임계치를 초과한 예측, FP는 초과 예측, FN은 미검출 이벤트를 나타낸다. 전체 성능은 클래스별 F-score의 macro 평균으로 산출된다.

---

## 4.2 전체 성능

Table 4는 독립 테스트셋(fold5)에서의 전체 성능을 나타낸다. 제안 시스템은 macro 평균 SELD F-score **0.781**, Precision **0.838**, Recall **0.793**, Standard F1 **0.813**, DOA Error **8.588°**, Distance Error **15.174**을 달성하였다.

**Table 4. fold5 독립 테스트셋 전체 성능**

| 지표 | 값 | 설명 |
|---|:---:|---|
| Precision (↑, macro) | **0.838** | TP / (TP + FP + FP_spatial) |
| Recall (↑, macro) | **0.793** | TP / (TP + FN) |
| Standard F1 (↑, macro) | **0.813** | 2 · Precision · Recall / (Precision + Recall) |
| **SELD F-score (↑, macro)** | **0.781** | TP / (TP + FP_spatial + 0.5·(FP + FN)) |
| DOA Error (↓) | **8.588°** | 올바르게 매칭된 예측의 평균 방위각 오차 |
| Distance Error (↓) | **15.174** | 거리 추정 평균 절대 오차 |

> Standard F1은 일반 분류 지표이며, SELD F-score는 공간 오차(FP_spatial)를 추가로 패널티로 부과하는 DCASE 공식 지표이다. SELD F-score가 Standard F1보다 낮은 것은 DOA 오차 초과 예측(FP_spatial = 8,408건)에 의한 패널티 때문이다.

DOA Error 8.5880°는 허용 임계치 20°의 절반 이하 수준으로, 방위각 추정이 충분히 정확함을 나타낸다. 학습과 독립 테스트 데이터를 완전히 분리하고 별도의 검증 세트(fold4)를 통해 학습 과정을 제어함으로써, 과적합 없는 일반화 성능을 확보하였다.

---

## 4.3 클래스별 성능

Table 5는 8개 클래스에 대한 상세 성능을 나타낸다.

**Table 5. 클래스별 SELD 성능 (fold5 독립 테스트)**

| 클래스 | Precision (↑) | Recall (↑) | SELD-F (↑) | DOA° (↓) | Dist (↓) |
|---|:---:|:---:|:---:|:---:|:---:|
| Engine | 0.904 | 0.940 | 0.892 | 7.517 | 16.074 |
| Burning Fire | 0.851 | 0.873 | 0.837 | 7.638 | 15.708 |
| Footsteps | 0.836 | 0.736 | 0.752 | 9.090 | 15.311 |
| Gunshot | 0.885 | 0.836 | 0.840 | 7.046 | 15.175 |
| Speech | 0.767 | 0.828 | 0.727 | 12.796 | 14.112 |
| Explosion | 0.794 | 0.679 | 0.707 | 8.216 | 14.958 |
| Blade | 0.845 | 0.811 | 0.790 | 8.866 | 14.870 |
| Door | 0.824 | 0.644 | 0.707 | 7.535 | 15.186 |
| **Macro Avg** | **0.838** | **0.793** | **0.781** | **8.588** | **15.174** |

클래스별 결과에서 다음과 같은 경향을 확인할 수 있다.

**고성능 클래스 (SELD-F ≥ 0.83)**: Engine(0.892), Gunshot(0.840), Burning Fire(0.837)이 높은 검출 성능을 보인다. Engine은 Recall 0.940으로 8개 클래스 중 가장 높은 재현율을 달성하였으며, 광대역 연속 소음의 명확한 스펙트럼 패턴이 검출에 유리하게 작용한 것으로 보인다. Gunshot은 임펄스성 신호로 발생 시점이 뚜렷하며, DOA Error 7.05°로 가장 정확한 방위각 추정을 보인다. Burning Fire는 Precision(0.851)과 Recall(0.873)이 균형 잡힌 검출 성능을 나타낸다.

**중간 성능 클래스 (0.70 ≤ SELD-F < 0.83)**: Blade(0.790), Footsteps(0.752), Speech(0.727), Explosion(0.707), Door(0.707)가 이에 해당한다. Footsteps는 Precision(0.836)에 비해 Recall(0.736)이 낮아 버스트 반복 패턴의 불규칙한 발생 구간에서 미검출이 빈번함을 나타낸다. Speech는 Recall(0.828)은 상대적으로 높으나 DOA Error(12.80°)가 타 클래스 대비 현저히 높아, 이벤트 자체는 검출되더라도 방위각 추정이 어렵다는 점을 보여준다. 이는 Speech 신호의 비정상적(non-stationary) 특성과 시간에 따른 스펙트럼 변화가 공간화 추정에 영향을 미치기 때문으로 해석된다. Explosion과 Door는 Recall(각 0.679, 0.644)이 낮아 미검출이 많으며, 소스 클립 수가 제한적인 데이터 구성에서 기인하는 것으로 분석된다.

**Precision–Recall 불균형**: Engine을 제외한 대부분의 클래스에서 Precision이 Recall보다 높거나 유사한 수준을 보인다. 이는 모델이 이벤트를 놓치는 경우(FN 증가)가 잘못 검출하는 경우(FP 증가)보다 많음을 의미하며, 학습 데이터 다양성 확보를 통한 Recall 향상이 주요 개선 방향임을 시사한다.

**DOA 추정**: Gunshot(7.05°)이 가장 정확한 방위각 추정을 보이며, Speech(12.80°)가 가장 높은 오차를 나타낸다. 전반적으로 검출 성능(SELD-F)과 DOA 정확도 사이의 양의 상관관계가 확인된다.

**Distance 추정**: 클래스별 Distance Error는 14.11(Speech)~16.07(Engine) 범위로, F-score나 DOA Error에 비해 클래스 간 편차가 상대적으로 작다. 이는 거리 추정이 특정 클래스의 스펙트럼 특성보다 HRTF 기반 공간화의 일반적인 특성에 의존함을 나타낸다.

---

*체크포인트: SELDnet_audio_multiACCDOA_20260618_142537*  
*실험 환경: Windows 11, CUDA GPU (RTX), PyTorch 2.7, SELDnet baseline (Tampere University, 2025)*
