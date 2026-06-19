import urllib.request, zipfile, os, shutil, pathlib

print('SESA 데이터셋 다운로드 중... (~26MB)')
urllib.request.urlretrieve(
    'https://zenodo.org/api/records/3519845/files/SESA.zip/content',
    'data/SESA.zip'
)
print(f'완료: {os.path.getsize("data/SESA.zip")/1e6:.1f} MB')

print('압축 해제 중...')
with zipfile.ZipFile('data/SESA.zip') as z:
    names = z.namelist()
    print('내부 구조 (상위 20개):')
    for n in names[:20]:
        print(' ', n)
    z.extractall('data/SESA-temp')

# 폴더 구조 탐색 후 gunshot 파일 복사
gun_dst = pathlib.Path('data/custom_clips/4_gunshot')
gun_dst.mkdir(parents=True, exist_ok=True)

gun_count = 0
for wav in pathlib.Path('data/SESA-temp').rglob('*.wav'):
    parts = str(wav).lower()
    if 'gun' in parts or 'shot' in parts or 'pistol' in parts or 'rifle' in parts:
        dst = gun_dst / wav.name
        if not dst.exists():
            shutil.copy(wav, dst)
            gun_count += 1

print(f'\nGunshot: {gun_count}개 → custom_clips/4_gunshot/')

# 전체 파일 목록 출력
print('\n전체 파일 목록:')
for f in sorted(pathlib.Path('data/SESA-temp').rglob('*.wav')):
    print(f'  {f.relative_to("data/SESA-temp")}')

shutil.rmtree('data/SESA-temp')
os.remove('data/SESA.zip')
print('\n완료')
