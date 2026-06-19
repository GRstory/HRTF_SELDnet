import urllib.request, tarfile, csv, io, shutil, pathlib, os

TAR_URL = 'https://zenodo.org/record/1203745/files/UrbanSound8K.tar.gz?download=1'
TAR_PATH = 'data/UrbanSound8K.tar.gz'
DST = pathlib.Path('data/custom_clips/4_gunshot')
DST.mkdir(parents=True, exist_ok=True)

def progress(block_num, block_size, total_size):
    downloaded = block_num * block_size
    pct = downloaded / total_size * 100 if total_size > 0 else 0
    mb = downloaded / 1e6
    total_mb = total_size / 1e6
    print(f'\r다운로드 중... {mb:.0f}/{total_mb:.0f} MB ({pct:.1f}%)', end='', flush=True)

print('UrbanSound8K 다운로드 중... (~5.6GB)')
urllib.request.urlretrieve(TAR_URL, TAR_PATH, reporthook=progress)
print(f'\n완료: {os.path.getsize(TAR_PATH)/1e6:.0f} MB')

print('gun_shot 파일 추출 중...')
with tarfile.open(TAR_PATH, 'r:gz') as tar:
    # 메타데이터 CSV 먼저 읽기
    csv_member = tar.getmember('UrbanSound8K/metadata/UrbanSound8K.csv')
    csv_file = tar.extractfile(csv_member)
    reader = csv.DictReader(io.TextIOWrapper(csv_file))
    gunshot_files = {
        f"UrbanSound8K/audio/fold{row['fold']}/{row['slice_file_name']}"
        for row in reader
        if row['class'] == 'gun_shot'
    }
    print(f'gun_shot 파일 수: {len(gunshot_files)}개')

    # gun_shot 파일만 추출
    count = 0
    for member in tar.getmembers():
        if member.name in gunshot_files:
            f = tar.extractfile(member)
            dst_file = DST / pathlib.Path(member.name).name
            if not dst_file.exists():
                with open(dst_file, 'wb') as out:
                    shutil.copyfileobj(f, out)
            count += 1
            print(f'\r추출 중... {count}/{len(gunshot_files)}', end='', flush=True)

print(f'\ngun_shot {count}개 → data/custom_clips/4_gunshot/')
os.remove(TAR_PATH)
print('완료')
