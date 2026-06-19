import urllib.request, zipfile, os, csv, shutil, pathlib

print('ESC-50 다운로드 중... (~600MB)')
urllib.request.urlretrieve(
    'https://github.com/karoldvl/ESC-50/archive/master.zip',
    'data/ESC-50.zip'
)
size = os.path.getsize('data/ESC-50.zip') / 1e6
print(f'다운로드 완료: {size:.1f} MB')

print('압축 해제 중...')
with zipfile.ZipFile('data/ESC-50.zip') as z:
    z.extractall('data/ESC-50-temp')

meta_path  = 'data/ESC-50-temp/ESC-50-master/meta/esc50.csv'
audio_base = 'data/ESC-50-temp/ESC-50-master/audio/'

# ESC-50 카테고리 → custom_clips 폴더 매핑
CATEGORY_MAP = {
    'fireworks': 'data/custom_clips/5_explosion',
    'footsteps': 'data/custom_clips/2_footsteps',
}

dst_paths = {cat: pathlib.Path(dst) for cat, dst in CATEGORY_MAP.items()}
for p in dst_paths.values():
    p.mkdir(parents=True, exist_ok=True)

counts = {cat: 0 for cat in CATEGORY_MAP}

# 실제 카테고리명 확인용
found_categories = set()
with open(meta_path, newline='') as f:
    for row in csv.DictReader(f):
        found_categories.add(row['category'])

print(f'\nESC-50 카테고리 목록: {sorted(found_categories)}')

with open(meta_path, newline='') as f:
    for row in csv.DictReader(f):
        cat = row['category']
        if cat in CATEGORY_MAP:
            src = audio_base + row['filename']
            dst = dst_paths[cat] / row['filename']
            if not dst.exists():  # 중복 복사 방지
                shutil.copy(src, dst)
            counts[cat] += 1

print()
for cat, dst in CATEGORY_MAP.items():
    print(f'{cat}: {counts[cat]}개 → {dst}/')

shutil.rmtree('data/ESC-50-temp')
os.remove('data/ESC-50.zip')
print('완료')
