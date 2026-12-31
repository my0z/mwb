# PC 에서 최신 코드로 exe 를 만들어 켜져 있는 MWB 를 바꾼다. 다 끝나면 만들 때 쓴 파일을 모두 지운다
& {
  $ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'
  $d = "$env:TEMP\mwb-pc"; $ref = if ($env:MWB_REF) { $env:MWB_REF } else { 'refs/heads/main' }
  function Ok($t) { if ($LASTEXITCODE) { throw $t } }
  # 윈도의 보안 연결이 어떤 서버와 맞지 않는 PC 가 있어 그때는 파이썬으로 받는다. 파이썬이 아직 없으면 curl 로 받는다
  function Get-File($u, $f) {
    try { Invoke-WebRequest $u -OutFile $f -UseBasicParsing -UserAgent MouseWithoutBorders }
    catch {
      $why = "$(([uri]$u).Host) 에서 받지 못했습니다 $_"
      if (Test-Path "$d\v\Scripts\python.exe") {
        & "$d\v\Scripts\python.exe" -I -c "import sys,urllib.request as r;open(sys.argv[2],'wb').write(r.urlopen(r.Request(sys.argv[1],headers={'User-Agent':'MouseWithoutBorders'}),timeout=300).read())" $u $f
      } else { curl.exe -fsSL --retry 2 -o $f $u }
      Ok $why
    }
  }
  if (Test-Path $d) { Remove-Item $d -Recurse -Force }
  New-Item $d -ItemType Directory | Out-Null
  try {
    if ((Get-PSDrive $env:SystemDrive[0]).Free -lt 1.5GB) { throw '디스크를 1.5GB 넘게 비우고 다시 실행하세요' }
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    '1/4 파이썬과 코드를 받는 중'
    Get-File 'https://files.pythonhosted.org/packages/bf/58/06a44d31faa6c149eb8ff52b5f8788a1a7ab49a99600d648c49c96d0f53d/uv-0.14.0-py3-none-win_amd64.whl' "$d\uv.zip"
    if ((Get-FileHash "$d\uv.zip").Hash -ne 'bf2aa77b0798ddc74520593c4a89f37deca603761eec08a792587a934f42ecb3') { throw '받은 설치 도구가 맞지 않습니다' }
    Expand-Archive "$d\uv.zip" "$d\uv"
    $uv = (Get-ChildItem "$d\uv" -Recurse -Filter uv.exe)[0].FullName
    $env:UV_CACHE_DIR = "$d\cache"; $env:UV_PYTHON_INSTALL_DIR = "$d\py"; $env:UV_PYTHON_INSTALL_REGISTRY = '0'; $env:UV_PYTHON_INSTALL_BIN = '0'
    & $uv venv -q --no-config --managed-python --python 3.12 "$d\v"; Ok '파이썬을 받지 못했습니다'
    Get-File "https://codeload.github.com/my0z/mwb/zip/$ref" "$d\src.zip"
    Expand-Archive "$d\src.zip" "$d\src"
    $src = (Get-ChildItem "$d\src" -Directory)[0].FullName
    Get-File 'https://usb.kr/mwb/ver' "$d\ver.json"
    Get-File 'https://usb.kr/mwb/apk' "$src\MouseWithoutBorders.apk"
    '2/4 부품을 받는 중'
    & $uv pip install -q --no-config --python "$d\v\Scripts\python.exe" --require-hashes --only-binary :all: -r "$src\requirements.lock"; Ok '부품을 받지 못했습니다'
    # 버전은 배포된 것과 같게 둔다. 더 크면 공유 기기들이 없는 새 버전을 찾고 다음 배포도 받지 못한다. 서명이 맞는 버전 정보만 쓴다
    & "$d\v\Scripts\python.exe" -I -c "import sys,json;sys.path.insert(0,sys.argv[1]);import update;i=json.load(open(sys.argv[2]));update.signed(i) and type(i['ver']) is int or sys.exit(1);open(sys.argv[1]+'/app.ver','w').write(str(i['ver']))" $src "$d\ver.json"; Ok '버전 정보의 서명이 맞지 않습니다'
    '3/4 exe 를 만드는 중'
    $env:PYINSTALLER_CONFIG_DIR = "$d\pi"
    & "$d\v\Scripts\pyinstaller.exe" --log-level ERROR --distpath "$d\dist" --workpath "$d\work" "$src\mwb.spec"; Ok 'exe 를 만들지 못했습니다'
    '4/4 바꾸고 켜는 중'
    $me = (Get-Process -Id $PID).SessionId
    $run = @(Get-CimInstance Win32_Process | Where-Object { $_.SessionId -eq $me -and $_.Name -match '^(MouseWithoutBorders.*|mwb( \(\d+\))?)\.exe$' })
    if ($run | Where-Object { !$_.ExecutablePath }) { throw 'MWB 가 관리자 권한으로 켜져 있습니다. 트레이에서 종료하고 다시 실행하세요' }
    $cfg = "$HOME\.mwb-launcher.json"
    $exe = if ($run) { $run[0].ExecutablePath } elseif (Test-Path $cfg) { (Get-Content $cfg -Raw -Encoding UTF8 | ConvertFrom-Json).exe }
    if (!$exe -or !(Test-Path (Split-Path $exe))) { $exe = "$HOME\Downloads\mwb.exe" }
    $new = if ((Split-Path $exe -Leaf) -match 'client') { 'MouseWithoutBordersClient.exe' } else { 'MouseWithoutBorders.exe' }
    Copy-Item "$d\dist\$new" "$exe.new" -Force
    if (Test-Path "$exe.old0") { Remove-Item "$exe.old0" -Force }
    $had = Test-Path $exe
    if ($had) { Rename-Item $exe "$(Split-Path $exe -Leaf).old0" }  # 켜져 있는 exe 도 이름은 바뀐다. 남은 옛 파일은 새 프로그램이 지운다
    try { Rename-Item "$exe.new" (Split-Path $exe -Leaf) } catch { if ($had) { Rename-Item "$exe.old0" (Split-Path $exe -Leaf) }; throw }
    $run | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep 1
    Start-Process $exe
    "끝났습니다 $exe"
  } catch { Write-Host "실패 $_" -ForegroundColor Red; $global:LASTEXITCODE = 1 }
  finally {
    Remove-Item Env:UV_CACHE_DIR, Env:UV_PYTHON_INSTALL_DIR, Env:UV_PYTHON_INSTALL_REGISTRY, Env:UV_PYTHON_INSTALL_BIN, Env:PYINSTALLER_CONFIG_DIR -ErrorAction SilentlyContinue
    Remove-Item $d -Recurse -Force -ErrorAction SilentlyContinue
  }
}
